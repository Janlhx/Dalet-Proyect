"""Spec-030: bromas internas (momentos)."""

import asyncio
import sqlite3
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from database.repositories.moments_repository import MomentsRepository
from services.persona import moments as mm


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
    r = MomentsRepository()
    r.execute, r.fetch_all = db.execute, db.fetch_all
    return r, db


def _user(uid, days=30, bot=False):
    return SimpleNamespace(id=uid, bot=bot, joined_at=datetime.now(timezone.utc) - timedelta(days=days))


class FakeNLP:
    def __init__(self, reply="times new roman | Dalet roasted Ana's CV font and the chat lost it"):
        self.reply, self.calls = reply, 0

    async def generate_reply(self, *a, **kw):
        self.calls += 1
        assert kw.get("quick_line") is True
        return self.reply


@pytest.fixture
def svc(monkeypatch):
    r, db = _repo()
    s = mm.MomentService(repo=r)
    state = {"store": True, "server": True, "active": (40, 10.0)}

    from services.privacy_service import privacy

    async def can_store(uid, sid):
        return state["store"] if uid != 666 else False

    async def server_on(sid):
        return state["server"]

    async def activity(server_id, bot_id=None):
        return state["active"]

    monkeypatch.setattr(privacy, "can_store", can_store)
    monkeypatch.setattr(privacy, "is_server_memory_enabled", server_on)
    monkeypatch.setattr(s, "server_activity", activity)
    s._state, s._db = state, db
    for k in ("MOMENT_MIN_PEOPLE", "MOMENT_SMALL_SERVER_ACTIVE", "MOMENTS_PER_SERVER_DAY", "INSIDE_JOKES_ENABLED"):
        monkeypatch.delenv(k, raising=False)
    return s


def _register(s, mid=1, server=5, channel=9, addressed=100):
    s.tracker.register(mid, server, channel, "times new roman? word 2003 energy", addressed, context="mira mi cv")


# -- detección ------------------------------------------------------------------
@pytest.mark.parametrize(
    "text,ok",
    [
        ("jajaja", True),
        ("JAJAJA", True),
        ("xd", True),
        ("XDDD", True),
        ("lmao", True),
        ("💀💀", True),
        ("jsjsjs", True),
        ("jaja que buena", False),
        ("ok", False),
        ("", False),
    ],
)
def test_is_laugh_text(text, ok):
    assert mm.is_laugh_text(text) is ok


def test_is_laugh_reaction():
    assert mm.is_laugh_reaction("😂")
    assert mm.is_laugh_reaction(SimpleNamespace(name="kekw", id=123))
    assert not mm.is_laugh_reaction("👍")


def test_threshold_scales_with_server_size():
    assert mm.moment_threshold(40, 10.0) == 3
    assert mm.moment_threshold(10, 10.0) == 2
    assert mm.moment_threshold(10, 1.0) == 3  # log reciente (deploy): no se confía
    assert mm.moment_threshold(None, None) == 3


def test_threshold_never_one(monkeypatch):
    monkeypatch.setenv("MOMENT_MIN_PEOPLE", "1")
    assert mm.moment_threshold(40, 10.0) == 2
    assert mm.moment_threshold(5, 10.0) == 2


# -- risas -> momento --------------------------------------------------------------
def test_big_server_needs_three(svc):
    _register(svc)
    nlp = FakeNLP()
    assert run(svc.on_laugh(1, _user(1), nlp)) is None
    assert run(svc.on_laugh(1, _user(2), nlp)) is None
    assert nlp.calls == 0
    mid = run(svc.on_laugh(1, _user(3), nlp))
    assert mid and nlp.calls == 1
    m = run(svc.repo.get_moment(mid))
    assert m["keywords"] == "times new roman" and m["laughers"] == 3
    assert run(svc.on_laugh(1, _user(4), nlp)) is None  # ya promovido
    assert run(svc.repo.is_part_of(mid, 100)) and run(svc.repo.is_part_of(mid, 2))


def test_small_server_two_never_one(svc):
    svc._state["active"] = (8, 10.0)
    _register(svc)
    nlp = FakeNLP()
    assert run(svc.on_laugh(1, _user(1), nlp)) is None
    assert run(svc.on_laugh(1, _user(1), nlp)) is None  # la misma persona dos veces cuenta una
    assert run(svc.on_laugh(1, _user(2), nlp))


def test_who_does_not_count(svc):
    _register(svc)
    nlp = FakeNLP()
    run(svc.on_laugh(1, _user(1, bot=True), nlp))
    run(svc.on_laugh(1, _user(2, days=1), nlp))  # recién llegado
    run(svc.on_laugh(1, _user(666), nlp))  # opt-out
    run(svc.on_laugh(1, _user(3), nlp))
    run(svc.on_laugh(1, _user(4), nlp))
    assert nlp.calls == 0
    assert run(svc.on_laugh(1, _user(5), nlp))


def test_window_expires(svc):
    svc.tracker.register(1, 5, 9, "x", 100, now=0.0)
    line = svc.tracker.add_laugher(1, 2, now=mm.LAUGH_WINDOW_SEC + 1)
    assert line is None


def test_unknown_message_ignored(svc):
    assert run(svc.on_laugh(999, _user(1), FakeNLP())) is None


@pytest.mark.parametrize("reply", ["SKIP", "", None, "sin separador", "a | b"])
def test_bad_summary_saves_nothing(svc, reply):
    _register(svc)
    nlp = FakeNLP(reply)
    for u in (1, 2, 3):
        run(svc.on_laugh(1, _user(u), nlp))
    assert run(svc.repo.list_moments(5)) == []


