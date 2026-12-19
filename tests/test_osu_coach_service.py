"""Spec-032: servicio del coach (topes, caché, cola, cuenta propia, historial, logros, privacidad, paridad)."""

import asyncio
import hashlib
import sqlite3

import pytest

from services import ai_budget as ab
from services.osu_coach import facts
from services.osu_coach import service as cs
from services.osu_coach.engine import CoachInputError
from tests.coach_helpers import make_osr, make_osu


def run(coro):
    return asyncio.run(coro)


# -- un replay sintético que cuadra exacto (nivel completo) ---------------------------------
def _map_and_replay(player="Litxe", n=60):
    pts = [(100 + 40 * (i % 6), 100 + 30 * (i % 4), 1000 + 300 * i) for i in range(n)]
    osu = make_osu("\n".join(f"{x},{y},{t},1,0" for x, y, t in pts))
    md5 = hashlib.md5(osu.encode()).hexdigest()
    frames = []
    for i, (x, y, t) in enumerate(pts):
        off = (-4 if i % 2 else 4) + (i % 3)
        frames += [(t + off, x, y, 1 + (i % 2)), (t + off + 40, x, y, 0)]
    frames.append((pts[-1][2] + 1000, 0, 0, 0))
    data = make_osr(frames, md5=md5, player=player, counts=(n, 0, 0, 0), combo=n)
    return osu, md5, data


class FakeOsu:
    def __init__(self, osu_text, md5, scores=None):
        self.text, self.md5, self.scores = osu_text, md5, scores or []
        self.lookups = 0

    async def _get(self, ep, params=None):
        self.lookups += 1
        assert ep == "beatmaps/lookup" and params["checksum"] == self.md5
        return {"id": 42, "mode": "osu", "version": "Hard", "beatmapset": {"artist": "A", "title": "T"}}

    async def get_osu_file_bytes(self, bid):
        return self.text.encode()

    async def get_user(self, name, mode):
        return {"id": 999}

    async def get_user_beatmap_scores(self, b, u, mode="osu"):
        return self.scores


class LinkedRepo:
    def __init__(self, name):
        self.name = name

    async def get_linked_username(self, uid, server="bancho"):
        return self.name


class MemRepo:
    def __init__(self, rows=None):
        self.rows = list(rows or [])
        self.saved = []

    async def history(self, uid):
        return list(self.rows)

    async def save(self, row):
        self.saved.append(row)
        return True


class FakeAch:
    def __init__(self):
        self.calls = []

    async def observe_coach(self, *a, **kw):
        self.calls.append((a, kw))
        return ["coach_first"]


@pytest.fixture(autouse=True)
def fresh_budget(monkeypatch):
    monkeypatch.delenv("DALET_ENV", raising=False)
    monkeypatch.delenv("OWNER_ID", raising=False)
    monkeypatch.delenv("COACH_DAILY_PER_USER", raising=False)
    monkeypatch.delenv("COACH_DAILY_PER_SERVER", raising=False)
    b = ab.AiBudget()
    monkeypatch.setattr(ab, "ai_budget", b)
    ab.set_ai_scope(10, 1, 100)

    async def allow(*a, **k):
        return True

    from services import privacy_service

    monkeypatch.setattr(privacy_service.privacy, "can_store", allow)
    return b


def _svc(osu, repo=None, ach=None):
    return cs.CoachService(osu_service=osu, nlp_service=None, repo=repo or MemRepo(), achievements=ach or FakeAch())


def test_full_analysis_own_replay_saves_metrics_and_verifies_score():
    osu_text, md5, data = _map_and_replay()
    score = {
        "id": 5,
        "statistics": {"great": 60, "ok": 0, "meh": 0, "miss": 0},
        "max_combo": 60,
        "mods": [],
        "ended_at": "2026-12-01T10:00:00Z",
    }
    repo, ach = MemRepo(), FakeAch()
    svc = _svc(FakeOsu(osu_text, md5, [score]), repo, ach)
    rep = run(svc.analyze(data, user_id=1, server_id=10, lang="es", osu_repo=LinkedRepo("litxe")))
    assert rep.ev["level"] == "full" and rep.own and rep.saved
    assert repo.saved[0]["replay_hash"] == hashlib.sha256(data).hexdigest()
    assert "frames" not in str(repo.saved[0]["stats"])  # nunca el replay, solo métricas
    assert rep.score_verified is True and rep.achievements == ["coach_first"]
    assert ach.calls[0][1]["when"] == "2026-12-01 10:00:00"  # fecha del puntaje, no la de hoy
    assert rep.comment_source == "template" and rep.comment


