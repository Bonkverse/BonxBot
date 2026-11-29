"""Linked accounts read from bonkverse.io (features/accounts/service.py with
BONKVERSE_ACCOUNTS=1), against a tiny local stand-in for the site's
/api/bot/discord/ endpoints. No database needed."""

import asyncio

import pytest
from aiohttp import web

from features.accounts import service
from services import bonkverse_client as site

TULIP, OTHER = 1009876543210987654, 222222222222222222


def with_site(monkeypatch, routes, steps):
    """Run `steps()` while a fake site answers `routes` [(method, path, handler)]."""

    async def run():
        app = web.Application()
        for method, path, handler in routes:
            app.router.add_route(method, f"/api/bot/{path}", handler)
        runner = web.AppRunner(app)
        await runner.setup()
        server = web.TCPSite(runner, "127.0.0.1", 0)
        await server.start()
        port = server._server.sockets[0].getsockname()[1]
        monkeypatch.setattr(site, "BONKVERSE_API_URL", f"http://127.0.0.1:{port}")
        try:
            return await steps()
        finally:
            await runner.cleanup()

    return asyncio.run(run())


@pytest.fixture(autouse=True)
def on_site(monkeypatch):
    monkeypatch.setenv("BONKVERSE_ACCOUNTS", "1")


def _ok(data):
    return web.json_response({"ok": True, "data": data})


def _fail(error, status, **extra):
    return web.json_response({"ok": False, "error": error, **extra}, status=status)


def test_your_own_accounts_put_the_one_discord_uses_first(monkeypatch):
    seen = {}

    async def person(request):
        seen["viewer"] = request.query.get("viewer")
        return _ok({"discord_user_id": str(TULIP), "main": "Main", "accounts": ["Main", "Alt"], "active": "Alt"})

    async def steps():
        return await service.accounts_of(TULIP, viewer=TULIP), await service.discord_account(TULIP)

    rows, acting_as = with_site(monkeypatch, [("GET", f"discord/{TULIP}/", person)], steps)

    assert seen["viewer"] == str(TULIP)
    assert rows == [
        {"bonk_username": "Alt", "is_main": False, "is_active": True},
        {"bonk_username": "Main", "is_main": True, "is_active": False},
    ]
    assert acting_as == "Alt"  # skins are credited to it, /collect uses it


def test_someone_else_sees_what_the_site_shows_them(monkeypatch):
    async def person(request):
        assert request.query.get("viewer") == str(OTHER)
        return _ok({"discord_user_id": str(TULIP), "main": "Main", "accounts": ["Main"]})

    rows = with_site(
        monkeypatch,
        [("GET", f"discord/{TULIP}/", person)],
        lambda: service.accounts_of(TULIP, viewer=OTHER),
    )

    assert rows == [{"bonk_username": "Main", "is_main": True, "is_active": True}]


def test_not_linked_is_empty_but_a_site_outage_is_not(monkeypatch):
    async def missing(request):
        return _fail("not_linked", 404)

    async def broken(request):
        return web.Response(text="<html>502</html>", status=502)

    async def steps():
        empty = await service.accounts_of(TULIP, viewer=TULIP)
        nobody = await service.owner_of("Nobody")
        with pytest.raises(service.AccountsUnavailable):
            await service.accounts_of(OTHER, viewer=OTHER)
        with pytest.raises(service.AccountsUnavailable):
            await service.linked_accounts()
        return empty, nobody

    empty, nobody = with_site(
        monkeypatch,
        [
            ("GET", f"discord/{TULIP}/", missing),
            ("GET", "discord/by-account/Nobody/", missing),
            ("GET", f"discord/{OTHER}/", broken),
            ("GET", "discord/linked/", broken),
        ],
        steps,
    )

    assert (empty, nobody) == ([], None)


def test_owner_and_everyone_linked(monkeypatch):
    async def by_account(request):
        return _ok({"discord_user_id": str(OTHER), "username": "Somepoop"})

    async def linked(request):
        return _ok({"accounts": [{"username": "Somepoop", "discord_user_id": str(OTHER)}]})

    async def steps():
        return await service.owner_of("somepoop"), await service.linked_accounts()

    owner, everyone = with_site(
        monkeypatch,
        [("GET", "discord/by-account/somepoop/", by_account), ("GET", "discord/linked/", linked)],
        steps,
    )

    assert owner == {"discord_user_id": OTHER, "bonk_username": "Somepoop"}
    assert everyone == {"somepoop": OTHER}


def test_connect_switch_and_equip_send_what_the_site_expects(monkeypatch):
    bodies = {}

    def recorder(name, reply):
        async def handler(request):
            bodies[name] = await request.json()
            return reply()

        return handler

    async def steps():
        return (
            await service.connect(TULIP, "abcd-2345", "tulip_d"),
            await service.switch(TULIP, "alt"),
            await service.equip(TULIP, 77),
        )

    connected, switched, equipped = with_site(
        monkeypatch,
        [
            ("POST", "discord/connect/", recorder("connect", lambda: _ok({"main": "Main", "accounts": ["Main"], "active": "Main"}))),
            ("POST", f"discord/{TULIP}/switch/", recorder("switch", lambda: _ok({"active": "Alt"}))),
            ("POST", f"discord/{TULIP}/equip/", recorder("equip", lambda: _fail("rate_limited", 429, retry_after=12))),
        ],
        steps,
    )

    assert bodies == {
        "connect": {"discord_user_id": str(TULIP), "code": "abcd-2345", "discord_name": "tulip_d"},
        "switch": {"username": "alt"},
        "equip": {"skin_id": 77},
    }
    assert service.rows_of(connected) == [{"bonk_username": "Main", "is_main": True, "is_active": True}]
    assert switched.data == {"active": "Alt"}
    assert (equipped.ok, equipped.error, equipped.retry_after) == (False, "rate_limited", 12)


def test_nothing_goes_to_the_site_before_the_switch_over(monkeypatch):
    monkeypatch.delenv("BONKVERSE_ACCOUNTS")

    async def never(*args, **kwargs):
        raise AssertionError("called the site")

    monkeypatch.setattr(site, "_read", never)

    async def steps():
        return (
            await service.connect(TULIP, "abcd-2345", "tulip_d"),
            await service.switch(TULIP, "alt"),
            await service.equip(TULIP, 77),
        )

    assert all(outcome.error == "not_ready" for outcome in asyncio.run(steps()))
