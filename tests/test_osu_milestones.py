"""Spec-029: hitos de osu! que Dalet recuerda."""

import asyncio
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from database.repositories.osu_milestone_repository import OsuMilestoneRepository
from services import osu_milestones as om


def run(coro):
    return asyncio.run(coro)


class _FakeDB:
    def __init__(self):
        self.conn = sqlite3.connect(":memory:")

    async def execute(self, query, *args):
        cur = self.conn.execute(query, args)
        self.conn.commit()
        return cur

    async def fetch_all(self, query, *args):
        return self.conn.execute(query, args).fetchall()


def _repo():
    db = _FakeDB()
    r = OsuMilestoneRepository()
    r.execute, r.fetch_all = db.execute, db.fetch_all
    return r, db


def _iso(days_ago=0.0):
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()


def _play(passed=True, pp=200.0, sid=1, hits=1000, stars=5.0, days=0.0):
    return {
        "id": sid,
        "passed": passed,
        "rank": "S" if passed else "F",
        "accuracy": 0.97,
        "pp": pp,
        "statistics": {"count_300": hits, "count_miss": 0},
        "beatmap": {"version": "Extra", "difficulty_rating": stars, "count_circles": 1000},
        "beatmapset": {"artist": "Camellia", "title": "Song"},
        "mods": [{"acronym": "DT"}],
        "ended_at": _iso(days),
    }


# -- detección pura -------------------------------------------------------------
def test_detect_near_miss():
    items = om.detect_from_recent(_play(passed=False, hits=950), "osu", None)
    assert items[0]["kind"] == "near_miss" and "95.0%" in items[0]["detail"] and "+DT" in items[0]["detail"]
    assert om.detect_from_recent(_play(passed=False, hits=800), "osu", None) == []
    assert om.detect_from_recent(_play(passed=False, hits=950, stars=3.0), "osu", None) == []


def test_detect_recent_top_and_record():
    top = {"pps": [300.0, 250, 240, 230, 220, 210], "top1_id": 99}
    assert om.detect_from_recent(_play(pp=225), "osu", top)[0]["kind"] == "top_play"
    assert om.detect_from_recent(_play(pp=310), "osu", top)[0]["kind"] == "pp_record"
    assert om.detect_from_recent(_play(pp=100), "osu", top) == []
    assert om.detect_from_recent(_play(pp=310), "osu", None) == []


def test_detect_from_top():
    scores = [_play(pp=400, sid=1, days=2), _play(pp=300, sid=2, days=30), _play(pp=290, sid=3, days=1)]
    items = om.detect_from_top(scores, "osu", last_record_score_id=None)
    assert [i["kind"] for i in items] == ["pp_record", "top_play"]
    assert om.detect_from_top(scores, "osu", last_record_score_id=1)[0]["kind"] == "top_play"


def test_detect_from_stats():
    assert om.rank_mark(9842) == 10_000
    items = om.detect_from_stats(10500, 9842, 5900, 6010)
    kinds = {i["kind"]: i["value"] for i in items}
    assert kinds == {"rank_jump": 10_000, "pp_mark": 6000}
    assert om.detect_from_stats(10500, 9842, 5900, 5950, last_rank_mark=10_000) == []
    assert om.detect_from_stats(None, 9842, None, 6010) == []  # sin dato anterior, nada


