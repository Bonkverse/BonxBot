"""BonxBot's old links table (features/accounts/legacy.py), on real Postgres.

Needs TEST_DATABASE_URL pointing at a database these tests may wipe; skipped
otherwise. Each test starts from an empty schema.
"""

import asyncio
import os

import asyncpg
import pytest

import db.pool
from features.accounts import legacy as service

URL = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="set TEST_DATABASE_URL to run database tests")

TULIP, OTHER = 1009876543210987654, 222222222222222222


def run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


@pytest.fixture(autouse=True)
def fresh_db():
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    async def setup():
        conn = await asyncpg.connect(URL)
        await conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        await conn.close()
        db.pool.db_pool = await asyncpg.create_pool(URL)

    loop.run_until_complete(setup())
    yield
    loop.run_until_complete(db.pool.db_pool.close())
    loop.close()


async def _sql(query, *args):
    async with db.pool.db_pool.acquire() as conn:
        return await conn.fetch(query, *args)


async def _levelbot_table(rows):
    """LevelBot's table as it was copied: Discord ids as text, no new columns."""
    await _sql(
        "CREATE TABLE discord_bonk_accounts (discord_user_id TEXT NOT NULL,"
        " bonk_username TEXT NOT NULL, is_main BOOLEAN DEFAULT FALSE,"
        " created_at TIMESTAMP DEFAULT NOW(), UNIQUE (discord_user_id, bonk_username))"
    )
    for discord_id, name, main in rows:
        await _sql(
            "INSERT INTO discord_bonk_accounts VALUES ($1, $2, $3)", str(discord_id), name, main
        )


# --- schema -----------------------------------------------------------------------


def test_schema_upgrades_levelbots_table_and_keeps_its_rows():
    async def go():
        await _levelbot_table([(TULIP, "The Saucy Tulip", True), (TULIP, "Tulip Alt", False)])
        await service.ensure_accounts_schema()
        await service.ensure_accounts_schema()  # safe to run again
        assert await service.accounts_of(TULIP) == [
            {"bonk_username": "The Saucy Tulip", "is_main": True, "is_active": True},
            {"bonk_username": "Tulip Alt", "is_main": False, "is_active": False},
        ]
        sources = await _sql("SELECT DISTINCT source FROM discord_bonk_accounts")
        assert [r["source"] for r in sources] == ["levelbot"]  # the site's import reads it
        kind = await _sql(
            "SELECT data_type FROM information_schema.columns WHERE table_name ="
            " 'discord_bonk_accounts' AND column_name = 'discord_user_id'"
        )
        assert kind[0]["data_type"] == "bigint"

    run(go())


def test_schema_on_an_empty_database():
    async def go():
        await service.ensure_accounts_schema()
        assert await service.accounts_of(TULIP) == []

    run(go())


def test_one_discord_user_per_bonk_name_ignoring_case():
    async def go():
        await service.ensure_accounts_schema()
        await _sql("INSERT INTO discord_bonk_accounts (discord_user_id, bonk_username) VALUES ($1, 'Tulip')", TULIP)
        with pytest.raises(asyncpg.UniqueViolationError):
            await _sql("INSERT INTO discord_bonk_accounts (discord_user_id, bonk_username) VALUES ($1, 'tulip')", OTHER)

    run(go())


# --- lookups ---------------------------------------------------------------------------


def test_owner_and_everyone_linked():
    async def go():
        await _levelbot_table([(TULIP, "The Saucy Tulip", True), (OTHER, "Somepoop", True)])
        await service.ensure_accounts_schema()

        assert await service.owner_of("somepoop") == {"discord_user_id": OTHER, "bonk_username": "Somepoop"}
        assert await service.owner_of("Nobody") is None
        assert await service.linked_accounts() == {"the saucy tulip": TULIP, "somepoop": OTHER}

    run(go())


# --- main and unlink -------------------------------------------------------------------


def _main(rows):
    return next(r["bonk_username"] for r in rows if r["is_main"])


def test_set_main_and_unlink():
    async def go():
        await _levelbot_table([(TULIP, "Main", True), (TULIP, "Alt One", False), (TULIP, "Alt Two", False)])
        await _sql("UPDATE discord_bonk_accounts SET created_at = NOW() - (bonk_username = 'Alt One')::int * INTERVAL '1 day'")
        await service.ensure_accounts_schema()

        assert await service.set_main(TULIP, "alt two") == "Alt Two"
        assert _main(await service.accounts_of(TULIP)) == "Alt Two"
        assert await service.set_main(TULIP, "Somepoop") is None

        assert await service.unlink(TULIP, "ALT TWO") == "Alt Two"
        assert _main(await service.accounts_of(TULIP)) == "Alt One"  # oldest left becomes main
        assert await service.unlink(OTHER, "Main") is None  # not theirs
        names = [r["bonk_username"] for r in await service.accounts_of(TULIP)]
        assert names == ["Alt One", "Main"]

    run(go())
