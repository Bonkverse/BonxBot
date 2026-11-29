"""BonxBot's own table of linked accounts, used until links move to bonkverse.io.

Owns: `discord_bonk_accounts` (copied from LevelBot on 2026-11-17; friend
requests through /link added to it until RFC-0003 phase 7) and the old
/setmain and /unlink on it.
Does not own: when it's used (service.py: only while BONKVERSE_ACCOUNTS
isn't 1).

Delete this file once the owner has imported the table into the site
(`import_bonxbot_links` on Bonkverse) and set BONKVERSE_ACCOUNTS=1. The site
reads this table during the import, so leave the table itself until then.
"""

from __future__ import annotations

from db.pool import get_pool

SOURCE_LEVELBOT = "levelbot"  # rows LevelBot wrote (its room check)


async def ensure_accounts_schema():
    """Create or extend the table. Safe on every start.

    LevelBot's copy may keep Discord ids as text; they're converted to BIGINT once.
    """
    pool = await get_pool()
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS discord_bonk_accounts (
                discord_user_id BIGINT NOT NULL,
                bonk_username TEXT NOT NULL,
                is_main BOOLEAN NOT NULL DEFAULT FALSE,
                created_at TIMESTAMP DEFAULT NOW(),
                UNIQUE (discord_user_id, bonk_username)
            )
            """
        )
        id_type = await conn.fetchval(
            "SELECT data_type FROM information_schema.columns"
            " WHERE table_name = 'discord_bonk_accounts' AND column_name = 'discord_user_id'"
        )
        if id_type != "bigint":
            await conn.execute(
                "ALTER TABLE discord_bonk_accounts"
                " ALTER COLUMN discord_user_id TYPE BIGINT USING discord_user_id::bigint"
            )
        await conn.execute(
            f"""
            ALTER TABLE discord_bonk_accounts
                ADD COLUMN IF NOT EXISTS bonk_id BIGINT,
                ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT '{SOURCE_LEVELBOT}',
                ADD COLUMN IF NOT EXISTS verified_at TIMESTAMPTZ;
            CREATE UNIQUE INDEX IF NOT EXISTS discord_bonk_accounts_one_owner
                ON discord_bonk_accounts (lower(bonk_username));
            """
        )


# --- reading -------------------------------------------------------------------


async def accounts_of(discord_user_id: int) -> list[dict]:
    """A Discord user's linked accounts, main first, then oldest first. The
    main is also the account Discord uses: there's no /switch here."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT bonk_username, is_main FROM discord_bonk_accounts WHERE discord_user_id = $1"
            " ORDER BY is_main DESC, created_at, bonk_username",
            discord_user_id,
        )
    return [
        {"bonk_username": r["bonk_username"], "is_main": r["is_main"], "is_active": r["is_main"]}
        for r in rows
    ]


async def owner_of(bonk_username: str) -> dict | None:
    """{"discord_user_id", "bonk_username"} for this bonk.io name (any case), or None."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT discord_user_id, bonk_username FROM discord_bonk_accounts"
            " WHERE lower(bonk_username) = lower($1)",
            bonk_username,
        )
    return dict(row) if row else None


async def linked_accounts() -> dict[str, int]:
    """Every linked bonk.io name (casefolded) -> its Discord user."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch("SELECT bonk_username, discord_user_id FROM discord_bonk_accounts")
    return {r["bonk_username"].casefold(): int(r["discord_user_id"]) for r in rows}


# --- changing links ---------------------------------------------------------------


async def set_main(discord_user_id: int, bonk_username: str) -> str | None:
    """Make one of the user's accounts their main; returns its spelling, or None if not theirs."""
    pool = await get_pool()
    async with pool.acquire() as conn, conn.transaction():
        name = await conn.fetchval(
            "SELECT bonk_username FROM discord_bonk_accounts"
            " WHERE discord_user_id = $1 AND lower(bonk_username) = lower($2)",
            discord_user_id,
            bonk_username,
        )
        if name is None:
            return None
        await conn.execute(
            "UPDATE discord_bonk_accounts SET is_main = (lower(bonk_username) = lower($2))"
            " WHERE discord_user_id = $1",
            discord_user_id,
            name,
        )
        return name


async def unlink(discord_user_id: int, bonk_username: str) -> str | None:
    """Remove one of the user's accounts; returns its spelling, or None if not theirs.

    Removing the main makes the oldest remaining account the main.
    """
    pool = await get_pool()
    async with pool.acquire() as conn, conn.transaction():
        removed = await conn.fetchrow(
            "DELETE FROM discord_bonk_accounts"
            " WHERE discord_user_id = $1 AND lower(bonk_username) = lower($2)"
            " RETURNING bonk_username, is_main",
            discord_user_id,
            bonk_username,
        )
        if removed is None:
            return None
        if removed["is_main"]:
            await conn.execute(
                "UPDATE discord_bonk_accounts SET is_main = TRUE WHERE ctid = ("
                " SELECT ctid FROM discord_bonk_accounts WHERE discord_user_id = $1"
                " ORDER BY created_at, bonk_username LIMIT 1)",
                discord_user_id,
            )
        return removed["bonk_username"]
