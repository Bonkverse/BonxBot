"""Which bonk.io accounts belong to which Discord member: the one place the
rest of BonxBot asks.

Owns: choosing where the answer comes from, and its shape.
- With BONKVERSE_ACCOUNTS=1, it comes from bonkverse.io (RFC-0003 phase 7):
  people link there with a code from Settings and /connect, and the site
  decides who sees which alt and which account Discord uses (/switch).
- Otherwise it comes from BonxBot's old table (legacy.py). That only covers
  the gap between deploying this and importing the table into the site.
Does not own: the site's rules, which come back as they are, or the
replies (commands.py).

An account row is a dict: bonk_username, is_main, and is_active (the account
Discord uses: /switch's choice, else the main). accounts_of puts the active
account first, so `rows[0]` is the account to credit or act as.

If the site can't be reached, the reads raise AccountsUnavailable rather
than answering "not linked"; utils/errors.py turns that into a reply.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from features.accounts import legacy
from services import bonkverse_client as site

ensure_accounts_schema = legacy.ensure_accounts_schema  # the old table, until it's deleted


class AccountsUnavailable(Exception):
    """bonkverse.io didn't answer a question about linked accounts."""


def uses_site() -> bool:
    return os.getenv("BONKVERSE_ACCOUNTS", "").strip() == "1"


def _unavailable(reply: site.SiteReply) -> AccountsUnavailable:
    return AccountsUnavailable(reply.error or "unreachable")


# --- reading -------------------------------------------------------------------


async def accounts_of(discord_user_id: int, *, viewer: int) -> list[dict]:
    """The accounts of `discord_user_id` that `viewer` may see, active first.

    Someone looking at their own accounts sees all of them and which one
    Discord uses; others see the main, plus the rest only when the group
    shows them on Bonkverse ("Also plays as…")."""
    if not uses_site():
        return await legacy.accounts_of(discord_user_id)
    reply = await site.discord_person(discord_user_id, viewer)
    if reply.error == "not_linked":
        return []
    if not reply.ok:
        raise _unavailable(reply)
    return _rows(reply.data)


def _rows(data: dict) -> list[dict]:
    main, active = data.get("main"), data.get("active")
    names = [name for name in data.get("accounts") or [] if isinstance(name, str)]
    if active in names:
        names.remove(active)
        names.insert(0, active)
    return [
        {"bonk_username": name, "is_main": name == main, "is_active": name == (active or main)}
        for name in names
    ]


async def discord_account(discord_user_id: int) -> str | None:
    """The bonk.io name this member acts as on Discord (skins are credited to
    it, collections are kept on it), or None when they haven't linked one."""
    rows = await accounts_of(discord_user_id, viewer=discord_user_id)
    return rows[0]["bonk_username"] if rows else None


async def owner_of(bonk_username: str) -> dict | None:
    """{"discord_user_id": int, "bonk_username": str} for this bonk.io name,
    or None. On the site a hidden alt looks the same as no link."""
    if not uses_site():
        return await legacy.owner_of(bonk_username)
    reply = await site.discord_by_account(bonk_username)
    if reply.error == "not_linked":
        return None
    if not reply.ok:
        raise _unavailable(reply)
    return {
        "discord_user_id": int(reply.data["discord_user_id"]),
        "bonk_username": reply.data["username"],
    }


async def linked_accounts() -> dict[str, int]:
    """Every linked bonk.io name anyone may see (casefolded) -> its Discord
    user. For the replay feed."""
    if not uses_site():
        return await legacy.linked_accounts()
    reply = await site.discord_linked()
    if not reply.ok:
        raise _unavailable(reply)
    return {
        row["username"].casefold(): int(row["discord_user_id"])
        for row in reply.data.get("accounts") or []
    }


# --- changing links (on the site) -------------------------------------------------


@dataclass(frozen=True)
class Outcome:
    """What a /connect, /switch or /equip did: `data` from the site, or `error`
    (the site's code, "unreachable", or "not_ready" before the switch-over)."""

    data: dict | None = None
    error: str | None = None
    retry_after: int | None = None
    account: str | None = None

    @property
    def ok(self) -> bool:
        return self.data is not None


def _outcome(reply: site.SiteReply) -> Outcome:
    if reply.ok:
        return Outcome(data=reply.data)
    return Outcome(error=reply.error, retry_after=reply.retry_after, account=reply.account)


NOT_READY = Outcome(error="not_ready")


async def connect(discord_user_id: int, code: str, discord_name: str) -> Outcome:
    """Link this member to the Bonkverse person whose Settings made `code`.
    `data` is the member's accounts, as discord_person returns them."""
    if not uses_site():
        return NOT_READY
    return _outcome(await site.discord_connect(discord_user_id, code, discord_name))


def rows_of(outcome: Outcome) -> list[dict]:
    """The account rows in a successful /connect."""
    return _rows(outcome.data or {})


async def switch(discord_user_id: int, bonk_username: str) -> Outcome:
    """Act as another of the member's accounts on Discord. `data["active"]`
    is its spelling."""
    if not uses_site():
        return NOT_READY
    return _outcome(await site.discord_switch(discord_user_id, bonk_username))


async def equip(discord_user_id: int, skin_id: int, slot: int | None = None) -> Outcome:
    """Wear a Bonkverse skin on bonk.io, on the account Discord uses."""
    if not uses_site():
        return NOT_READY
    return _outcome(await site.discord_equip(discord_user_id, skin_id, slot))


# The old table's /setmain and /unlink, until the switch-over. On the site
# these are in Settings (commands.py points there).
set_main = legacy.set_main
unlink = legacy.unlink
