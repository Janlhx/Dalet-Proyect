import asyncio
import sqlite3

from services.changelog_service import ChangelogService
from services.user_activity_store import UserActivityStore


class SqliteStore(UserActivityStore):
    """UserActivityStore apuntando a un SQLite en memoria en vez de Turso."""

    def __init__(self):
        super().__init__(is_available=lambda: True)
        self.db = sqlite3.connect(":memory:")
        self.calls = 0
        self.fail = False

    async def execute(self, query, *args):
        if self.fail:
            return None
        self.calls += 1
        cur = self.db.execute(query, args)
        self.db.commit()
        return cur

    async def fetch_one(self, query, *args):
        return self.db.execute(query, args).fetchone()


def _log(user, server, text):
    return (user, "name", server, "srv", 1, "chan", text)


def test_counters_accumulate_in_one_upsert_per_flush():
    store = SqliteStore()

    async def run():
        await store.ensure_schema()
        before = store.calls
        store.record([_log(1, 10, "hola"), _log(1, 10, "que tal"), _log(2, 10, "x")], day="2026-12-14")
        assert await store.flush() == 2
        assert store.calls == before + 1  # una sola petición para todos
        store.record([_log(1, 10, "abc")], day="2026-12-14")
        await store.flush()
        store.record([_log(1, 10, "de")], day="2026-12-15")
        await store.flush()
        return store.db.execute(
            "SELECT Messages, Chars, DaysActive FROM UserActivity WHERE ServerID=10 AND UserID=1"
        ).fetchone()

    assert asyncio.run(run()) == (4, 4 + 7 + 3 + 2, 2)


def test_counters_are_per_server_and_keep_pending_on_failure():
    store = SqliteStore()

    async def run():
        await store.ensure_schema()
        store.fail = True
        store.record([_log(1, 10, "hola"), _log(1, 20, "otra")], day="2026-12-14")
        assert await store.flush() == 0
        assert store.pending_for(1, 10) == (1, 4)
        store.fail = False
        await store.flush()
        return await store.get_stats(1, 10), await store.get_stats(1, 20)

    a, b = asyncio.run(run())
    assert a["total_messages"] == 1 and b["total_messages"] == 1
    assert a["avg_len"] == 4.0


def test_forget_drops_pending_counters():
    store = SqliteStore()
    store.record([_log(1, 10, "hola"), _log(2, 10, "x")])
    store.forget(1)
    assert store.pending_for(1, 10) == (0, 0)
    assert store.pending_for(2, 10) == (1, 1)


def test_github_prs_become_grouped_entries(monkeypatch):
    payload = [
        {"number": 41, "title": "docs(readme): badge", "html_url": "u41", "merged_at": "2026-12-14T10:00:00Z"},
        {"number": 40, "title": "fix(chat): ip block", "html_url": "u40", "merged_at": "2026-12-14T09:00:00Z"},
        {"number": 39, "title": "feat(support): ko-fi", "html_url": "u39", "merged_at": "2026-12-14T08:00:00Z"},
        {"number": 30, "title": "closed without merge", "html_url": "u30", "merged_at": None},
    ]
    entries = ChangelogService._parse_github_prs(payload, limit=10)
    assert [e["hash"] for e in entries] == ["#41", "#40", "#39"]
    assert [e["category"] for e in entries] == ["docs", "fix", "feat"]

    monkeypatch.setattr(ChangelogService, "_github_entries", entries)
    embed = ChangelogService.build_embed(server_lang="es")
    names = [f.name for f in embed.fields]
    assert any("Lo nuevo" in n for n in names)
    assert any("Arreglos" in n for n in names)
    assert any("Mantenimiento" in n for n in names)
    assert "Ko-fi" in "\n".join(f.value for f in embed.fields)


def test_github_failure_falls_back_without_raising(monkeypatch):
    import httpx

    class Boom:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            raise httpx.ConnectError("sin red")

        async def __aexit__(self, *a):
            return False

    monkeypatch.setattr(httpx, "AsyncClient", Boom)
    monkeypatch.setattr(ChangelogService, "_github_entries", None)
    monkeypatch.setattr(ChangelogService, "_github_fetched_at", 0.0)
    monkeypatch.setattr(ChangelogService, "_github_failed_at", 0.0)
    assert asyncio.run(ChangelogService.refresh_from_github()) is False
    assert ChangelogService.get_entries(limit=3)  # git local o lista de respaldo