def test_other_players_replay_is_not_saved_and_gives_no_achievements():
    osu_text, md5, data = _map_and_replay(player="someone_else")
    repo, ach = MemRepo(), FakeAch()
    rep = run(
        _svc(FakeOsu(osu_text, md5), repo, ach).analyze(
            data, user_id=1, server_id=10, lang="en", osu_repo=LinkedRepo("Litxe")
        )
    )
    assert not rep.own and not repo.saved and not ach.calls and rep.history is None


def test_score_not_on_osu_blocks_achievements():
    osu_text, md5, data = _map_and_replay()
    ach = FakeAch()
    other = {"id": 6, "statistics": {"great": 59, "ok": 1, "meh": 0, "miss": 0}, "max_combo": 60, "mods": []}
    rep = run(
        _svc(FakeOsu(osu_text, md5, [other]), ach=ach).analyze(
            data, user_id=1, server_id=10, lang="en", osu_repo=LinkedRepo("Litxe")
        )
    )
    assert rep.score_verified is False and rep.achievements == [] and not ach.calls


def test_daily_caps_and_cache(fresh_budget):
    osu_text, md5, _ = _map_and_replay()
    svc = _svc(FakeOsu(osu_text, md5))
    assert fresh_budget.coach_user_limit == 5 and fresh_budget.coach_server_limit == 50  # defaults
    fresh_budget.coach_user_limit = 3
    replays = []
    for k in range(4):  # 4 replays distintos (cambia el jugador -> cambia el hash)
        replays.append(_map_and_replay(player=f"p{k}")[2])
    for data in replays[:3]:
        run(svc.analyze(data, user_id=1, server_id=10, lang="en"))
    with pytest.raises(cs.CoachLimit) as e:
        run(svc.analyze(replays[3], user_id=1, server_id=10, lang="en"))
    assert e.value.scope == "user"
    # pedir otra vez uno ya analizado sale de la caché y no cuenta
    rep = run(svc.analyze(replays[0], user_id=1, server_id=10, lang="en"))
    assert rep.cached
    assert fresh_budget.user_coach[1] == 3 and fresh_budget.server_coach[10] == 3
    rows = fresh_budget.drain_pending()
    assert {r[1] for r in rows} >= {"coach_user", "coach_server"}  # se guardan en AiUsageDaily


def test_server_cap(fresh_budget):
    fresh_budget.coach_server_limit = 1
    osu_text, md5, data = _map_and_replay()
    svc = _svc(FakeOsu(osu_text, md5))
    run(svc.analyze(data, user_id=1, server_id=10, lang="en"))
    ab.set_ai_scope(10, 2, 100)
    with pytest.raises(cs.CoachLimit) as e:
        run(svc.analyze(_map_and_replay(player="x")[2], user_id=2, server_id=10, lang="en"))
    assert e.value.scope == "server"


def test_owner_and_dev_skip_daily_cap(fresh_budget, monkeypatch):
    fresh_budget.coach_user_limit = 1
    osu_text, md5, _ = _map_and_replay()
    svc = _svc(FakeOsu(osu_text, md5))
    replays = [_map_and_replay(player=f"o{k}")[2] for k in range(3)]
    run(svc.analyze(replays[0], user_id=1, server_id=10, lang="en"))
    with pytest.raises(cs.CoachLimit):
        run(svc.analyze(replays[1], user_id=1, server_id=10, lang="en"))
    # el dueño del bot (bot.owner_id) no tiene tope diario
    run(svc.analyze(replays[1], user_id=1, server_id=10, lang="en", exempt=True))
    # OWNER_ID y DALET_ENV=dev tampoco
    monkeypatch.setenv("OWNER_ID", "1")
    assert ab.AiBudget().coach_exempt_users == {1}
    monkeypatch.delenv("OWNER_ID")
    monkeypatch.setenv("DALET_ENV", "dev")
    dev = ab.AiBudget()
    dev.coach_user_limit = 1
    dev.user_coach[1] = 99
    assert dev.coach_block(ab.AiScope(10, 1, 100)) is None
    monkeypatch.setenv("DALET_ENV", "prod")
    prod = ab.AiBudget()
    prod.coach_user_limit = 1
    prod.user_coach[1] = 1
    assert prod.coach_block(ab.AiScope(10, 1, 100)) == "user"


