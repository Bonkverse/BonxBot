"""What the account commands reply (features/accounts/commands.py).

Every reply is an embed. Results go in the channel; /connect, /switch, /equip
and every problem are only for the person who ran the command. The service
is faked: no database or bonkverse.io needed.
"""

import asyncio

import discord
import pytest

from features.accounts import commands, service

TULIP = 1009876543210987654


class FakeResponse:
    def __init__(self):
        self.sent = None
        self.deferred = None

    async def send_message(self, content=None, **kwargs):
        self.sent = {"content": content, **kwargs}

    async def defer(self, **kwargs):
        self.deferred = kwargs

    def is_done(self):
        return self.sent is not None or self.deferred is not None


class FakeFollowup:
    def __init__(self, response):
        self.response = response

    async def send(self, content=None, **kwargs):
        self.response.sent = {"content": content, **kwargs}


class FakeUser:
    id = TULIP
    name = "tulip_d"
    mention = f"<@{TULIP}>"


class FakeInteraction:
    def __init__(self):
        self.user = FakeUser()
        self.response = FakeResponse()
        self.followup = FakeFollowup(self.response)


class FakeMember:
    id = 42
    mention = "<@42>"


def call(command, *args, **kwargs):
    interaction = FakeInteraction()
    cog = commands.Accounts(bot=None)
    asyncio.run(command.callback(cog, interaction, *args, **kwargs))
    sent = interaction.response.sent
    assert sent["content"] is None
    assert isinstance(sent["embed"], discord.Embed)
    return sent, sent["embed"]


def _row(name, main=False, active=False):
    return {"bonk_username": name, "is_main": main, "is_active": active}


def _fake(monkeypatch, name, result):
    calls = []

    async def fake(*args, **kwargs):
        calls.append((args, kwargs))
        return result

    monkeypatch.setattr(service, name, fake)
    return calls


@pytest.fixture
def on_site(monkeypatch):
    monkeypatch.setenv("BONKVERSE_ACCOUNTS", "1")


@pytest.fixture
def before_switch_over(monkeypatch):
    monkeypatch.delenv("BONKVERSE_ACCOUNTS", raising=False)


# --- /connect --------------------------------------------------------------------------


def test_connect_lists_the_accounts_privately(monkeypatch, on_site):
    calls = _fake(
        monkeypatch,
        "connect",
        service.Outcome(data={"main": "The Saucy Tulip", "accounts": ["The Saucy Tulip", "Tulip Alt"], "active": "The Saucy Tulip"}),
    )

    sent, embed = call(commands.Accounts.connect, "abcd-2345")

    assert calls == [((TULIP, "abcd-2345", "tulip_d"), {})]
    assert sent["ephemeral"] is True
    assert embed.title == "✅ Linked"
    assert embed.description == (
        "⭐ **The Saucy Tulip** (main, Discord uses this one)\n• **Tulip Alt**"
    )
    assert "/switch" in embed.footer.text


@pytest.mark.parametrize(
    "error, says",
    [
        ("invalid_code", "doesn't match"),
        ("code_expired", "expired"),
        ("unreachable", "isn't answering"),
        ("not_ready", "isn't switched on yet"),
    ],
)
def test_connect_problems_are_private(monkeypatch, on_site, error, says):
    _fake(monkeypatch, "connect", service.Outcome(error=error))

    sent, embed = call(commands.Accounts.connect, "nope")

    assert sent["ephemeral"] is True and embed.title == "Can't do that"
    assert says in embed.description


# --- /accounts ----------------------------------------------------------------------------


def test_accounts_marks_the_main_and_the_one_discord_uses(monkeypatch, on_site):
    _fake(monkeypatch, "accounts_of", [_row("Tulip Alt", active=True), _row("The Saucy Tulip", main=True)])

    sent, embed = call(commands.Accounts.accounts)

    assert sent["ephemeral"] is False
    assert embed.description == "• **Tulip Alt** (Discord uses this one)\n⭐ **The Saucy Tulip** (main)"
    assert "/switch" in embed.footer.text and "Settings" in embed.footer.text


def test_accounts_when_none_says_how_to_link(monkeypatch, on_site):
    _fake(monkeypatch, "accounts_of", [])

    _, embed = call(commands.Accounts.accounts)

    assert "/connect" in embed.description and "Settings → Discord" in embed.description


