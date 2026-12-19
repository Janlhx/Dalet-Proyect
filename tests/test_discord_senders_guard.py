"""Pausa global y permisos: ningún módulo escribe en Discord durante un bloqueo de IP o sin permiso."""

import asyncio
import time
from unittest.mock import AsyncMock, MagicMock

import discord

from handlers import dalet_eastereggs as eggs
from handlers.dalet_nlpchat import DaletNLPChat
from services import discord_guard


def _perms(**kw):
    base = dict(send_messages=True, send_messages_in_threads=True, add_reactions=True, read_message_history=True)
    base.update(kw)
    return discord.Permissions(**base)


def _message(content="jai jelou", perms=None):
    msg = MagicMock()
    msg.author.bot = False
    msg.author.id = 2
    msg.author.display_name = "kuro"
    msg.guild.id = 1
    msg.channel.id = 3
    msg.channel.name = "general"
    msg.content = content
    msg.channel.send = AsyncMock()
    msg.reply = AsyncMock()
    msg.add_reaction = AsyncMock()
    msg.reference = None
    msg.mentions = []
    msg.channel.permissions_for = MagicMock(return_value=perms or _perms())
    return msg


def _eggs_cog(paused: bool):
    cog = eggs.EasterEggs.__new__(eggs.EasterEggs)
    cog.bot = MagicMock()
    cog.bot.global_error_cooldown = time.time() + 3600 if paused else 0
    cog.bot.admin_repo.is_channel_locked = AsyncMock(return_value=False)
    cog.is_enabled = AsyncMock(return_value=True)
    cog._user_until, cog._channel_until = {}, {}
    return cog


def test_is_paused_reads_bot_global_cooldown():
    bot = MagicMock()
    bot.global_error_cooldown = 0
    assert not discord_guard.is_paused(bot)
    bot.global_error_cooldown = time.time() + 60
    assert discord_guard.is_paused(bot)


def test_eastereggs_silent_while_paused():
    cog = _eggs_cog(paused=True)
    msg = _message()
    asyncio.run(cog.on_message(msg))
    msg.channel.send.assert_not_awaited()


def test_eastereggs_sends_when_not_paused_and_skips_without_permission():
    cog = _eggs_cog(paused=False)
    msg = _message()
    asyncio.run(cog.on_message(msg))
    msg.channel.send.assert_awaited_once()

    cog = _eggs_cog(paused=False)
    msg = _message(perms=_perms(send_messages=False))
    asyncio.run(cog.on_message(msg))
    msg.channel.send.assert_not_awaited()


def test_eastereggs_429_activates_global_pause():
    cog = _eggs_cog(paused=False)
    cog.bot.global_consecutive_429s = 0
    cog.bot.analytics_repo.log_error = AsyncMock()
    msg = _message()
    resp = MagicMock(status=429, headers={"Retry-After": "120"}, reason="Too Many Requests")
    msg.channel.send.side_effect = discord.HTTPException(resp, "<!doctype html> Cloudflare 1015")
    before = time.time()
    asyncio.run(cog.on_message(msg))
    assert cog.bot.global_error_cooldown >= before + 900
    assert cog.bot.global_consecutive_429s == 1


def test_permission_helpers_and_dm_noop():
    msg = _message(perms=_perms(add_reactions=False))
    assert discord_guard.can_send(msg)
    assert not discord_guard.can_react(msg)
    assert discord_guard.can_reply_with_reference(msg)
    msg = _message(perms=_perms(read_message_history=False))
    assert not discord_guard.can_react(msg)
    assert not discord_guard.can_reply_with_reference(msg)
    dm = _message()
    dm.guild = None
    assert discord_guard.can_send(dm) and discord_guard.can_react(dm)


def _nlp_cog():
    cog = DaletNLPChat.__new__(DaletNLPChat)
    cog.bot = MagicMock()
    cog.bot.global_error_cooldown = 0
    cog.bot.global_consecutive_429s = 0
    cog.error_cooldown = 0.0
    cog.consecutive_429s = 0
    return cog


def test_nlpchat_dalet_on_skips_without_send_permission():
    cog = _nlp_cog()
    msg = _message("dalet on", perms=_perms(send_messages=False))
    asyncio.run(cog.on_message(msg))
    msg.channel.send.assert_not_awaited()


def test_nlpchat_respects_global_pause_set_by_other_cog():
    cog = _nlp_cog()
    cog.bot.global_error_cooldown = time.time() + 3600
    msg = _message("dalet on")
    asyncio.run(cog.on_message(msg))
    msg.channel.send.assert_not_awaited()


def test_nlpchat_generate_response_skips_llm_without_any_permission():
    cog = _nlp_cog()
    cog.active_user_responses = set()
    cog.bot.nlp_service.generate_reply = AsyncMock(return_value="hola")
    msg = _message("dalet hola", perms=_perms(send_messages=False, add_reactions=False))
    asyncio.run(cog.generate_response(msg, is_direct_mention=True))
    cog.bot.nlp_service.generate_reply.assert_not_awaited()
    msg.reply.assert_not_awaited()
    msg.channel.send.assert_not_awaited()


def test_long_reply_is_split_first_as_reply_rest_as_send():
    cog = _nlp_cog()
    msg = _message()
    text = ("palabra " * 300).strip()  # ~2400 caracteres
    asyncio.run(cog._send_reply_chunks(msg, text))
    msg.reply.assert_awaited_once()
    assert len(msg.reply.await_args.args[0]) <= 2000
    assert msg.channel.send.await_count == 1
    sent = msg.reply.await_args.args[0] + msg.channel.send.await_args.args[0]
    assert sent == text


def test_reply_fallback_resends_only_the_chunk_and_plain_send_without_history():
    cog = _nlp_cog()
    msg = _message()
    resp = MagicMock(status=400, headers={}, reason="Bad Request")
    msg.reply.side_effect = discord.HTTPException(resp, {"code": 50035, "message": "Invalid Form Body"})
    text = ("palabra " * 300).strip()
    asyncio.run(cog._send_reply_chunks(msg, text))
    assert msg.channel.send.await_count == 2
    assert all(len(c.args[0]) <= 2000 for c in msg.channel.send.await_args_list)

    msg = _message(perms=_perms(read_message_history=False))
    asyncio.run(cog._send_reply_chunks(msg, "hola"))
    msg.reply.assert_not_awaited()
    msg.channel.send.assert_awaited_once()
