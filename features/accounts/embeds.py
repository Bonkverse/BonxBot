"""The look and words every account message shares. Colors come from utils/ui.py."""

import discord

from services.bonkverse_client import BONKVERSE_API_URL
from utils.ui import INFO, PROBLEM, SUCCESS, card, problem

__all__ = ["INFO", "PROBLEM", "SUCCESS", "HOW_TO_LINK", "SETTINGS_URL", "account_embed", "problem_embed"]

SETTINGS_URL = f"{BONKVERSE_API_URL}/settings/profile/#discord"

# Every "link your account first" message ends with this.
HOW_TO_LINK = (
    f"Sign in on bonkverse.io, get a code under [Settings → Discord]({SETTINGS_URL}), "
    "then run `/connect` with it."
)


def account_embed(title: str, description: str, color=INFO) -> discord.Embed:
    return card(title, description, color)


def problem_embed(text: str) -> discord.Embed:
    return problem(text)