def test_accounts_before_the_switch_over(monkeypatch, before_switch_over):
    _fake(monkeypatch, "accounts_of", [_row("The Saucy Tulip", main=True, active=True), _row("Tulip Alt")])

    _, embed = call(commands.Accounts.accounts)

    assert embed.description == "⭐ **The Saucy Tulip** (main)\n• **Tulip Alt**"
    assert embed.footer.text is None


# --- /switch and /equip --------------------------------------------------------------------


def test_switch(monkeypatch, on_site):
    _fake(monkeypatch, "switch", service.Outcome(data={"active": "Tulip Alt"}))
    sent, embed = call(commands.Accounts.switch, "tulip alt")
    assert (sent["ephemeral"], embed.title) == (True, "🎮 Switched")
    assert "**Tulip Alt**" in embed.description

    _fake(monkeypatch, "switch", service.Outcome(error="not_your_account"))
    sent, embed = call(commands.Accounts.switch, "Somepoop")
    assert sent["ephemeral"] is True and "isn't one of your linked accounts" in embed.description


def test_equip(monkeypatch, on_site):
    calls = _fake(monkeypatch, "equip", service.Outcome(data={"account": "Tulip Alt", "slot": 2, "skin_id": 77}))

    sent, embed = call(commands.Accounts.equip, 77, 2)

    assert calls == [((TULIP, 77, 2), {})]
    assert (sent["ephemeral"], embed.title) == (True, "👕 Equipped")
    assert embed.description == "**Tulip Alt** is wearing skin #77 in slot 2."


@pytest.mark.parametrize(
    "outcome, says",
    [
        (service.Outcome(error="not_connected", account="Tulip Alt"), "Use Wear once on bonkverse.io while signed in as it"),
        (service.Outcome(error="rate_limited", retry_after=30), "Try again in 30s."),
        (service.Outcome(error="skin_not_found"), "no Bonkverse skin with that id"),
        (service.Outcome(error="not_linked"), "/connect"),
    ],
)
def test_equip_problems(monkeypatch, on_site, outcome, says):
    _fake(monkeypatch, "equip", outcome)

    sent, embed = call(commands.Accounts.equip, 77)

    assert sent["ephemeral"] is True and says in embed.description


# --- /setmain and /unlink ---------------------------------------------------------------------


@pytest.mark.parametrize("command", [commands.Accounts.setmain, commands.Accounts.unlink])
def test_setmain_and_unlink_point_to_settings(monkeypatch, on_site, command):
    calls = _fake(monkeypatch, "set_main", "never")

    sent, embed = call(command, "Tulip Alt")

    assert sent["ephemeral"] is True and embed.title == "⚙️ That's in Settings now"
    assert "/settings/profile/#discord" in embed.description
    assert calls == []


@pytest.mark.parametrize(
    "command, service_name, ok_title",
    [
        (commands.Accounts.setmain, "set_main", "⭐ Main account"),
        (commands.Accounts.unlink, "unlink", "Unlinked"),
    ],
)
def test_setmain_and_unlink_before_the_switch_over(monkeypatch, before_switch_over, command, service_name, ok_title):
    _fake(monkeypatch, service_name, "Tulip Alt")
    sent, embed = call(command, "tulip alt")
    assert (sent["ephemeral"], embed.title, embed.color) == (False, ok_title, discord.Color.green())

    _fake(monkeypatch, service_name, None)
    sent, embed = call(command, "Somepoop")
    assert (sent["ephemeral"], embed.title) == (True, "Can't do that")
    assert "**Somepoop** isn't one of your linked accounts" in embed.description


# --- /whois ------------------------------------------------------------------------------------


def test_whois_by_member_asks_as_the_viewer(monkeypatch, on_site):
    calls = _fake(monkeypatch, "accounts_of", [_row("Somepoop", main=True)])

    sent, embed = call(commands.Accounts.whois, member=FakeMember())

    assert calls == [((42,), {"viewer": TULIP})]  # the site decides which alts the viewer sees
    assert sent["ephemeral"] is False
    assert embed.description == "<@42> → **Somepoop** (main)"
    assert sent["allowed_mentions"].users is False  # names them without pinging


def test_whois_by_name(monkeypatch, on_site):
    _fake(monkeypatch, "owner_of", {"bonk_username": "Somepoop", "discord_user_id": 42})

    sent, embed = call(commands.Accounts.whois, bonk_username="somepoop")

    assert sent["ephemeral"] is False
    assert embed.description == "**Somepoop** → <@42>"


def test_whois_needs_something():
    sent, embed = call(commands.Accounts.whois)

    assert sent["ephemeral"] is True
    assert "Pick a Discord `member`" in embed.description
