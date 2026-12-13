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
    assert h._should_consider(_rec(logging.WARNING, "Groq 429 Rate Limit en x. Circuit Breaker abierto por 60s."))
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
