"""Spec-018: deduplicación y filtrado de alertas."""

import logging
from unittest.mock import patch

from services.alerts import DiscordWebhookAlertHandler


def _handler():
    with patch("services.alerts.threading.Thread"):
        return DiscordWebhookAlertHandler("https://discord.com/api/webhooks/x/y", dedup_seconds=600, max_per_hour=3)


def _rec(level, msg, name="dalet.test"):
    return logging.LogRecord(name, level, __file__, 1, msg, None, None)


def test_dedup_within_window_and_counts_repeats():
    h = _handler()
    assert h.admit("k", now=0) == (True, 0)
    assert h.admit("k", now=10) == (False, 0)
    assert h.admit("k", now=20) == (False, 0)
    assert h.admit("k", now=700) == (True, 2)


def test_hourly_cap():
    h = _handler()
    assert h.admit("a", now=0)[0]
    assert h.admit("b", now=1)[0]
    assert h.admit("c", now=2)[0]
    assert not h.admit("d", now=3)[0]
    assert h.admit("d", now=3700)[0]


def test_filters():
    h = _handler()
    assert h._should_consider(_rec(logging.ERROR, "boom"))
    assert not h._should_consider(_rec(logging.WARNING, "algo normal"))
    # El cambio de proveedor por 429 es automático: va al resumen diario, no a una alerta
    assert not h._should_consider(_rec(logging.WARNING, "Groq 429 Rate Limit en x. Circuit Breaker abierto por 60s."))
    assert h._should_consider(_rec(logging.ERROR, "osu! API 429 persistente en 'x' tras 3 reintentos."))
    # Un usuario de osu! que no existe es culpa de quien escribe el comando
    assert not h._should_consider(_rec(logging.ERROR, "Error en op para abc (bancho): Bancho user 'abc' not found"))
    assert not h._should_consider(_rec(logging.ERROR, "x", name="urllib3.connectionpool"))
    assert not h._should_consider(_rec(logging.ERROR, "x", name="dalet.alerts"))


def test_emit_enqueues_once_for_duplicates():
    h = _handler()
    for _ in range(5):
        h.emit(_rec(logging.ERROR, "same error"))
    assert h._queue.qsize() == 1
    payload = h._queue.get_nowait()
    assert payload["allowed_mentions"] == {"parse": []}
    assert "same error" in payload["embeds"][0]["description"]


def test_install_requires_discord_webhook(monkeypatch):
    import services.alerts as mod

    monkeypatch.setattr(mod, "_handler", None)
    monkeypatch.setenv("ALERT_WEBHOOK_URL", "https://evil.example.com/hook")
    assert mod.install_alerts() is None
    monkeypatch.delenv("ALERT_WEBHOOK_URL")
    assert mod.install_alerts() is None


def test_key_ignores_numbers_and_quoted_names():
    h = _handler()
    a = h._key(_rec(logging.ERROR, "Error en /op para 'alice' guild=123"))
    b = h._key(_rec(logging.ERROR, "Error en /op para 'bob' guild=456"))
    assert a == b


def test_counts_for_daily_summary_and_reset():
    h = _handler()
    h.emit(_rec(logging.ERROR, "boom 1"))
    h.emit(_rec(logging.ERROR, "boom 2"))
    h.emit(_rec(logging.WARNING, "Gemini 429 detectado. Circuit Breaker abierto por 60s."))
    h.emit(_rec(logging.INFO, "info no cuenta"))
    counts, _ = h.take_counts()
    assert sum(counts.values()) == 3
    assert max(counts.values()) == 2
    assert h.take_counts()[0] == {}


def test_daily_summary_text():
    from handlers.dalet_health_watch import build_daily_summary

    counts = {
        "dalet.x|ERROR|Error en /op: boom": 4,
        "dalet.nlp|WARNING|Gemini N detectado. Circuit Breaker abierto por Ns.": 3,
    }
    text, needs_look = build_daily_summary(
        counts,
        since=0,
        started_at=0,
        budget_blocks={"user": 2},
        restarted={},
        guilds=5,
        now=2 * 86400,
    )
    assert needs_look
    assert "Errores: **4**" in text and "Gemini 3" in text and "user 2" in text
    assert "reinicio" not in text
    text, needs_look = build_daily_summary({}, 0, 0, {}, {}, guilds=5, now=3600)
    assert not needs_look and "reinicio" in text and "Todo en orden" in text


def test_budget_counts_blocks():
    from services.ai_budget import AiBudget, AiScope

    b = AiBudget()
    b.user_limit = 10
    b.user_tokens[7] = 50
    assert b.check(AiScope(server_id=None, user_id=7, channel_id=None)) == "user"
    assert b.take_blocks() == {"user": 1}
    assert b.take_blocks() == {}


def test_watchdog_restarts_stopped_loop():
    from types import SimpleNamespace

    from discord.ext import commands, tasks

    from handlers.dalet_health_watch import HealthWatch

    class Dummy(commands.Cog):
        @tasks.loop(minutes=1)
        async def job(self):
            pass

    dummy = Dummy()
    bot = SimpleNamespace(cogs={"Dummy": dummy}, user_repo=None)
    with patch.object(tasks.Loop, "start"):
        watch = HealthWatch(bot)
    bot.cogs["HealthWatch"] = watch
    with patch.object(tasks.Loop, "start") as start:
        watch._check_loops()
    assert start.call_count == 1
    assert watch._restarted == {"Dummy.job": 1}
