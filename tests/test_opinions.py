"""Spec-030: opiniones que Dalet mantiene."""

import asyncio
import sqlite3

import pytest

from database.repositories.moments_repository import MomentsRepository
from services.persona import opinions as op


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


@pytest.fixture
def svc(monkeypatch):
    db = _FakeDB()
    r = MomentsRepository()
    r.execute, r.fetch_all = db.execute, db.fetch_all
    s = op.OpinionService(repo=r)
    from services.privacy_service import privacy

    async def can_store(uid, sid):
        return uid != 666

    monkeypatch.setattr(privacy, "can_store", can_store)
    monkeypatch.delenv("OPINION_MIN_PEOPLE", raising=False)
    return s


def test_base_file_loads_and_matches(svc):
    assert len(svc.base) >= 10
    o = run(svc.opinion_for("dalet qué opinas de times new roman para mi cv", "es"))
    assert o["kind"] == "base" and o["id"] == "times_new_roman" and "mantenla" in o["line"]
    assert run(svc.opinion_for("hola cómo estás", "es")) is None
    en = run(svc.opinion_for("do you like farm maps", "en"))
    assert en["id"] == "farm_maps" and en["stance"] == svc.match_base("farm maps")["stance_en"]


def test_keyword_whole_word(svc):
    assert svc.match_base("me gusta el dt") is not None
    assert svc.match_base("un dtx raro") is None


def test_opinion_question_detection():
    assert op.is_opinion_question("Dalet, ¿qué opinas de los gatos?")
    assert op.is_opinion_question("what do you think about cats")
    assert not op.is_opinion_question("los gatos son lindos")


def test_learned_opinion_formed_and_reused(svc):
    oid = run(
        svc.maybe_form(
            5,
            1,
            "dalet que opinas de los gatos negros",
            "Los gatos negros son superiores. Fin.",
            mentions_member=False,
            already_matched=False,
        )
    )
    assert oid
    o = run(svc.opinion_for("y los gatos negros entonces?", "es"))
    assert o["kind"] == "learned" and o["stance"] == "Los gatos negros son superiores."
    # global: una sola Dalet, en otro servidor opina lo mismo
    assert run(svc.opinion_for("y los gatos negros entonces?", "es"))["id"] == oid


def test_not_formed_when_member_mentioned_or_not_a_question(svc):
    assert (
        run(svc.maybe_form(5, 1, "qué opinas de juan", "Juan es raro.", mentions_member=True, already_matched=False))
        is None
    )
    assert run(svc.maybe_form(5, 1, "los gatos negros", "Sí.", mentions_member=False, already_matched=False)) is None
    assert (
        run(
            svc.maybe_form(
                5, 666, "qué opinas de los gatos", "Superiores.", mentions_member=False, already_matched=False
            )
        )
        is None
    )


def test_one_person_cannot_change_it(svc):
    oid = run(svc.maybe_form(5, 1, "que opinas de los gatos negros", "Los gatos negros son superiores.", False, False))
    o = {"kind": "learned", "id": oid, "stance": "x"}
    for day in ("2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-05"):
        for _ in range(4):
            assert run(svc.record_pushback(o, 2, 5, day=day)) is None
    assert run(svc.repo.list_opinions())[0]["strength"] == 2


def test_three_people_two_servers_two_days_weaken_then_delete(svc):
    oid = run(svc.maybe_form(5, 1, "que opinas de los gatos negros", "Los gatos negros son superiores.", False, False))
    o = {"kind": "learned", "id": oid, "stance": "x"}
    run(svc.record_pushback(o, 2, 5, day="2026-12-01"))
    run(svc.record_pushback(o, 3, 5, day="2026-12-01"))
    assert run(svc.record_pushback(o, 4, 7, day="2026-12-01")) is None  # un solo día
    assert run(svc.record_pushback(o, 4, 7, day="2026-12-02")) == 1
    for uid, sid, day in ((2, 5, "2026-12-03"), (3, 7, "2026-12-03")):
        run(svc.record_pushback(o, uid, sid, day=day))
    assert run(svc.record_pushback(o, 4, 5, day="2026-12-04")) == 0
    assert run(svc.repo.list_opinions()) == []