def test_server_memory_off_saves_nothing(svc):
    svc._state["server"] = False
    _register(svc)
    nlp = FakeNLP()
    for u in (1, 2, 3):
        run(svc.on_laugh(1, _user(u), nlp))
    assert nlp.calls == 0 and run(svc.repo.list_moments(5)) == []


def test_daily_cap(svc, monkeypatch):
    monkeypatch.setenv("MOMENTS_PER_SERVER_DAY", "1")
    nlp = FakeNLP()
    for mid in (1, 2):
        _register(svc, mid=mid)
        for u in (1, 2, 3):
            run(svc.on_laugh(mid, _user(u), nlp))
    assert len(run(svc.repo.list_moments(5))) == 1


def test_per_server_cap_drops_lowest():
    r, _ = _repo()
    for i in range(3):
        run(r.add_moment(5, 9, f"k{i}", "summary text", "line", [1, 2, 3 + i], None, max_per_server=3))
    run(r.add_moment(5, 9, "new", "summary text", "line", [1, 2, 3, 4, 5], None, max_per_server=3))
    kws = {m["keywords"] for m in run(r.list_moments(5))}
    assert len(kws) == 3 and "new" in kws


def test_expiry():
    r, db = _repo()
    run(r.ensure_schema())
    old = (datetime.now(timezone.utc) - timedelta(days=50)).strftime("%Y-%m-%d %H:%M:%S")
    db.conn.execute(
        "INSERT INTO ServerMoments (ServerID, Keywords, Summary, Laughers, CreatedAt) VALUES (5, 'old', 's', 3, ?)",
        (old,),
    )
    run(r.add_moment(5, 9, "new", "summary text", "line", [1, 2, 3], None))
    assert [m["keywords"] for m in run(r.list_moments(5))] == ["new"]


# -- callbacks ------------------------------------------------------------------
def _seed(svc, keywords="times new roman", created_days=2, server=5):
    ts = (datetime.now(timezone.utc) - timedelta(days=created_days)).strftime("%Y-%m-%d %H:%M:%S")
    run(svc.repo.ensure_schema())
    svc._db.conn.execute(
        "INSERT INTO ServerMoments (ServerID, Keywords, Summary, Laughers, CreatedAt) VALUES (?, ?, 'the font joke', 3, ?)",
        (server, keywords, ts),
    )
    svc._db.conn.commit()
    svc._moments_cache.clear()


def test_callback_needs_overlap_and_is_rare(svc):
    _seed(svc)
    assert run(svc.pick_callback(5, 9, {"pizza"}, now=1000.0)) is None
    m = run(svc.pick_callback(5, 9, {"times", "cv"}, now=1000.0))
    assert m and "font" in svc.callback_line(m)
    assert run(svc.pick_callback(5, 9, {"times"}, now=2000.0)) is None  # 1 por canal al día
    svc._moments_cache.clear()
    assert run(svc.pick_callback(5, 10, {"times"}, now=2000.0)) is None  # cooldown de 3 días del momento


def test_callback_not_in_first_day_nor_other_server(svc):
    _seed(svc, created_days=0.2)
    assert run(svc.pick_callback(5, 9, {"times"}, now=1000.0)) is None
    _seed(svc, created_days=5, server=6)
    assert run(svc.pick_callback(5, 9, {"times"}, now=1000.0)) is None


def test_used_only_when_reply_shares_keyword(svc):
    _seed(svc)
    m = run(svc.pick_callback(5, 9, {"times"}, now=1000.0))
    assert not run(svc.note_reply(m, "no sé de qué hablas"))
    assert run(svc.note_reply(m, "otra vez con times new roman?"))
    assert run(svc.repo.get_moment(m["id"]))["use_count"] == 1


def test_kill_switch(svc, monkeypatch):
    monkeypatch.setenv("INSIDE_JOKES_ENABLED", "0")
    _seed(svc)
    assert run(svc.pick_callback(5, 9, {"times"}, now=1000.0)) is None
    _register(svc)
    assert svc.tracker.get(1) is None


def test_forget_user_removes_moments_and_opinions():
    r, _ = _repo()
    mid = run(r.add_moment(5, 9, "kw", "summary text", "line", [1, 2, 3], addressed_user_id=50))
    run(r.add_moment(5, 9, "kw2", "summary text", "line", [7, 8, 9], addressed_user_id=None))
    oid = run(r.add_opinion(5, "farm", "farm aburre.", formed_by=50))
    run(r.add_pushback(oid, 2, 5))
    run(r.delete_user(50))
    assert run(r.get_moment(mid)) is None
    assert len(run(r.list_moments(5))) == 1
    assert run(r.list_opinions()) == []
    run(r.delete_user(7))
    assert run(r.list_moments(5)) == []


def test_privacy_forget_calls_moments(monkeypatch):
    import database.repositories.moments_repository as mod
    from services.privacy_service import PrivacyService

    r, _ = _repo()
    run(r.add_moment(5, 9, "kw", "summary text", "line", [1, 2, 3], addressed_user_id=50))
    monkeypatch.setattr(mod, "moments_repo", r)
    p = PrivacyService()

    async def noop(*a, **k):
        return None

    p.execute = noop
    run(p.forget_user(50))
    assert run(r.list_moments(5)) == []
