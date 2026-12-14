"""Spec-027: modo proactivo endurecido (personas, topes por hora, presupuesto propio, pre-filtro)."""
import asyncio
import time
from unittest.mock import AsyncMock, MagicMock

import pytest

from services.ai_budget import AiBudget, AiScope, get_ai_scope, set_ai_scope, set_proactive_scope
from services.proactive import (
    MIN_MESSAGES_BETWEEN_REPLIES, ProactiveGate, ProactiveSettings, build_prefilter_prompt,
    new_channel_state, parse_prefilter,
)

TALK = "imagina que a jeiden se le va la luz en pleno torneo"


def _gate(**kw):
    # rng=0.0: la tirada aleatoria siempre pasa, así el test solo mide las reglas
    return ProactiveGate(ProactiveSettings(**kw), rng=lambda: 0.0)


def _budget(monkeypatch, share="0.2"):
    for k, v in {"AI_DAILY_TOKENS_PER_SERVER": "1000", "AI_DAILY_TOKENS_PER_USER": "500",
                 "AI_REPLIES_PER_CHANNEL_PER_MINUTE": "0", "AI_UNLIMITED_SERVERS": "",
                 "PROACTIVE_BUDGET_SHARE": share}.items():
        monkeypatch.setenv(k, v)
    return AiBudget()


# -- 1. personas, no mensajes ---------------------------------------------------
def test_one_author_never_triggers_even_with_30_meaningful_messages():
    gate, state = _gate(), new_channel_state()
    now = 1_000.0
    results = [gate.observe(state, 5, 42, TALK, now=now + i * 10) for i in range(30)]
    assert not any(ok for ok, _ in results)
    # cada persona aporta como máximo la mitad del umbral
    assert gate.effective_count(state) == MIN_MESSAGES_BETWEEN_REPLIES // 2


def test_two_authors_can_trigger():
    gate, state = _gate(), new_channel_state()
    now = 1_000.0
    oks = [gate.observe(state, 5, 1 + i % 2, TALK, now=now + i * 10)[0] for i in range(MIN_MESSAGES_BETWEEN_REPLIES)]
    assert oks[-1] is True


def test_second_author_must_be_recent():
    gate, state = _gate(active_window_sec=600), new_channel_state()
    for i in range(3):
        gate.observe(state, 5, 2, TALK, now=100.0 + i)  # la otra persona habló hace mucho
    now = 2_000.0
    results = [gate.observe(state, 5, 1, TALK, now=now + i) for i in range(10)]
    assert not any(ok for ok, _ in results)
    assert "few_authors" in [reason for _, reason in results]


def test_new_channel_does_not_inherit_global_last_reply_time():
    from handlers.dalet_nlpchat import DaletNLPChat
    cog = DaletNLPChat(MagicMock())
    cog.last_reply_time = time.time()  # habló hace un segundo en OTRO canal
    assert cog._proactive_state(777)["last_reply_time"] == 0.0


# -- 3. topes por hora (ventana móvil) -------------------------------------------
def test_hourly_line_cap_and_rolling_window():
    gate = _gate(max_messages_per_hour=6)
    state = new_channel_state()
    t0 = 10_000.0
    for i in range(6):
        gate.record_outcome(state, 5, spoke=True, reacted=False, now=t0 + i * 60)
    assert gate.lines_capped(5, now=t0 + 400)
    # la séptima evaluación se corta por el tope aunque todo lo demás se cumpla
    state["last_reply_time"] = 0.0
    for i in range(MIN_MESSAGES_BETWEEN_REPLIES):
        ok, reason = gate.observe(state, 5, 1 + i % 2, TALK, now=t0 + 400 + i)
    assert (ok, reason) == (False, "cap")
    # cuando la más vieja sale de la ventana de 60 minutos, vuelve a poder hablar
    assert not gate.lines_capped(5, now=t0 + 3600)
    assert gate.last_hour(5, now=t0 + 3600)["spoke"] == 5
    # el tope es por canal
    assert not gate.lines_capped(6, now=t0 + 400)


def test_hourly_reaction_cap():
    gate = _gate(max_reactions_per_hour=12)
    state = new_channel_state()
    for i in range(12):
        gate.record_outcome(state, 5, spoke=False, reacted=True, now=100.0 + i)
    assert gate.reactions_capped(5, now=200.0)
    assert not gate.lines_capped(5, now=200.0)
    assert not gate.reactions_capped(5, now=100.0 + 3600)


# -- 2. presupuesto propio, cobrado al servidor ----------------------------------
def test_proactive_share_exhausted_blocks_proactive_but_not_mentions(monkeypatch):
    b = _budget(monkeypatch)
    pro = AiScope(server_id=1, channel_id=9, proactive=True)
    assert b.proactive_limit(1) == 200
    b.record(150, pro)
    assert b.check(pro) is None
    b.record(60, pro)
    assert b.check(pro) == "proactive"
    # una mención en el mismo servidor sigue funcionando
    assert b.check(AiScope(server_id=1, user_id=10, channel_id=9)) is None
    assert b.proactive_status(1)["remaining"] == 0


def test_proactive_tokens_are_not_charged_to_the_user(monkeypatch):
    b = _budget(monkeypatch)

    async def turn():
        set_ai_scope(1, 10, 9)          # on_message fija primero al autor...
        set_proactive_scope(1, 9)       # ...y el turno proactivo lo sustituye
        b.record(300)
        return get_ai_scope()

    scope = asyncio.run(turn())
    assert scope.user_id is None and scope.proactive
    assert b.user_tokens == {}
    assert b.server_tokens[1] == 300 and b.proactive_tokens[1] == 300
    pending = {(k, i): t for _, k, i, t, _ in b.drain_pending()}
    assert pending == {("server", 1): 300, ("proactive", 1): 300}


