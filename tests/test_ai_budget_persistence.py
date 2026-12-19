"""Spec-017: el presupuesto de IA sobrevive reinicios (AiUsageDaily)."""

import asyncio
import sqlite3

from handlers.dalet_ai_budget_sync import AiBudgetSync
from services import ai_budget_store as store_mod
from services.ai_budget import AiBudget, AiScope


class _FakeDB:
    def __init__(self):
        self.conn = sqlite3.connect(":memory:")
        self.fail = False

    async def execute(self, query, *args):
        if self.fail:
            return None
        cur = self.conn.execute(query, args)
        self.conn.commit()
        return cur

    async def fetch_all(self, query, *args):
        return self.conn.execute(query, args).fetchall()


def _store(db, available=lambda: True):
    s = store_mod.AiBudgetStore(is_available=available)
    s.execute, s.fetch_all = db.execute, db.fetch_all
    return s


def _budget(monkeypatch):
    monkeypatch.setenv("AI_DAILY_TOKENS_PER_USER", "1000")
    monkeypatch.setenv("AI_DAILY_TOKENS_PER_SERVER", "5000")
    return AiBudget()


def run(coro):
    return asyncio.run(coro)


def test_usage_survives_restart(monkeypatch):
    db = _FakeDB()
    b1 = _budget(monkeypatch)
    b1.record(600, AiScope(server_id=1, user_id=10))
    b1.record(500, AiScope(server_id=1, user_id=10))
    store = _store(db)
    assert run(store.flush(b1)) == 2  # una fila de servidor + una de usuario
    b1.record(100, AiScope(server_id=1, user_id=10))
    assert run(store.flush(b1)) == 2  # el UPSERT suma, no pisa

    b2 = _budget(monkeypatch)  # "reinicio"
    assert run(store.load_today(b2))
    assert b2.user_tokens[10] == 1200 and b2.user_requests[10] == 3
    assert b2.server_tokens[1] == 1200
    assert b2.check(AiScope(server_id=2, user_id=10)) == "user"


def test_failed_flush_keeps_pending(monkeypatch):
    db = _FakeDB()
    b = _budget(monkeypatch)
    store = _store(db)
    assert run(store.ensure_schema())
    b.record(300, AiScope(server_id=1, user_id=10))
    db.fail = True
    assert run(store.flush(b)) == 0
    db.fail = False
    assert run(store.flush(b)) == 2
    rows = db.conn.execute("SELECT Kind, Tokens FROM AiUsageDaily ORDER BY Kind").fetchall()
    assert rows == [("server", 300), ("user", 300)]


def test_db_down_keeps_pending(monkeypatch):
    db = _FakeDB()
    b = _budget(monkeypatch)
    b.record(50, AiScope(server_id=1, user_id=10))
    assert run(_store(db, available=lambda: False).flush(b)) == 0
    assert len(b.drain_pending()) == 2


def test_sync_loads_before_first_flush(monkeypatch):
    """Si se guardara antes de cargar, lo recién guardado se sumaría dos veces al cargar."""
    db = _FakeDB()
    b = _budget(monkeypatch)
    monkeypatch.setattr("handlers.dalet_ai_budget_sync.ai_budget", b)
    store = _store(db)
    run(store.ensure_schema())
    db.conn.execute("INSERT INTO AiUsageDaily VALUES (?, 'user', 10, 400, 2)", (b.day,))
    b.record(100, AiScope(server_id=1, user_id=10))  # uso antes de cargar
    cog = AiBudgetSync(bot=None, store=store)
    run(cog.sync_once())
    assert b.user_tokens[10] == 500
    run(cog.sync_once())
    assert b.user_tokens[10] == 500
    assert db.conn.execute("SELECT Tokens FROM AiUsageDaily WHERE Kind='user'").fetchone()[0] == 500


def test_top_users(monkeypatch):
    b = _budget(monkeypatch)
    b.record(10, AiScope(user_id=1))
    b.record(30, AiScope(user_id=2))
    top = b.top_users(5)
    assert [r["user_id"] for r in top] == ["2", "1"]
    assert top[0]["requests"] == 1 and top[0]["limit"] == 1000
