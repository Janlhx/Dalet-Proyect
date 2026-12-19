"""Spec-017: presupuesto de IA por servidor/usuario y límite por canal."""

import asyncio

from services.ai_budget import AiBudget, AiScope, get_ai_scope, set_ai_scope


def _budget(monkeypatch, **env):
    defaults = {
        "AI_DAILY_TOKENS_PER_SERVER": "1000",
        "AI_DAILY_TOKENS_PER_USER": "500",
        "AI_REPLIES_PER_CHANNEL_PER_MINUTE": "2",
        "AI_UNLIMITED_SERVERS": "",
    }
    defaults.update(env)
    for k, v in defaults.items():
        monkeypatch.setenv(k, v)
    return AiBudget()


def test_server_limit(monkeypatch):
    b = _budget(monkeypatch)
    s = AiScope(server_id=1, user_id=10)
    assert b.check(s) is None
    b.record(400, AiScope(server_id=1, user_id=11))
    b.record(400, AiScope(server_id=1, user_id=12))
    assert b.check(s) is None
    b.record(300, AiScope(server_id=1, user_id=13))
    assert b.check(s) == "server"
    assert b.check(AiScope(server_id=2, user_id=10)) is None


def test_user_limit(monkeypatch):
    b = _budget(monkeypatch)
    b.record(600, AiScope(server_id=1, user_id=10))
    assert b.check(AiScope(server_id=1, user_id=10)) == "user"
    assert b.check(AiScope(server_id=1, user_id=11)) is None
    # el límite de usuario es global: cuenta lo gastado en todos los servidores
    assert b.check(AiScope(server_id=2, user_id=10)) == "user"


def test_default_limits_fit_real_usage(monkeypatch):
    for k in ("AI_DAILY_TOKENS_PER_SERVER", "AI_DAILY_TOKENS_PER_USER"):
        monkeypatch.delenv(k, raising=False)
    b = AiBudget()
    # ~6k tokens por respuesta: un usuario debe poder tener una conversación larga (>= 40 respuestas)
    assert b.user_limit >= 40 * 6000
    assert b.server_limit >= 5 * b.user_limit


def test_channel_rate(monkeypatch):
    b = _budget(monkeypatch)
    s = AiScope(server_id=1, user_id=10, channel_id=99)
    assert b.check(s, count_channel_reply=True, now=0) is None
    assert b.check(s, count_channel_reply=True, now=1) is None
    assert b.check(s, count_channel_reply=True, now=2) == "channel"
    assert b.check(s, count_channel_reply=True, now=62) is None


def test_unlimited_server(monkeypatch):
    b = _budget(monkeypatch, AI_UNLIMITED_SERVERS="1, 5")
    b.record(10_000, AiScope(server_id=1, user_id=10))
    assert b.check(AiScope(server_id=1, user_id=10)) is None


def test_day_rollover(monkeypatch):
    b = _budget(monkeypatch)
    b.record(5000, AiScope(server_id=1))
    b._day = "2000-01-01"
    assert b.check(AiScope(server_id=1)) is None
    assert b.server_tokens == {}


def test_scope_propagates_to_tasks():
    async def run():
        set_ai_scope(1, 2, 3)
        return await asyncio.create_task(_read())

    async def _read():
        return get_ai_scope()

    inner = asyncio.run(run())
    assert inner == AiScope(1, 2, 3)


def test_generate_reply_short_circuits_when_over_budget(monkeypatch):
    from services import ai_budget as mod
    from services.nlp_service import NLPService

    b = _budget(monkeypatch)
    b.record(5000, AiScope(server_id=7, user_id=8))
    monkeypatch.setattr(mod, "ai_budget", b)

    svc = NLPService.__new__(NLPService)  # sin inicializar proveedores: no debe llegar a usarlos

    async def run(**kw):
        set_ai_scope(7, 8, 9)
        return await svc.generate_reply("hola", "", "user", **kw)

    assert asyncio.run(run(language="es")) == mod.over_budget_message("es")
    assert asyncio.run(run(is_proactive=True, channel_id=9)) is None
