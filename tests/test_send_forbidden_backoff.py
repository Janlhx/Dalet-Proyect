"""403 (50013 Missing Permissions) al escribir: el canal queda 10 min sin envíos, se registra como
WARNING con el id del canal y no se reintenta con otra petición."""

import asyncio
import logging
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from handlers.dalet_nlpchat import DaletNLPChat
from services import discord_guard


@pytest.fixture(autouse=True)
def _clean_backoff():
    discord_guard._no_send_until.clear()
    yield
    discord_guard._no_send_until.clear()


def _forbidden(code=50013):
    resp = MagicMock()
    resp.status = 403
    resp.reason = "Forbidden"
    return discord.Forbidden(resp, {"code": code, "message": "Missing Permissions"})


def _perms(**kw):
    base = dict(send_messages=True, send_messages_in_threads=True, add_reactions=True, read_message_history=True)
    base.update(kw)
    return discord.Permissions(**base)


def _message(channel_id=3, perms=None):
    msg = MagicMock()
    msg.author.id = 2
    msg.guild.id = 1
    msg.channel.id = channel_id
    msg.channel.send = AsyncMock()
    msg.reply = AsyncMock()
    msg.channel.permissions_for = MagicMock(return_value=perms or _perms())
    return msg


def _cog():
    cog = DaletNLPChat.__new__(DaletNLPChat)
    cog.bot = MagicMock()
    cog.bot.global_error_cooldown = 0
    cog.error_cooldown = 0.0
    return cog


def test_forbidden_50013_blocks_channel_for_ten_minutes(caplog):
    msg = _message()
    assert discord_guard.can_send(msg)
    with caplog.at_level(logging.WARNING, logger="dalet.discord_guard"):
        assert discord_guard.handle_send_forbidden(_forbidden(), msg.channel, "send_message")
    assert not discord_guard.can_send(msg)
    assert discord_guard.can_send(_message(channel_id=4))  # otros canales no se tocan
    rec = [r for r in caplog.records if "50013" in r.getMessage()]
    assert rec and rec[0].levelno == logging.WARNING and "3" in rec[0].getMessage()

    now = discord_guard._no_send_until[3]
    assert discord_guard.is_send_blocked(3, now=now - 1)
    assert not discord_guard.is_send_blocked(3, now=now + 1)


def test_other_403_codes_log_warning_without_blocking():
    msg = _message()
    assert discord_guard.handle_send_forbidden(_forbidden(code=50001), msg.channel)
    assert discord_guard.can_send(msg)


def test_non_403_is_not_handled():
    resp = MagicMock(status=500, reason="err")
    assert not discord_guard.handle_send_forbidden(discord.HTTPException(resp, "boom"), MagicMock(id=3))


def test_locked_thread_needs_manage_threads():
    msg = _message()
    thread = MagicMock(spec=discord.Thread)
    thread.id = 9
    thread.locked = True
    thread.permissions_for = MagicMock(return_value=_perms())
    msg.channel = thread
    assert not discord_guard.can_send(msg)
    thread.permissions_for = MagicMock(return_value=_perms(manage_threads=True))
    assert discord_guard.can_send(msg)
    thread.locked = False
    thread.permissions_for = MagicMock(return_value=_perms(send_messages_in_threads=False))
    assert not discord_guard.can_send(msg)


def test_channel_override_denying_send_is_respected():
    msg = _message(perms=_perms(send_messages=False))
    assert not discord_guard.can_send(msg)


def test_reply_403_does_not_fall_back_to_channel_send():
    cog = _cog()
    msg = _message()
    msg.reply = AsyncMock(side_effect=_forbidden())
    with pytest.raises(discord.Forbidden):
        asyncio.run(cog._send_reply_chunks(msg, "hola"))
    msg.channel.send.assert_not_awaited()


def test_reply_404_still_falls_back_to_channel_send():
    cog = _cog()
    msg = _message()
    resp = MagicMock(status=404, reason="Not Found")
    msg.reply = AsyncMock(side_effect=discord.NotFound(resp, {"code": 10008, "message": "Unknown Message"}))
    asyncio.run(cog._send_reply_chunks(msg, "hola"))
    msg.channel.send.assert_awaited_once()


def test_chunked_send_stops_when_channel_gets_blocked():
    cog = _cog()
    msg = _message()

    async def reply(*a, **k):
        discord_guard.mark_no_send(msg.channel.id)

    msg.reply = AsyncMock(side_effect=reply)
    asyncio.run(cog._send_reply_chunks(msg, "a" * 4500))
    msg.channel.send.assert_not_awaited()


def test_cooldown_notice_403_marks_channel_and_logs_warning(caplog):
    cog = _cog()
    from services.notice_throttle import NoticeThrottle

    cog.notice_throttle = NoticeThrottle()
    cog._last_repeat_notice = {}
    cog.bot.admin_repo.resolve_language = AsyncMock(return_value="es")
    msg = _message()
    msg.reply = AsyncMock(side_effect=_forbidden())
    with caplog.at_level(logging.WARNING):
        asyncio.run(cog._notify_cooldown(msg, "user", 5))
    assert discord_guard.is_send_blocked(3)
    assert not any(r.levelno >= logging.ERROR for r in caplog.records)