def test_is_bot_owner():
    from handlers.modules.osu_coach_view import is_bot_owner

    class B:
        owner_id = 7
        owner_ids = None

    assert is_bot_owner(B(), 7) and not is_bot_owner(B(), 8)

    class C:
        owner_id = None
        owner_ids = {3, 4}

    assert is_bot_owner(C(), 4) and not is_bot_owner(C(), 7)


def test_queue_full_raises_busy():
    osu_text, md5, data = _map_and_replay()
    svc = _svc(FakeOsu(osu_text, md5))

    async def scenario():
        await svc._sem.acquire()  # alguien está analizando
        svc._waiting = cs.QUEUE_MAX
        with pytest.raises(cs.CoachBusy):
            await svc.analyze(data, user_id=1, server_id=10, lang="en")
        svc._sem.release()

    run(scenario())


def test_map_errors():
    osu_text, md5, data = _map_and_replay()
    bad = FakeOsu(osu_text + "\n// cambiado", md5)
    with pytest.raises(CoachInputError) as e:
        run(_svc(bad).analyze(data, user_id=1, server_id=10, lang="en"))
    assert e.value.code == "map_changed"


def test_score_matches_mods_and_counts():
    ev = {"counts": {"300": 10, "100": 1, "50": 0, "miss": 2}, "max_combo": 30, "mods": ["HD", "NC"]}
    s = {
        "statistics": {"count_300": 10, "count_100": 1, "count_50": 0, "count_miss": 2},
        "max_combo": 30,
        "mods": [{"acronym": "HD"}, {"acronym": "DT"}, {"acronym": "CL"}],
    }
    assert cs.score_matches(s, ev)
    assert not cs.score_matches(dict(s, max_combo=29), ev)
    assert not cs.score_matches(dict(s, mods=["HD"]), ev)


def test_history_compare_and_suggestions():
    ev = {
        "level": "full",
        "stars": 5.0,
        "beatmap_md5": "m0",
        "counts": {"miss": 6},
        "metrics": {
            "timing": {"ur": 110.0, "n": 400, "mean": -6.0, "ci95": (-7.0, -5.0)},
            "bias": "early",
            "misses": [{"type": "aim_over"}] * 4 + [{"type": "notelock"}] * 2,
        },
    }
    hist = [
        {"stars": 5.2, "ur_real": u, "beatmap_md5": f"m{k}", "bias": "early"}
        for k, u in enumerate((120, 130, 140, 150), 1)
    ]
    h = facts.history_compare(ev, hist)
    assert h["enough"] and h["rank"] == 1 and h["claim"] == "best"
    assert facts.history_compare(ev, hist[:2]) == {"enough": False, "previous": 2}
    assert facts.history_compare(ev, [dict(x, stars=7.0) for x in hist])["enough"] is False  # otra banda
    sugg = facts.allowed_suggestions(ev, hist)
    assert "S1" in sugg and "S2" in sugg and "S4" in sugg
    payload = facts.build(ev, h, hist)
    assert payload["allowed_suggestions"] == sugg and payload["level"] == "full"