def test_one_server_of_trolls_cannot_change_it(svc):
    oid = run(svc.maybe_form(5, 1, "que opinas de los gatos negros", "Los gatos negros son superiores.", False, False))
    o = {"kind": "learned", "id": oid, "stance": "x"}
    for uid in range(10, 20):
        for day in ("2026-12-01", "2026-12-02", "2026-12-03"):
            assert run(svc.record_pushback(o, uid, 5, day=day)) is None
    assert run(svc.repo.list_opinions())[0]["strength"] == 2


def test_server_specific_topics_are_not_stored(svc):
    terms = {"general", "speedrun gang", "pepino"}
    assert (
        run(svc.maybe_form(5, 1, "que opinas del canal general", "Es un caos.", False, False, server_terms=terms))
        is None
    )
    assert (
        run(svc.maybe_form(5, 1, "que opinas de speedrun gang", "Son raros.", False, False, server_terms=terms)) is None
    )
    assert (
        run(
            svc.maybe_form(
                5, 1, "dalet que opinas del pepino", "El pepino es sagrado.", False, False, server_terms=terms
            )
        )
        is None
    )
    assert run(
        svc.maybe_form(5, 1, "que opinas de los gatos negros", "Superiores, obvio.", False, False, server_terms=terms)
    )


def test_server_terms_collects_channels_roles_and_moments():
    class R:
        def __init__(self, name, default=False):
            self.name, self._d = name, default

        def is_default(self):
            return self._d

    class C:
        def __init__(self, name):
            self.name = name

    class G:
        id, name = 5, "Los Pibes"
        channels = [C("general"), C("osu-scores")]
        roles = [R("@everyone", True), R("Mods")]

    class Repo:
        async def list_moments(self, sid):
            return [{"keywords": "pepino ensalada"}]

    terms = run(op.OpinionService.server_terms(G(), repo=Repo()))
    assert {"los pibes", "general", "osu scores", "mods", "pepino", "ensalada"} <= terms
    assert "@everyone" not in terms


def test_base_opinions_never_change(svc):
    o = {"kind": "base", "id": "farm_maps", "stance": "x"}
    for uid in range(10):
        assert run(svc.record_pushback(o, uid, 5, day=f"2026-12-0{uid % 3 + 1}")) is None


def test_memory_analysis_carries_pushback_signal(monkeypatch):
    from services.memory_service import MemoryService

    class Repo:
        async def get_user_persona(self, uid):
            return None

    ms = MemoryService(Repo())
    seen = {}

    async def fake_llm(http_client, prompt, nlp_service=None):
        seen["prompt"] = prompt
        return {"save": False, "opinion_pushback": True}

    async def allow(uid):
        return True

    monkeypatch.setattr(ms, "_call_memory_llm", fake_llm)
    monkeypatch.setattr(MemoryService, "_privacy_allows", staticmethod(allow))
    import services.memory_service as msmod

    monkeypatch.setattr(msmod, "_memory_providers", lambda n: [("deepseek", "k")])
    hits = []

    async def cb():
        hits.append(1)

    nlp = type("N", (), {"_http_client": object()})()
    run(
        ms.analyze_and_record_memory(
            1,
            "ana",
            "no estoy de acuerdo para nada con eso",
            "pues yo sí",
            nlp,
            server_id=5,
            opinion_stance="Los gatos negros son superiores.",
            on_opinion_pushback=cb,
        )
    )
    assert "opinion_pushback" in seen["prompt"] and hits == [1]


def test_context_injects_one_opinion_and_remembers_it(monkeypatch):
    from services.memory_service import MemoryService
    from services.privacy_service import privacy

    class Repo:
        async def get_channel_messages(self, *a, **k):
            return []

    async def server_on(sid):
        return False  # sin memoria del servidor: solo opiniones base

    monkeypatch.setattr(privacy, "is_server_memory_enabled", server_on)
    ms = MemoryService(Repo())
    ctx = run(
        ms.get_relevant_context(
            9, 1, "qué opinas de times new roman y el dt", check_user_memory=False, server_id=5, user_name="ana"
        )
    )
    assert ctx.count("[Tu opinión") == 1
    flavor = ms.take_flavor(9, 1)
    assert flavor["opinion"]["kind"] == "base" and flavor["moment"] is None
    assert ms.take_flavor(9, 1) == {}
