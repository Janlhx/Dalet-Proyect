"""Bloqueo de IP de Discord (429 de Cloudflare): pausa larga y silencio total, incluido 'dalet on'."""

import asyncio
import time
from unittest.mock import AsyncMock, MagicMock

import discord

from handlers.dalet_nlpchat import DaletNLPChat


class FakeHTTP429(discord.HTTPException):
    """429 como lo lanza discord.py cuando Cloudflare bloquea la IP (cuerpo HTML)."""

    def __init__(self, retry_after=None):
        headers = {"CF-Ray": "abc123-PDX"}
        if retry_after is not None:
            headers["Retry-After"] = str(retry_after)
        self.response = MagicMock(status=429, headers=headers, reason="Too Many Requests")
        self.status = 429
        self.code = 0
        self.text = "<!doctype html> Error 1015 You are being rate limited (Cloudflare)"
        Exception.__init__(self, "429 Too Many Requests")


def _make_cog():
    cog = DaletNLPChat.__new__(DaletNLPChat)
    cog.bot = MagicMock()
    cog.bot.global_consecutive_429s = 0
    cog.bot.global_error_cooldown = 0
    cog.bot.analytics_repo.log_error = AsyncMock()
    cog.error_cooldown = 0.0
    cog.consecutive_429s = 0
    return cog


def test_retry_after_is_respected():
    cog = _make_cog()
    before = time.time()
    asyncio.run(cog._handle_429(FakeHTTP429(retry_after=53267), "login"))
    assert cog.error_cooldown >= before + 53267
    assert cog.bot.global_error_cooldown == cog.error_cooldown
    args = cog.bot.analytics_repo.log_error.await_args.args
    assert args[0] == "discord_429_ip_block"


def test_without_retry_after_pauses_long_and_caps():
    cog = _make_cog()
    before = time.time()
    first = asyncio.run(cog._handle_429(FakeHTTP429(), "send_message"))
    assert first >= 900
    assert cog.error_cooldown >= before + 900

    last = first
    for _ in range(6):
        last = asyncio.run(cog._handle_429(FakeHTTP429(), "send_message"))
    assert 3600 <= last <= 3600 + 60


def test_dalet_on_is_silent_during_block():
    cog = _make_cog()
    cog.error_cooldown = time.time() + 3600

    msg = MagicMock()
    msg.author.bot = False
    msg.guild.id = 1
    msg.author.id = 2
    msg.channel.id = 3
    msg.channel.name = "general"
    msg.content = "dalet on"
    msg.channel.send = AsyncMock()

    asyncio.run(cog.on_message(msg))
    msg.channel.send.assert_not_awaited()


def test_dalet_on_answers_when_not_blocked():
    cog = _make_cog()

    msg = MagicMock()
    msg.author.bot = False
    msg.guild.id = 1
    msg.author.id = 2
    msg.channel.id = 3
    msg.channel.name = "general"
    msg.content = "dalet on"
    msg.channel.send = AsyncMock()

    asyncio.run(cog.on_message(msg))
    msg.channel.send.assert_awaited_once_with("estoy on")
