"""Spec-025: datos reales del Dashboard (salud, historial, inyección de CSS/JS)."""

import unittest
from types import SimpleNamespace

from services.dashboard_service import DashboardService
from services.health_history import HealthHistory


def provider(healthy=True, cooldown=0, latency=900, requests=3, tokens=100):
    return {
        "model": "m",
        "healthy": healthy,
        "cooldown_remaining": cooldown,
        "requests": requests,
        "prompt_tokens": tokens,
        "completion_tokens": 0,
        "total_tokens": tokens,
        "avg_latency_ms": latency,
        "errors": 0,
    }


class FakeNLP:
    def __init__(self, groq_cooldown=0):
        self.groq_cooldown = groq_cooldown

    def get_telemetry(self):
        return {
            "routing_mode": "auto",
            "deepseek": provider(),
            "groq": provider(healthy=self.groq_cooldown == 0, cooldown=self.groq_cooldown),
            "gemini": provider(),
            "openrouter": provider(healthy=False, cooldown=0),  # sin API key
            "recent_interactions": [
                {"provider": "DeepSeek", "user": "kuro", "server_id": "42", "trigger": "hola", "reply": "hey"}
            ],
        }


def fake_bot(nlp=None):
    return SimpleNamespace(
        latency=0.042,
        guilds=[SimpleNamespace(id=42, name="osu! Latam", member_count=10)],
        is_ready=lambda: True,
        nlp_service=nlp,
        user=None,
        shard_id=0,
    )


class TestHealthHistory(unittest.TestCase):
    def test_worst_state_wins_inside_a_bucket(self):
        h = HealthHistory(bucket_seconds=1800, keep_buckets=4)
        h.record("groq", "up", now=0)
        h.record("groq", "degraded", now=60)
        h.record("groq", "up", now=120)
        self.assertEqual(h.strip("groq", now=120), [None, None, None, "degraded"])

    def test_old_buckets_are_dropped(self):
        h = HealthHistory(bucket_seconds=10, keep_buckets=3)
        h.record("discord", "down", now=0)
        h.record("discord", "up", now=50)
        self.assertEqual(h.strip("discord", now=50), [None, None, "up"])

    def test_tokens_per_hour_uses_deltas(self):
        h = HealthHistory()
        h.record_tokens(1000, now=3600 * 10)
        h.record_tokens(1500, now=3600 * 11 + 5)
        h.record_tokens(1800, now=3600 * 11 + 900)
        series = h.tokens_per_hour(now=3600 * 11 + 900, hours=3)
        self.assertEqual(series, [None, None, 800])

    def test_unknown_state_rejected(self):
        with self.assertRaises(ValueError):
            HealthHistory().record("x", "great")


class TestDashboardTelemetry(unittest.TestCase):
    def tearDown(self):
        DashboardService._bot_ref = None

    def test_provider_state_mapping(self):
        self.assertEqual(DashboardService.provider_state({"healthy": True}), "up")
        self.assertEqual(DashboardService.provider_state({"healthy": False, "cooldown_remaining": 30}), "degraded")
        self.assertEqual(DashboardService.provider_state({"healthy": False, "cooldown_remaining": 0}), "off")
        self.assertIsNone(DashboardService.provider_state({"healthy": None}))

    def test_without_bot_health_is_unknown_not_healthy(self):
        DashboardService._bot_ref = None
        data = DashboardService.get_full_telemetry()
        self.assertFalse(data["ai"]["live"])
        for key in ("deepseek", "groq", "gemini", "openrouter"):
            self.assertIsNone(data["ai"][key]["healthy"])
        states = {row["key"]: row["state"] for row in data["status"]}
        self.assertTrue(all(s is None for s in states.values()))
        self.assertEqual(len(data["tokens_per_hour"]), 24)

    def test_cooldown_shows_as_degraded(self):
        DashboardService._bot_ref = fake_bot(FakeNLP(groq_cooldown=38))
        data = DashboardService.get_full_telemetry()
        rows = {row["key"]: row for row in data["status"]}
        self.assertEqual(rows["groq"]["state"], "degraded")
        self.assertIn("38s", rows["groq"]["detail"])
        self.assertEqual(rows["openrouter"]["state"], "off")
        self.assertEqual(rows["deepseek"]["state"], "up")
        self.assertEqual(len(rows["groq"]["history"]), 48)
        self.assertTrue(data["ai"]["live"])

    def test_feed_gets_server_names(self):
        DashboardService._bot_ref = fake_bot(FakeNLP())
        feed = DashboardService.get_full_telemetry()["ai"]["recent_interactions"]
        self.assertEqual(feed[0]["server"], "osu! Latam")
        self.assertNotIn("server_id", feed[0])

    def test_sample_health_records_history(self):
        DashboardService._bot_ref = fake_bot(FakeNLP(groq_cooldown=10))
        DashboardService.sample_health()
        strip = DashboardService.get_full_telemetry()["status"]
        groq = next(r for r in strip if r["key"] == "groq")
        self.assertEqual(groq["history"][-1], "degraded")

    def test_html_inlines_css_and_js(self):
        html = DashboardService.get_dashboard_html()
        self.assertIn("Dalet • System Telemetry", html)
        self.assertNotIn("/*__DASHBOARD_CSS__*/", html)
        self.assertNotIn("/*__DASHBOARD_JS__*/", html)
        self.assertIn("--accent", html)
        self.assertIn("function fetchTelemetry", html)
        self.assertNotIn("cdn.jsdelivr.net", html)


if __name__ == "__main__":
    unittest.main()
