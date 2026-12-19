"""Contador de peticiones HTTP a Discord (por ruta y resultado) y 429 reintentados en silencio."""

import asyncio
import logging
from types import SimpleNamespace
from unittest.mock import MagicMock

import discord
import pytest

from services import discord_http_stats as dhs


def _http_error(status, code=0):
    resp = MagicMock(status=status, reason="x", headers={})
    cls = {403: discord.Forbidden, 404: discord.NotFound}.get(status, discord.HTTPException)
    return cls(resp, {"code": code, "message": "nope"})


class FakeHTTP:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)

    async def request(self, route, *args, **kwargs):
        out = self.outcomes.pop(0)
        if isinstance(out, BaseException):
            raise out
        return out


def _route(method, path):
    return SimpleNamespace(method=method, path=path)


def test_wrapper_counts_success_and_errors_per_route_and_reraises():
    stats = dhs.DiscordHttpStats(clock=lambda: 120.0)
    forbidden = _http_error(403, code=50013)
    blocked = _http_error(429)
    http = FakeHTTP([{"id": 1}, forbidden, blocked])
    dhs.wrap_http_client(http, target=stats)

    send = _route("POST", "/channels/{channel_id}/messages")
    react = _route("PUT", "/channels/{channel_id}/messages/{message_id}/reactions/{emoji}/@me")

    assert asyncio.run(http.request(send)) == {"id": 1}
    with pytest.raises(discord.Forbidden) as exc:
        asyncio.run(http.request(react))
    assert exc.value is forbidden
    with pytest.raises(discord.HTTPException) as exc:
        asyncio.run(http.request(send))
    assert exc.value is blocked

    bucket = stats._buckets[-1]
    assert bucket["requests"] == 3
    assert bucket["status"] == {"2xx": 1, "403": 1, "429": 1}
    assert bucket["routes"]["POST /channels/{channel_id}/messages"] == 2
    assert stats.invalid_last(10, now=120.0) == 2


def test_wrapper_is_idempotent():
    http = FakeHTTP([1])
    dhs.wrap_http_client(http, target=dhs.DiscordHttpStats())
    first = http.request
    dhs.wrap_http_client(http, target=dhs.DiscordHttpStats())
    assert http.request is first


def test_normalize_url_removes_ids_tokens_and_emoji():
    assert (
        dhs.normalize_url("https://discord.com/api/v10/channels/123456789/messages/987/reactions/%E2%9C%85/@me")
        == "/channels/{id}/messages/{id}/reactions/{emoji}/@me"
    )
    assert (
        dhs.normalize_url("https://discord.com/api/v10/interactions/111/aW50ZXJhY3Rpb24/callback?with_response=true")
        == "/interactions/{id}/{token}/callback"
    )


def test_log_handler_counts_silently_retried_429_from_discord_record():
    stats = dhs.DiscordHttpStats(clock=lambda: 600.0)
    handler = dhs._RateLimitLogHandler(target=stats)
    # Exactamente como lo emite discord/http.py (2.x)
    record = logging.LogRecord(
        "discord.http",
        logging.WARNING,
        "http.py",
        1,
        "We are being rate limited. %s %s responded with 429. Retrying in %.2f seconds.",
        ("POST", "https://discord.com/api/v10/channels/42/messages", 1.25),
        None,
    )
    handler.emit(record)
    handler.emit(
        logging.LogRecord(
            "discord.http",
            logging.WARNING,
            "http.py",
            1,
            "Global rate limit has been hit. Retrying in %.2f seconds.",
            (2.0,),
            None,
        )
    )
    # Otro WARNING cualquiera no cuenta
    handler.emit(logging.LogRecord("discord.http", logging.WARNING, "http.py", 1, "otra cosa %s", ("x",), None))

    bucket = stats._buckets[-1]
    assert bucket["status"]["retried_429"] == 1
    assert bucket["retried_routes"]["POST /channels/{id}/messages"] == 1
    assert bucket["global"] == 1
    assert stats.invalid_last(10, now=600.0) == 1


def test_summary_line_and_warnings_use_last_full_minute():
    stats = dhs.DiscordHttpStats()
    for _ in range(5):
        stats.record("POST /channels/{channel_id}/messages", "2xx", now=60.0)
    stats.record("POST /channels/{channel_id}/typing", "2xx", now=61.0)
    assert stats.summary_line(now=60.0) is None  # el minuto aún no terminó
    line = stats.summary_line(now=125.0)
    assert line.startswith("Discord HTTP 1m: 6 req")
    assert "POST /channels/{channel_id}/messages 5" in line
    assert stats.warnings(now=125.0) == []

    for _ in range(301):
        stats.record("PUT /x", "403", now=130.0)
    assert any("inválidas" in w for w in stats.warnings(now=130.0))

    snap = stats.snapshot(now=130.0)
    assert snap["last_minute"]["requests"] == 6
    assert snap["invalid_last_10m"] == 301
    assert snap["last_hour"]["top_routes"][0] == ("PUT /x", 301)