# -- repositorio ----------------------------------------------------------------
def test_repo_dedupe_daily_and_cap():
    r, db = _repo()
    assert run(r.add(1, 5, "osu", "top_play", 200, "top_play: a", score_id=10))
    assert not run(r.add(1, 5, "osu", "top_play", 200, "top_play: a", score_id=10))  # mismo score
    assert not run(r.add(1, 5, "osu", "top_play", 210, "top_play: b", score_id=11))  # mismo tipo hoy
    assert run(r.add(1, 5, "osu", "near_miss", 95, "near_miss: c", score_id=12))
    assert not run(r.add(1, 5, "osu", "bogus", 1, "x"))
    # tope de 30 por usuario
    for i in range(40):
        db.conn.execute(
            "INSERT INTO OsuMilestones (UserID, ServerID, Mode, Kind, Detail, CreatedAt) VALUES (2, 5, 'osu', 'pp_mark', 'x', ?)",
            ((datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S"),),
        )
    assert run(r.add(2, 5, "osu", "rank_jump", 1000, "rank_jump: y"))
    assert run(r.count_for_user(2)) == 30


def test_repo_expiry_and_server_scope():
    r, db = _repo()
    run(r.ensure_schema())
    db.conn.execute(
        "INSERT INTO OsuMilestones (UserID, ServerID, Mode, Kind, Detail, CreatedAt) VALUES (1, 5, 'osu', 'pp_mark', 'old', ?)",
        ((datetime.now(timezone.utc) - timedelta(days=70)).strftime("%Y-%m-%d %H:%M:%S"),),
    )
    run(r.add(1, 5, "osu", "near_miss", 95, "near_miss: new", score_id=1))
    assert run(r.count_for_user(1)) == 1
    assert len(run(r.recent_for_user(1, 5))) == 1
    assert run(r.recent_for_user(1, 6)) == []  # otro servidor
    assert len(run(r.recent_for_server(5))) == 1
    run(r.delete_user(1))
    assert run(r.count_for_user(1)) == 0


# -- servicio: cuenta propia, privacidad, contexto --------------------------------
class _OsuRepo:
    def __init__(self, linked="jan", cached=None):
        self.linked, self.cached = linked, cached

    async def get_linked_username(self, uid, server="bancho"):
        return self.linked

    async def get_cached_stats(self, uid, mode="osu"):
        return self.cached


@pytest.fixture
def svc(monkeypatch):
    r, _ = _repo()
    s = om.OsuMilestoneService(repo=r)
    allowed = {"value": True}

    async def can_store(uid, sid):
        return allowed["value"]

    from services.privacy_service import privacy

    monkeypatch.setattr(privacy, "can_store", can_store)
    s._allowed_flag = allowed
    return s


def test_only_own_account(svc):
    play = _play(passed=False, hits=950)
    assert run(svc.observe_recent(_OsuRepo("jan"), 1, 5, "someoneelse", "bancho", "osu", play, {}, None)) == 0
    assert run(svc.observe_recent(_OsuRepo("jan"), 1, 5, "jan", "akatsuki", "osu", play, {}, None)) == 0
    assert run(svc.observe_recent(_OsuRepo("jan"), 1, 5, "JAN", "bancho", "osu", play, {}, None)) == 1


def test_privacy_blocks(svc):
    svc._allowed_flag["value"] = False
    play = _play(passed=False, hits=950)
    assert run(svc.observe_recent(_OsuRepo("jan"), 1, 5, "jan", "bancho", "osu", play, {}, None)) == 0


def test_stats_milestones_from_top(svc):
    user = {"statistics": {"global_rank": 9842, "pp": 6010}}
    n = run(
        svc.observe_top(_OsuRepo("jan", {"global_rank": 10500, "pp": 5900}), 1, 5, "jan", "bancho", "osu", [], user)
    )
    assert n == 2


def test_context_line_rules(svc):
    run(svc.repo.add(1, 5, "osu", "near_miss", 95, "near_miss: failed X at 95.0%", score_id=1))
    run(svc.repo.add(1, 5, "osu", "top_play", 300, "top_play: 300pp on Y", score_id=2))
    line = run(svc.context_line(1, 5, "jan", message_is_osu=False, now=1000.0))
    assert line and line.count("|") == 0 and "top_play" in line  # una sola, la más nueva
    assert run(svc.context_line(1, 5, "jan", message_is_osu=False, now=2000.0)) is None  # 24 h
    later = run(svc.context_line(1, 5, "jan", message_is_osu=False, now=1000.0 + 90000))
    assert later and "near_miss" in later
    assert run(svc.context_line(1, 5, "jan", message_is_osu=False, now=1000.0 + 200000)) is None  # todas usadas
    both = run(svc.context_line(1, 5, "jan", message_is_osu=True, now=1000.0 + 200000))
    assert both and "near_miss" in both and "top_play" in both
    assert run(svc.context_line(1, 6, "jan", message_is_osu=True)) is None  # otro servidor


def test_forget_user_deletes_milestones(monkeypatch):
    import database.repositories.osu_milestone_repository as mod
    from services.privacy_service import PrivacyService

    r, _ = _repo()
    run(r.add(1, 5, "osu", "near_miss", 95, "near_miss: x", score_id=1))
    monkeypatch.setattr(mod, "osu_milestones", r)
    p = PrivacyService()

    async def noop(*a, **k):
        return None

    p.execute = noop
    run(p.forget_user(1))
    assert run(r.count_for_user(1)) == 0


def test_memory_context_injects_only_on_direct(monkeypatch):
    from services.memory_service import MemoryService

    class Repo:
        async def get_channel_messages(self, *a, **k):
            return []

        async def get_all_user_memories(self, *a):
            return []

    calls = []

    async def fake_line(user_id, server_id, user_name, msg):
        calls.append(user_id)
        return "[osu! de jan, reciente] near_miss"

    ms = MemoryService(Repo())
    monkeypatch.setattr(MemoryService, "_osu_milestone_line", staticmethod(fake_line))
    ctx = run(ms.get_relevant_context(1, 2, "hola", check_user_memory=True, server_id=5, user_name="jan"))
    assert "[osu! de jan" in ctx
    ctx2 = run(ms.get_relevant_context(1, 2, "hola", check_user_memory=False, server_id=5, user_name="jan"))
    assert "[osu! de jan" not in ctx2 and calls == [2]
