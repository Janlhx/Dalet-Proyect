"""Avisos fijos del chat (cooldown, presupuesto, "no me repitas"): uno por ventana, luego como
mucho una reacción cada 5 min y si no, silencio. Nunca "escribiendo..." ni LLM."""

import asyncio
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from handlers.dalet_nlpchat import NOTICE_KEYS, DaletNLPChat
from services import ai_budget as budget_mod
from services.notice_throttle import NOTICE_REACTION, REACT, SEND, SILENT, NoticeThrottle
from ui.locales import t


class Clock:
    def __init__(self, now=1_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


def _perms(**kw):
    base = dict(send_messages=True, send_messages_in_threads=True, add_reactions=True, read_message_history=True)
    base.update(kw)
    return discord.Permissions(**base)


def _message(user_id=2, channel_id=3, guild_id=1, perms=None, content="dalet hola"):
    msg = MagicMock()
    msg.author.bot = False
    msg.author.id = user_id
    msg.author.display_name = "kuro"
    msg.guild.id = guild_id
    msg.channel.id = channel_id
    msg.channel.name = "general"
    msg.content = content
    msg.reference = None
    msg.mentions = []
    msg.reply = AsyncMock()
    msg.channel.send = AsyncMock()
    msg.add_reaction = AsyncMock()
    msg.channel.typing = MagicMock(side_effect=AssertionError("no debe mostrar typing"))
    msg.channel.permissions_for = MagicMock(return_value=perms or _perms())
    return msg


def _cog(lang="es", clock=None):
    from cachetools import TTLCache

    cog = DaletNLPChat.__new__(DaletNLPChat)
    cog.bot = MagicMock()
    cog.bot.global_error_cooldown = 0
    cog.bot.global_consecutive_429s = 0
    cog.bot.admin_repo.resolve_language = AsyncMock(return_value=lang)
    cog.bot.nlp_service.generate_reply = AsyncMock(side_effect=AssertionError("no debe llamar al LLM"))
    cog.bot.memory_service.get_relevant_context = AsyncMock(side_effect=AssertionError("no debe leer memoria"))
    cog.error_cooldown = 0.0
    cog.active_user_responses = set()
    cog.notice_throttle = NoticeThrottle(clock=clock or Clock())
    cog._last_repeat_notice = TTLCache(maxsize=100, ttl=3600)
    return cog


@pytest.fixture
def exhausted(monkeypatch):
    """Presupuesto de usuario agotado para el usuario 2."""
    b = budget_mod.AiBudget()
    b.unlimited_servers = set()
    b.user_limit = 100
    b.server_limit = 1000
    b.user_tokens[2] = 100
    monkeypatch.setattr(budget_mod, "ai_budget", b)
    return b


def _sent(msg):
    return msg.reply.await_count + msg.channel.send.await_count


# -- NoticeThrottle -----------------------------------------------------------


def test_throttle_send_then_one_reaction_then_silence():
    th = NoticeThrottle()
    key = ("notice", "repeat", 3, 2)
    assert th.decide(key, now=0) == SEND
    assert th.decide(key, now=5) == REACT
    assert th.decide(key, now=10) == SILENT
    assert th.decide(key, now=299) == SILENT
    assert th.decide(key, now=310) == REACT
    assert th.decide(key, now=320) == SILENT
    assert th.decide(key, now=601) == SEND  # nueva ventana de 10 min


def test_throttle_budget_key_resets_with_new_day():
    th = NoticeThrottle()
    assert th.decide_budget("user", "2026-12-15", 1, 3, 2, now=0) == SEND
    assert th.decide_budget("user", "2026-12-15", 1, 3, 2, now=7200) == REACT
    assert th.decide_budget("user", "2026-12-16", 1, 3, 2, now=7201) == SEND


def test_throttle_server_budget_is_per_channel_not_per_user():
    th = NoticeThrottle()
    assert th.decide_budget("server", "d", 1, 3, 2, now=0) == SEND
    assert th.decide_budget("server", "d", 1, 3, 9, now=1) == REACT  # otro usuario, mismo canal
    assert th.decide_budget("server", "d", 1, 4, 9, now=2) == SEND  # otro canal


# -- presupuesto en el chat ---------------------------------------------------


def test_budget_notice_once_then_one_reaction_then_silent(exhausted):
    clock = Clock()
    cog = _cog(clock=clock)
    msgs = [_message() for _ in range(6)]

    async def go():
        for m in msgs:
            clock.now += 10
            await cog.generate_response(m, is_direct_mention=True)

    asyncio.run(go())
    assert sum(_sent(m) for m in msgs) == 1
    assert sum(m.add_reaction.await_count for m in msgs) == 1
    assert msgs[1].add_reaction.await_args.args[0] == NOTICE_REACTION
    text = msgs[0].reply.await_args.args[0]
    assert text in [t(k, "es") for k in NOTICE_KEYS["budget_user"]]
    cog.bot.nlp_service.generate_reply.assert_not_awaited()


def test_budget_reaction_again_after_five_minutes(exhausted):
    clock = Clock()
    cog = _cog(clock=clock)
    first, second, third, later = (_message() for _ in range(4))

    async def go():
        await cog.generate_response(first, is_direct_mention=True)
        clock.now += 30
        await cog.generate_response(second, is_direct_mention=True)
        clock.now += 60
        await cog.generate_response(third, is_direct_mention=True)
        clock.now += 300
        await cog.generate_response(later, is_direct_mention=True)

    asyncio.run(go())
    assert _sent(first) == 1
    assert second.add_reaction.await_count == 1
    assert third.add_reaction.await_count == 0 and _sent(third) == 0
    assert later.add_reaction.await_count == 1 and _sent(later) == 0


def test_budget_notice_resets_next_budget_day(exhausted, monkeypatch):
    cog = _cog()
    a, b = _message(), _message()
    asyncio.run(cog.generate_response(a, is_direct_mention=True))
    # Nuevo día de presupuesto y el usuario sigue agotado: se vuelve a avisar una vez
    monkeypatch.setattr(budget_mod.AiBudget, "day", property(lambda self: "2099-01-01"))
    asyncio.run(cog.generate_response(b, is_direct_mention=True))
    assert _sent(a) == 1 and _sent(b) == 1


def test_budget_users_and_channels_independent(exhausted):
    exhausted.user_tokens[5] = 100
    cog = _cog()
    m1 = _message(user_id=2, channel_id=3)
    m2 = _message(user_id=5, channel_id=3)
    m3 = _message(user_id=2, channel_id=4)

    async def go():
        for m in (m1, m2, m3):
            await cog.generate_response(m, is_direct_mention=True)

    asyncio.run(go())
    assert _sent(m1) == _sent(m2) == _sent(m3) == 1


def test_server_budget_notice_once_per_channel(exhausted):
    exhausted.user_tokens.clear()
    exhausted.server_tokens[1] = 1000
    cog = _cog()
    m1 = _message(user_id=2, channel_id=3)
    m2 = _message(user_id=7, channel_id=3)
    m3 = _message(user_id=7, channel_id=4)

    async def go():
        for m in (m1, m2, m3):
            await cog.generate_response(m, is_direct_mention=True)

    asyncio.run(go())
    assert _sent(m1) == 1 and _sent(m2) == 0 and m2.add_reaction.await_count == 1
    assert _sent(m3) == 1
    assert m1.reply.await_args.args[0] in [t(k, "es") for k in NOTICE_KEYS["budget_server"]]


def test_budget_proactive_is_silent(exhausted):
    cog = _cog()
    m = _message()
    asyncio.run(cog.generate_response(m, is_direct_mention=False, trigger_type="proactive"))
    assert _sent(m) == 0 and m.add_reaction.await_count == 0


def test_budget_no_reaction_without_permission(exhausted):
    cog = _cog()
    first = _message()
    second = _message(perms=_perms(add_reactions=False))
    asyncio.run(cog.generate_response(first, is_direct_mention=True))
    asyncio.run(cog.generate_response(second, is_direct_mention=True))
    assert second.add_reaction.await_count == 0 and _sent(second) == 0


def test_budget_silent_during_global_pause(exhausted):
    import time

    cog = _cog()
    cog.bot.global_error_cooldown = time.time() + 600
    m = _message()
    asyncio.run(cog._send_budget_notice(m, "user"))
    assert _sent(m) == 0 and m.add_reaction.await_count == 0


# -- cooldown y "no me repitas" -----------------------------------------------


def test_cooldown_notice_throttled_and_auto_deletes():
    clock = Clock()
    cog = _cog(clock=clock)
    msgs = [_message() for _ in range(4)]

    async def go():
        await cog._notify_cooldown(msgs[0], "session", 120)
        clock.now += 15
        await cog._notify_cooldown(msgs[1], "session", 105)
        clock.now += 15
        await cog._notify_cooldown(msgs[2], "session", 90)
        clock.now += 600
        await cog._notify_cooldown(msgs[3], "session", 120)

    asyncio.run(go())
    args, kwargs = msgs[0].reply.await_args
    assert kwargs["delete_after"] == 10
    assert args[0] in [t(k, "es", wait="2 min") for k in NOTICE_KEYS["cooldown_session"]]
    assert msgs[1].add_reaction.await_count == 1 and _sent(msgs[1]) == 0
    assert _sent(msgs[2]) == 0 and msgs[2].add_reaction.await_count == 0
    assert _sent(msgs[3]) == 1  # pasaron 10 min: nuevo aviso


def test_cooldown_kinds_are_separate():
    cog = _cog()
    a, b = _message(), _message()
    asyncio.run(cog._notify_cooldown(a, "session", 120))
    asyncio.run(cog._notify_cooldown(b, "user", 3))
    assert _sent(a) == 1 and _sent(b) == 1


def test_repeat_notice_throttled():
    cog = _cog()
    msgs = [_message() for _ in range(3)]

    async def go():
        for m in msgs:
            await cog._send_repeat_notice(m)

    asyncio.run(go())
    assert _sent(msgs[0]) == 1
    assert msgs[1].add_reaction.await_count == 1
    assert _sent(msgs[2]) == 0 and msgs[2].add_reaction.await_count == 0


def test_notice_variant_follows_language():
    en = _cog(lang="en")
    m = _message()
    asyncio.run(en._send_repeat_notice(m))
    assert m.reply.await_args.args[0] in [t(k, "en") for k in NOTICE_KEYS["repeat"]]


def test_notice_variants_exist_in_both_languages_and_differ():
    for kind, keys in NOTICE_KEYS.items():
        assert len(keys) >= 3, kind
        for lang in ("en", "es"):
            lines = [t(k, lang, wait="5s") for k in keys]
            assert all(line and not line.startswith("chat.") for line in lines), (kind, lang)
            assert len(set(lines)) == len(lines), (kind, lang)
        assert [t(k, "en", wait="5s") for k in keys] != [t(k, "es", wait="5s") for k in keys]


def test_pick_notice_does_not_repeat_last_in_channel():
    cog = _cog()
    lines = [cog._pick_notice("budget_user", "es", 3) for _ in range(20)]
    assert all(a != b for a, b in zip(lines, lines[1:]))