def test_coach_achievement_rules():
    from services import osu_achievements as oa

    ev = {
        "stars": 5.0,
        "metrics": {
            "timing": {"ur": 92.0, "n": 400, "ci95": (-1.0, 1.5)},
            "stream_alternation": {"ratio": 0.95, "notes": 150},
            "misses": [{"type": "aim_over"}, {"type": "no_tap"}, {"type": "no_tap"}, {"type": "aim_under"}],
        },
    }
    history = [
        {"stars": 5.1, "ur_real": 100 + k, "stats": {"hits": 350, "misses_classified": 10, "aim_over": 6}}
        for k in range(5)
    ]
    codes = {h["code"] for h in oa.evaluate_coach(ev, history, {"score_id": 1})}
    assert codes == {
        "coach_first",
        "coach_metronome",
        "coach_ur_record",
        "coach_no_bias",
        "coach_two_fingers",
        "coach_corrected",
    }
    # un mapa fácil o con pocos golpes no da metrónomo ni récord
    easy = dict(ev, stars=3.0, metrics=dict(ev["metrics"], timing={"ur": 92.0, "n": 100, "ci95": (-1.0, 1.5)}))
    codes = {h["code"] for h in oa.evaluate_coach(easy, history, {})}
    assert not codes & {"coach_metronome", "coach_ur_record", "coach_no_bias"}


def test_cooldown_parity_and_release():
    from services.cooldowns import BUCKET_SECONDS, PREFIX_COMMAND_BUCKETS, SLASH_COMMAND_BUCKETS, CooldownStore

    assert PREFIX_COMMAND_BUCKETS["coach"] == SLASH_COMMAND_BUCKETS["coach"] == "osu_coach"
    assert BUCKET_SECONDS["osu_coach"] == 60
    store = CooldownStore()
    assert store.hit(1, "osu_coach", now=0) == 0
    assert store.hit(1, "osu_coach", now=10) > 0
    store.release(1, "osu_coach")
    assert store.hit(1, "osu_coach", now=11) == 0


def test_slash_and_prefix_commands_exist():
    from handlers.dalet_osucommands import OsuHandler
    from handlers.dalet_slash_commands import SlashCommands

    assert "coach" in {c.name for c in OsuHandler.__cog_commands__}
    assert "coach" in {c.name for c in SlashCommands.__cog_app_commands__}


class _SqliteDB:
    def __init__(self):
        self.conn = sqlite3.connect(":memory:")

    async def execute(self, q, *a):
        cur = self.conn.execute(q, a)
        self.conn.commit()
        return cur

    async def fetch_all(self, q, *a):
        return self.conn.execute(q, a).fetchall()


def test_repository_roundtrip_and_forget(monkeypatch):
    from database.repositories.osu_coach_repository import OsuCoachRepository

    repo = OsuCoachRepository()
    db = _SqliteDB()
    monkeypatch.setattr(repo, "execute", db.execute)
    monkeypatch.setattr(repo, "fetch_all", db.fetch_all)
    row = {
        "user_id": 1,
        "beatmap_md5": "m",
        "replay_hash": "h1",
        "level": "full",
        "stars": 5.0,
        "ur_real": 120.0,
        "stats": {"bias": "late", "hits": 300},
    }
    assert run(repo.save(row)) and not run(repo.save(row))  # el mismo replay no cuenta dos veces
    run(repo.save(dict(row, user_id=2, replay_hash="h2")))
    hist = run(repo.history(1))
    assert len(hist) == 1 and hist[0]["bias"] == "late" and hist[0]["stats"]["hits"] == 300
    assert run(repo.count_for_user(1)) == 1
    run(repo.delete_user(1))
    assert run(repo.count_for_user(1)) == 0 and run(repo.count_for_user(2)) == 1


def test_privacy_forget_and_summary_cover_coach(monkeypatch):
    from services import privacy_service as ps

    class Fake:
        deleted, counted = [], []

        async def ensure_schema(self):
            return True

        async def delete_user(self, uid):
            self.deleted.append(uid)

        async def count_for_user(self, uid):
            self.counted.append(uid)
            return 4

    fake = Fake()
    monkeypatch.setattr("database.repositories.osu_coach_repository.osu_coach_repo", fake)
    svc = ps.PrivacyService()

    async def noop(*a, **k):
        return None

    from database.repositories import base_repository as br

    for name in ("execute", "fetch_one", "fetch_all"):
        monkeypatch.setattr(br.BaseRepository, name, noop)
    monkeypatch.setattr(ps.SQLiteManager, "execute", noop)
    monkeypatch.setattr(ps.SQLiteManager, "fetch_one", noop)
    run(svc.forget_user(7))
    assert fake.deleted == [7]
    assert run(svc.summarize_user(7))["osu_coach"] == 4
