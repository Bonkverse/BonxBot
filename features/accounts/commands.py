"""bonk.io accounts on Discord: /connect, /accounts, /switch, /equip, /whois,
and /setmain and /unlink, which point to Settings on bonkverse.io.

Owns: the commands and what they say. Links live on bonkverse.io (RFC-0003
phase 7): a member signs in there, gets a code under Settings → Discord, and
runs /connect with it. Their main and their alts are the site's group of
accounts; /switch picks which of them Discord uses (skins are credited to
it, /collect and /equip act as it).
Does not own: where the answers come from (service.py) or the site's rules.

Every reply is an embed. Results are in the channel; /connect, /switch,
/equip and every problem are only for the person who ran the command.
Replies never ping anyone.
"""

from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from features.accounts import service
from features.accounts.embeds import HOW_TO_LINK, SETTINGS_URL, SUCCESS, account_embed, problem_embed
from utils.ui import send

SITE_DOWN = "bonkverse.io isn't answering right now. Try again in a minute."
NOT_READY = "Linking through bonkverse.io isn't switched on yet. Check back soon."

CONNECT_PROBLEMS = {
    "invalid_code": "That code doesn't match. Copy it again from Settings on bonkverse.io.",
    "code_expired": "That code has expired. Get a new one in Settings on bonkverse.io.",
    "try_again": "That didn't go through. Try again in a moment.",
}

EQUIP_PROBLEMS = {
    "invalid_skin": "That isn't a Bonkverse skin id. It's the number in the skin's link.",
    "skin_not_found": "There's no Bonkverse skin with that id.",
    "invalid_slot": "Pick a slot from 1 to 5.",
    "wear_in_progress": "Your last skin is still being put on. Try again in a few seconds.",
    "avatar_too_big": "That skin has more shapes than bonk.io allows, so it can't be worn.",
    "unavailable": "bonk.io isn't answering right now. Try again in a minute.",
    "rejected": "bonk.io turned that skin down.",
}


async def _reply(interaction: discord.Interaction, embed: discord.Embed, *, private: bool = False):
    await send(interaction, embed, private=private)


def _site_problem(error: str | None, problems: dict[str, str] | None = None) -> str:
    if error == "not_ready":
        return NOT_READY
    if error == "not_linked":
        return f"You haven't linked a bonk.io account. {HOW_TO_LINK}"
    if error == "not_your_account":
        return "That isn't one of your linked accounts. Pick one from the list as you type, or see `/accounts`."
    return (problems or {}).get(error or "", SITE_DOWN)


def _equip_problem(outcome: service.Outcome) -> str:
    if outcome.error == "not_connected":
        name = f"**{outcome.account}**" if outcome.account else "that account"
        return (
            f"Bonkverse can't put skins on {name} yet. Use Wear once on bonkverse.io "
            "while signed in as it, then try again."
        )
    if outcome.error == "rate_limited":
        wait = f" Try again in {outcome.retry_after}s." if outcome.retry_after else " Try again in a bit."
        return "That's a lot of skins in a short time." + wait
    return _site_problem(outcome.error, EQUIP_PROBLEMS)


def _account_lines(rows: list[dict], *, show_active: bool) -> str:
    lines = []
    for row in rows:
        name = f"**{row['bonk_username']}**"
        notes = []
        if row["is_main"]:
            notes.append("main")
        if show_active and row["is_active"]:
            notes.append("Discord uses this one")
        lines.append(("⭐ " if row["is_main"] else "• ") + name + (f" ({', '.join(notes)})" if notes else ""))
    return "\n".join(lines)


def _points_to_settings(what: str) -> discord.Embed:
    return account_embed(
        "⚙️ That's in Settings now",
        f"{what} on [bonkverse.io Settings]({SETTINGS_URL}). "
        "Use `/switch` to pick which of your accounts Discord uses.",
    )