def test_proactive_usage_survives_restart(monkeypatch):
    b = _budget(monkeypatch)
    b.load(b.day, [("server", 1, 500, 5), ("proactive", 1, 200, 4)])
    assert b.check(AiScope(server_id=1, proactive=True)) == "proactive"
    assert b.check(AiScope(server_id=1, user_id=3)) is None


def test_zero_share_means_no_own_cap(monkeypatch):
    b = _budget(monkeypatch, share="0")
    b.record(900, AiScope(server_id=1, proactive=True))
    assert b.check(AiScope(server_id=1, proactive=True)) is None


# -- 4. pre-filtro barato --------------------------------------------------------
def test_prefilter_prompt_and_parse():
    prompt = build_prefilter_prompt([("ana", "hola <@123> " + "x" * 500), ("leo", "ok")], "Dalet")
    assert "@user" in prompt and "<@123>" not in prompt
    assert "Answer Y or N" in prompt
    assert len(prompt) < 900
    assert parse_prefilter("Y") and parse_prefilter(" y.") and parse_prefilter("Yes")
    assert not parse_prefilter("N") and not parse_prefilter("") and not parse_prefilter(None)


def _proactive_cog(monkeypatch, judge):
    from handlers.dalet_nlpchat import DaletNLPChat
    from services import ai_budget as mod
    monkeypatch.setattr(mod, "ai_budget", _budget(monkeypatch))
    bot = MagicMock()
    bot.user.id = 999
    bot.nlp_service.judge_short = judge
    cog = DaletNLPChat(bot)
    cog.proactive_gate = _gate()
    cog._should_respond = lambda *a, **k: True
    cog.generate_response = AsyncMock()
    msg = MagicMock()
    msg.guild.id = 1
    msg.channel.id = 9
    msg.author.id = 10
    msg.author.display_name = "ana"
    msg.content = TALK
    return cog, msg


@pytest.mark.parametrize("answer,called", [("N", False), ("Y", True), (RuntimeError("boom"), False), (None, False)])
def test_prefilter_gates_the_main_call(monkeypatch, answer, called):
    seen = {}

    async def judge(prompt, max_tokens=3, timeout=3.0):
        seen["scope"] = get_ai_scope()
        if isinstance(answer, Exception):
            raise answer
        return answer

    cog, msg = _proactive_cog(monkeypatch, judge)
    asyncio.run(cog._maybe_proactive(msg, "Dalet"))
    assert cog.generate_response.await_count == (1 if called else 0)
    # el pre-filtro también se cobra al servidor, no a la persona
    assert seen["scope"].user_id is None and seen["scope"].proactive
    stats = cog.proactive_gate.stats()
    assert stats["prefilter_yes"] == (1 if called else 0)
    assert stats["prefilter_no"] == (0 if called else 1)


def test_budget_exhausted_skips_before_prefilter(monkeypatch):
    judge = AsyncMock(return_value="Y")
    cog, msg = _proactive_cog(monkeypatch, judge)
    from services import ai_budget as mod
    mod.ai_budget.record(500, AiScope(server_id=1, proactive=True))
    asyncio.run(cog._maybe_proactive(msg, "Dalet"))
    judge.assert_not_called()
    cog.generate_response.assert_not_called()
    assert cog.proactive_gate.stats()["skipped"]["budget"] == 1


# -- 5. comandos de administración ----------------------------------------------
def test_debug_and_list_require_admin():
    import discord
    from discord.ext import commands

    async def load():
        bot = commands.Bot(command_prefix="d.", intents=discord.Intents.default())
        bot.user_repo = MagicMock()
        await bot.load_extension("handlers.dalet_geminicommand")
        return bot

    bot = asyncio.run(load())
    for name in ("proactive debug", "proactive list"):
        cmd = bot.get_command(name)
        assert cmd is not None
        names = [getattr(c, "__qualname__", str(c)) for c in cmd.checks]
        assert any("has_permissions" in n for n in names), f"{name} debe exigir admin"


def test_debug_never_echoes_exception_text():
    from handlers.dalet_geminicommand import AIConfigCommands
    bot = MagicMock()
    bot.get_cog.side_effect = RuntimeError("secret-token-123")
    cog = AIConfigCommands(bot)
    ctx = MagicMock()
    ctx.send = AsyncMock()
    asyncio.run(AIConfigCommands.proactive_debug.callback(cog, ctx))
    sent = ctx.send.await_args.args[0]
    assert "secret-token-123" not in sent


# -- 6. observabilidad -----------------------------------------------------------
def test_outcome_logs_one_info_line(caplog):
    import logging
    gate, state = _gate(), new_channel_state()
    with caplog.at_level(logging.INFO, logger="dalet.services.proactive"):
        gate.record_outcome(state, 5, spoke=False, reacted=False, now=100.0)
        gate.record_skip(state, 5, "prefilter_N", now=101.0)
        gate.record_outcome(state, 5, spoke=True, reacted=False, now=200.0)
    lines = [r.getMessage() for r in caplog.records]
    assert lines == ["[PROACTIVE] pass channel=5", "[PROACTIVE] skip reason=prefilter_N channel=5",
                     "[PROACTIVE] spoke channel=5"]
    s = gate.stats()
    assert (s["passed"], s["prefilter_no"], s["spoke"]) == (1, 1, 1)


def test_dashboard_exposes_proactive_block():
    from services.dashboard_service import DashboardService
    stats = DashboardService.get_proactive_stats()
    assert stats is not None
    for key in ("evaluated", "prefilter_yes", "prefilter_no", "spoke", "reacted", "passed", "skipped", "tokens"):
        assert key in stats
    assert stats["limits"]["max_messages_per_channel_hour"] >= 0
