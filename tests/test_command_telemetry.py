"""
Spec-026: telemetría de comandos.

Cada comando completado (slash o prefijo) debe escribir exactamente una fila en la tabla
local CommandUsage, sin bloquear el comando, y sin identidad si el usuario hizo optout.
"""

import asyncio
import sqlite3
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

import database.repositories.analytics_repository as analytics_module
from database.repositories.analytics_repository import AnalyticsRepository
from handlers.dalet_events_handlers import EventsHandler
from services import command_telemetry
from services.privacy_service import privacy

COMMAND_USAGE_DDL = """
    CREATE TABLE CommandUsage (
        UsageID INTEGER PRIMARY KEY AUTOINCREMENT,
        CommandName TEXT NOT NULL,
        UserID INTEGER NOT NULL,
        UserName TEXT,
        ServerID INTEGER NOT NULL,
        ChannelID INTEGER NOT NULL,
        Success BOOLEAN DEFAULT 1,
        ExecutedAt DATETIME DEFAULT CURRENT_TIMESTAMP
    )
"""


@pytest.fixture
def local_db(monkeypatch):
    """SQLite en memoria en lugar del SQLiteManager real (mismo esquema de CommandUsage)."""
    conn = sqlite3.connect(":memory:")
    conn.execute(COMMAND_USAGE_DDL)

    async def _execute(query, *args):
        conn.execute(query, args)
        conn.commit()

    monkeypatch.setattr(analytics_module.SQLiteManager, "execute", _execute)
    monkeypatch.setattr(privacy, "can_store", AsyncMock(return_value=True))
    yield conn
    conn.close()


def _rows(conn):
    return conn.execute(
        "SELECT CommandName, UserID, UserName, ServerID, ChannelID, Success FROM CommandUsage"
    ).fetchall()


async def _drain():
    pending = list(command_telemetry._pending)
    if pending:
        await asyncio.gather(*pending)


def _fake_user(uid=42, name="litxe"):
    user = MagicMock()
    user.id = uid
    user.__str__.return_value = name
    return user


@pytest.mark.asyncio
async def test_slash_command_completion_writes_one_row(local_db):
    cog = SimpleNamespace(bot=SimpleNamespace(analytics_repo=AnalyticsRepository()))
    interaction = SimpleNamespace(user=_fake_user(), guild_id=111, channel_id=222)
    command = SimpleNamespace(qualified_name="recent")

    await EventsHandler.on_app_command_completion(cog, interaction, command)
    await _drain()

    assert _rows(local_db) == [("/recent", 42, "litxe", 111, 222, 1)]


@pytest.mark.asyncio
async def test_prefix_command_completion_writes_one_row(local_db):
    cog = SimpleNamespace(bot=SimpleNamespace(analytics_repo=AnalyticsRepository()))
    ctx = SimpleNamespace(
        command=SimpleNamespace(qualified_name="top"),
        author=_fake_user(7, "player"),
        guild=SimpleNamespace(id=5),
        channel=SimpleNamespace(id=6),
    )

    await EventsHandler.on_command_completion(cog, ctx)
    await _drain()

    assert _rows(local_db) == [("d.top", 7, "player", 5, 6, 1)]


@pytest.mark.asyncio
async def test_opted_out_user_is_stored_without_identity(local_db, monkeypatch):
    monkeypatch.setattr(privacy, "can_store", AsyncMock(return_value=False))
    bot = SimpleNamespace(analytics_repo=AnalyticsRepository())

    command_telemetry.track_command(bot, "/skills", _fake_user(99, "secret"), 1, 2, success=False)
    await _drain()

    assert _rows(local_db) == [("/skills", 0, None, 1, 2, 0)]


@pytest.mark.asyncio
async def test_telemetry_errors_never_reach_the_command():
    repo = MagicMock()
    repo.log_command = AsyncMock(side_effect=RuntimeError("disk full"))
    bot = SimpleNamespace(analytics_repo=repo)

    # No debe lanzar, ni al agendar ni al terminar la tarea
    command_telemetry.track_command(bot, "/op", _fake_user(), 1, 2)
    await _drain()
    # Sin repositorio o sin nombre: no hace nada
    command_telemetry.track_command(SimpleNamespace(), "/op", _fake_user(), 1, 2)
    command_telemetry.track_command(bot, None, _fake_user(), 1, 2)


def test_dashboard_top_commands_last_7_days(tmp_path, monkeypatch):
    import database.sqlite_manager as sqlite_manager
    from services.dashboard_service import DashboardService

    db_file = tmp_path / "usage.db"
    conn = sqlite3.connect(db_file)
    conn.execute(COMMAND_USAGE_DDL)
    rows = [("/recent", 1, 1)] * 3 + [("d.top", 2, 1), ("d.top", 0, 0), ("/old", 1, 1)]
    for name, uid, ok in rows:
        conn.execute(
            "INSERT INTO CommandUsage (CommandName, UserID, ServerID, ChannelID, Success) VALUES (?, ?, 1, 1, ?)",
            (name, uid, ok),
        )
    conn.execute("UPDATE CommandUsage SET ExecutedAt = datetime('now', '-30 days') WHERE CommandName = '/old'")
    conn.commit()
    conn.close()

    monkeypatch.setattr(sqlite_manager, "DB_PATH", str(db_file))
    usage = DashboardService.get_command_usage(days=7, limit=10)

    assert usage["total"] == 5
    assert usage["failed"] == 1
    assert [r["name"] for r in usage["top"]] == ["/recent", "d.top"]
    top = {r["name"]: r for r in usage["top"]}
    assert top["/recent"]["uses"] == 3 and top["/recent"]["users"] == 1
    # Las filas anónimas (UserID = 0) cuentan como uso pero no como persona
    assert top["d.top"]["uses"] == 2 and top["d.top"]["users"] == 1 and top["d.top"]["failed"] == 1