class Accounts(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="connect", description="Link your bonk.io accounts with a code from bonkverse.io 🔗")
    @app_commands.describe(code="The code from Settings → Discord on bonkverse.io")
    async def connect(self, interaction: discord.Interaction, code: app_commands.Range[str, 1, 32]):
        outcome = await service.connect(interaction.user.id, code, interaction.user.name)
        if not outcome.ok:
            await _reply(interaction, problem_embed(_site_problem(outcome.error, CONNECT_PROBLEMS)), private=True)
            return
        rows = service.rows_of(outcome)
        embed = account_embed("✅ Linked", _account_lines(rows, show_active=len(rows) > 1), SUCCESS)
        if len(rows) > 1:
            embed.set_footer(text="Skins are credited to the account Discord uses. Change it with /switch.")
        await _reply(interaction, embed, private=True)

    @app_commands.command(name="accounts", description="See your linked bonk.io accounts")
    async def accounts(self, interaction: discord.Interaction):
        rows = await service.accounts_of(interaction.user.id, viewer=interaction.user.id)
        if not rows:
            text = f"None linked yet. {HOW_TO_LINK}" if service.uses_site() else "None linked yet."
            await _reply(interaction, account_embed("🔗 Your bonk.io accounts", text))
            return
        embed = account_embed(
            "🔗 Your bonk.io accounts", _account_lines(rows, show_active=service.uses_site() and len(rows) > 1)
        )
        if service.uses_site():
            embed.set_footer(text="Pick the one Discord uses with /switch. Add or remove accounts in Settings on bonkverse.io.")
        await _reply(interaction, embed)

    @app_commands.command(name="switch", description="Choose which of your accounts Discord uses")
    @app_commands.describe(bonk_username="One of your linked accounts")
    async def switch(self, interaction: discord.Interaction, bonk_username: str):
        outcome = await service.switch(interaction.user.id, bonk_username.strip())
        if not outcome.ok:
            await _reply(interaction, problem_embed(_site_problem(outcome.error)), private=True)
            return
        name = outcome.data["active"]
        embed = account_embed(
            "🎮 Switched",
            f"Discord uses **{name}** now: skins you submit are credited to it, "
            "and `/collect` and `/equip` act as it.",
            SUCCESS,
        )
        await _reply(interaction, embed, private=True)

    @app_commands.command(name="equip", description="Wear a Bonkverse skin on bonk.io 👕")
    @app_commands.describe(skin_id="The skin's number on bonkverse.io", slot="Avatar slot 1–5 (your current one if empty)")
    async def equip(
        self,
        interaction: discord.Interaction,
        skin_id: app_commands.Range[int, 1],
        slot: app_commands.Range[int, 1, 5] | None = None,
    ):
        await interaction.response.defer(ephemeral=True, thinking=True)
        outcome = await service.equip(interaction.user.id, skin_id, slot)
        if not outcome.ok:
            await _reply(interaction, problem_embed(_equip_problem(outcome)), private=True)
            return
        embed = account_embed(
            "👕 Equipped",
            f"**{outcome.data['account']}** is wearing skin #{outcome.data['skin_id']} "
            f"in slot {outcome.data['slot']}.",
            SUCCESS,
        )
        await _reply(interaction, embed, private=True)

    @app_commands.command(name="setmain", description="Choose your main account (on bonkverse.io)")
    @app_commands.describe(bonk_username="One of your linked accounts")
    async def setmain(self, interaction: discord.Interaction, bonk_username: str):
        if service.uses_site():
            await _reply(interaction, _points_to_settings("Choose your main account"), private=True)
            return
        name = await service.set_main(interaction.user.id, bonk_username)
        if name:
            embed = account_embed("⭐ Main account", f"**{name}** is now your main account.", SUCCESS)
        else:
            embed = problem_embed(f"**{bonk_username}** isn't one of your linked accounts. See `/accounts`.")
        await _reply(interaction, embed, private=not name)

    @app_commands.command(name="unlink", description="Remove a linked account (on bonkverse.io)")
    @app_commands.describe(bonk_username="One of your linked accounts")
    async def unlink(self, interaction: discord.Interaction, bonk_username: str):
        if service.uses_site():
            await _reply(interaction, _points_to_settings("Remove an account, or unlink Discord,"), private=True)
            return
        name = await service.unlink(interaction.user.id, bonk_username)
        if name:
            embed = account_embed("Unlinked", f"**{name}** is no longer linked to you.", SUCCESS)
        else:
            embed = problem_embed(f"**{bonk_username}** isn't one of your linked accounts. See `/accounts`.")
        await _reply(interaction, embed, private=not name)

    @switch.autocomplete("bonk_username")
    @setmain.autocomplete("bonk_username")
    @unlink.autocomplete("bonk_username")
    async def _own_accounts(self, interaction: discord.Interaction, current: str):
        try:
            rows = await service.accounts_of(interaction.user.id, viewer=interaction.user.id)
        except service.AccountsUnavailable:
            return []
        return [
            app_commands.Choice(name=row["bonk_username"], value=row["bonk_username"])
            for row in rows
            if current.casefold() in row["bonk_username"].casefold()
        ][:25]

    @app_commands.command(name="whois", description="Who's who between Discord and bonk.io")
    @app_commands.describe(member="A Discord member", bonk_username="A bonk.io username")
    async def whois(
        self,
        interaction: discord.Interaction,
        member: discord.Member | None = None,
        bonk_username: str | None = None,
    ):
        if member is None and not (bonk_username and bonk_username.strip()):
            await _reply(
                interaction,
                problem_embed("Pick a Discord `member` or type a `bonk_username`, and I'll show who it links to."),
                private=True,
            )
            return
        if member is not None:
            rows = await service.accounts_of(member.id, viewer=interaction.user.id)
            if not rows:
                text = f"{member.mention} hasn't linked a bonk.io account."
            else:
                text = f"{member.mention} → " + ", ".join(
                    f"**{r['bonk_username']}**" + (" (main)" if r["is_main"] else "") for r in rows
                )
        else:
            name = bonk_username.strip()
            owner = await service.owner_of(name)
            text = (
                f"**{owner['bonk_username']}** → <@{owner['discord_user_id']}>"
                if owner
                else f"No one has linked **{name}**."
            )
        await _reply(interaction, account_embed("🔎 Who is it?", text))


async def setup(bot):
    await bot.add_cog(Accounts(bot))
