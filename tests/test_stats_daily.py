"""Spec-034 fase 3: los registros locales también suman un resumen diario en Turso."""

import asyncio
from unittest.mock import AsyncMock, patch

from database.repositories.analytics_repository import AnalyticsRepository


def _repo():
    repo = AnalyticsRepository()
    repo.execute = AsyncMock()
    AnalyticsRepository._stats_schema_ensured = True
    return repo


def _upserts(repo, table):
    return [c for c in repo.execute.await_args_list if f"INSERT INTO {table}" in c.args[0]]


@patch("database.repositories.analytics_repository.SQLiteManager.execute", new_callable=AsyncMock)
def test_command_is_counted_per_day_without_user_data(_sqlite):
    repo = _repo()
    asyncio.run(repo.log_command("rs", 42, "kuro", 7, 9, success=False))
    (call,) = _upserts(repo, "CommandStatsDaily")
    assert "ON CONFLICT" in call.args[0]
    day, name, server, failures = call.args[1:]
    assert (name, server, failures) == ("rs", 7, 1)
    assert 42 not in call.args and "kuro" not in call.args  # sin ID ni nombre de usuario


@patch("database.repositories.analytics_repository.SQLiteManager.execute", new_callable=AsyncMock)
def test_turso_failure_never_breaks_local_logging(sqlite):
    repo = _repo()
    repo.execute.side_effect = RuntimeError("turso caído")
    asyncio.run(repo.log_error("Timeout", "boom", "/recent"))
    asyncio.run(repo.log_ai_interaction(1, 2, "mention", "gemini", 800, success=True))
    assert sqlite.await_count == 2


@patch("database.repositories.analytics_repository.SQLiteManager.execute", new_callable=AsyncMock)
def test_ai_stats_accumulate_latency(_sqlite):
    repo = _repo()
    asyncio.run(repo.log_ai_interaction(1, 2, "mention", "gemini", 800, success=True))
    (call,) = _upserts(repo, "AIStatsDaily")
    assert call.args[2:] == ("gemini", "mention", 0, 800)
