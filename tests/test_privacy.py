"""Spec-019: opt-out, interruptor por servidor, resumen y borrado de datos."""

import asyncio
import sqlite3

import pytest

from services import privacy_service as mod


class _FakeDB:
    """Sustituye a Turso (remoto) o a SQLiteManager (local) con un sqlite3 en memoria."""

    def __init__(self, schema: list[str]):
        self.conn = sqlite3.connect(":memory:")
        for q in schema:
            self.conn.execute(q)

    async def execute(self, query, *args):
        cur = self.conn.execute(query, args)
        self.conn.commit()
        return cur

    async def fetch_one(self, query, *args):
        return self.conn.execute(query, args).fetchone()


REMOTE_SCHEMA = [
    "CREATE TABLE UserMemories (MemoryID INTEGER PRIMARY KEY, UserID INTEGER, Content TEXT)",
    "CREATE TABLE UserPersonas (UserID INTEGER PRIMARY KEY, PersonaL3 TEXT)",
    "CREATE TABLE PersonaInsights (InsightID INTEGER PRIMARY KEY, UserID INTEGER, StyleRule TEXT)",
    "CREATE TABLE OsuServerLinks (UserID INTEGER, OsuServer TEXT)",
    "CREATE TABLE OsuAccounts (UserID INTEGER PRIMARY KEY)",
    "CREATE TABLE Reminders (ReminderID INTEGER PRIMARY KEY, CreatedBy INTEGER)",
]
LOCAL_SCHEMA = [
    "CREATE TABLE Messages (MessageID INTEGER PRIMARY KEY, UserID INTEGER, Content TEXT, Timestamp DATETIME DEFAULT CURRENT_TIMESTAMP)",
    "CREATE TABLE CommandUsage (UsageID INTEGER PRIMARY KEY, UserID INTEGER)",
    "CREATE TABLE UserMemories (MemoryID INTEGER PRIMARY KEY, UserID INTEGER, Content TEXT)",
    "CREATE TABLE UserPersonas (UserID INTEGER PRIMARY KEY, PersonaL3 TEXT)",
]


@pytest.fixture
def svc(monkeypatch):
    remote, local = _FakeDB(REMOTE_SCHEMA), _FakeDB(LOCAL_SCHEMA)
    s = mod.PrivacyService()
    monkeypatch.setattr(s, "execute", remote.execute)
    monkeypatch.setattr(s, "fetch_one", remote.fetch_one)
    monkeypatch.setattr(mod.SQLiteManager, "execute", local.execute)
    monkeypatch.setattr(mod.SQLiteManager, "fetch_one", local.fetch_one)
    monkeypatch.setattr("database.turso_client.TursoClient.is_available", classmethod(lambda cls: True))
    s._remote, s._local = remote, local
    return s


def run(coro):
    return asyncio.run(coro)


def test_opt_out_roundtrip(svc):
    run(svc.ensure_schema())
    assert run(svc.can_store(1, 10))
    run(svc.set_opt_out(1, True))
    assert not run(svc.can_store(1, 10))
    svc._opt_cache_until.clear()  # forzar lectura de la BD
    assert run(svc.is_opted_out(1))
    run(svc.set_opt_out(1, False))
    svc._opt_cache_until.clear()
    assert not run(svc.is_opted_out(1))


def test_server_toggle(svc):
    run(svc.ensure_schema())
    assert run(svc.can_store(1, 10))
    run(svc.set_server_memory(10, False))
    assert not run(svc.can_store(1, 10))
    assert run(svc.can_store(1, 11))
    svc._server_memory.clear()
    assert not run(svc.is_server_memory_enabled(10))
    run(svc.set_server_memory(10, True))
    assert run(svc.can_store(1, 10))


def test_forget_user_deletes_only_that_user(svc):
    run(svc.ensure_schema())
    r, l = svc._remote.conn, svc._local.conn
    for uid in (1, 2):
        r.execute("INSERT INTO UserMemories (UserID, Content) VALUES (?, 'x')", (uid,))
        r.execute("INSERT INTO UserPersonas (UserID, PersonaL3) VALUES (?, 'p')", (uid,))
        r.execute("INSERT INTO PersonaInsights (UserID, StyleRule) VALUES (?, 'r')", (uid,))
        r.execute("INSERT INTO OsuAccounts (UserID) VALUES (?)", (uid,))
        l.execute("INSERT INTO Messages (UserID, Content) VALUES (?, 'hola')", (uid,))
    summary = run(svc.summarize_user(1))
    assert summary["messages"] == 1 and summary["memories"] == 1 and summary["has_persona"] and summary["osu_linked"]

    class Repo:
        _log_buffer = [(1, "a", 10, "s", 5, "c", "buffered"), (2, "b", 10, "s", 5, "c", "keep")]
        _cache = {}

    repo = Repo()
    run(svc.forget_user(1, user_repo=repo))
    after = run(svc.summarize_user(1))
    assert after["messages"] == 0 and after["memories"] == 0 and not after["has_persona"] and after["insights"] == 0
    assert after["osu_linked"]  # sin unlink se conserva el vínculo de osu!
    assert [x[0] for x in repo._log_buffer] == [2]
    other = run(svc.summarize_user(2))
    assert other["messages"] == 1 and other["memories"] == 1

    run(svc.forget_user(1, unlink_osu=True))
    assert not run(svc.summarize_user(1))["osu_linked"]


def test_retention_purge(svc):
    l = svc._local.conn
    l.execute("INSERT INTO Messages (UserID, Content, Timestamp) VALUES (1, 'old', datetime('now', '-40 days'))")
    l.execute("INSERT INTO Messages (UserID, Content) VALUES (1, 'new')")
    svc.retention_hours = 720
    run(svc.purge_expired_messages())
    rows = [r[0] for r in l.execute("SELECT Content FROM Messages").fetchall()]
    assert rows == ["new"]


def test_memory_service_respects_opt_out(monkeypatch, svc):
    from services.ai_budget import set_ai_scope
    from services.memory_service import MemoryService

    monkeypatch.setattr(mod, "privacy", svc)
    calls = []

    class Repo:
        async def add_user_memory(self, **kw):
            calls.append(kw)
            return True

    ms = MemoryService.__new__(MemoryService)
    ms.repo = Repo()

    async def go():
        set_ai_scope(10, 1, 5)
        await ms.add_memory(1, "a", "me gusta el osu")
        await svc.set_opt_out(1, True)
        await ms.add_memory(1, "a", "otra cosa")

    run(go())
    assert len(calls) == 1


def test_prefix_texts_use_current_prefix_and_optout_alias():
    """Los textos de ayuda usan el prefijo real (dd. en dev) y d.optout / d.optin existen como atajos."""
    from handlers.dalet_privacy import PrivacyCog
    from ui.locales import t

    for lang in ("en", "es"):
        for key in ("privacy.forget_prefix_prompt", "privacy.usage", "privacy.server_usage", "eggs.usage"):
            text = t(key, lang, p="dd.")
            assert "`dd." in text and "`d." not in text, (lang, key)
    aliases = PrivacyCog.prefix_privacy.aliases
    assert "optout" in aliases and "optin" in aliases
