"""Spec-029: la línea de Dalet en /recent y /top."""

import asyncio
import random

import pytest

from services import osu_voice as ov
from services.ai_budget import AiBudget, AiScope, ai_budget, set_ai_scope


def run(coro):
    return asyncio.run(coro)


def _play(passed=True, acc=0.95, miss=3, stars=5.5, pp=150.0, sid=1, objs=1000, hits=None):
    hits = objs if hits is None else hits
    return {
        "id": sid,
        "passed": passed,
        "rank": "A" if passed else "F",
        "accuracy": acc,
        "pp": pp if passed else None,
        "statistics": {"count_300": hits - miss, "count_100": 0, "count_50": 0, "count_miss": miss},
        "beatmap": {"version": "Insane", "difficulty_rating": stars, "count_circles": objs, "max_combo": 1200},
        "beatmapset": {"artist": "A", "title": "Song"},
        "max_combo": 500,
        "mods": [],
    }


class FakeNLP:
    def __init__(self, reply="ok, esa sí.", raise_exc=False):
        self.reply, self.raise_exc, self.calls = reply, raise_exc, []

    async def generate_reply(self, trigger, context, username, **kw):
        self.calls.append(kw)
        if self.raise_exc:
            raise TimeoutError("slow")
        return self.reply


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    monkeypatch.delenv("OSU_VOICE_ENABLED", raising=False)
    ai_budget.user_osu_lines.clear()
    ai_budget.server_osu_lines.clear()
    set_ai_scope(1, 10, 100)
    yield


def _voice(seed=0):
    return ov.OsuVoice(rng=random.Random(seed))


def test_classification():
    f = ov.play_facts(_play(), "osu")
    assert ov.classify(f, top_threshold_pp=140.0) == (ov.NOTABLE, "top_play")
    fail = ov.play_facts(_play(passed=False, hits=920), "osu")
    assert fail["completion"] == 92.0
    assert ov.classify(fail) == (ov.NOTABLE, "near_miss")
    fc = ov.play_facts(_play(acc=0.985, miss=0, stars=6.0, pp=100), "osu")
    assert ov.classify(fc, top_threshold_pp=300) == (ov.NOTABLE, "fc")
    assert ov.classify(ov.play_facts(_play(miss=20, pp=50), "osu"), top_threshold_pp=300)[0] == ov.MILD
    assert ov.classify(ov.play_facts(_play(pp=50), "osu"), top_threshold_pp=300) == (ov.PLAIN, "plain")
    assert ov.classify(ov.play_facts(_play(passed=False, hits=300), "osu"))[0] == ov.MILD


def test_ai_only_for_notable():
    v, nlp = _voice(), FakeNLP()
    run(v.line_for_recent(nlp, _play(miss=20, pp=50, sid=2), "osu", "es", "jan", osu_user_id=None, total_pp=10000))
    assert nlp.calls == []
    line = run(v.line_for_recent(nlp, _play(passed=False, hits=950, sid=3), "osu", "es", "jan"))
    assert line == "ok, esa sí."
    assert nlp.calls and nlp.calls[0]["quick_line"] is True
    assert ai_budget.user_osu_lines[10] == 1 and ai_budget.server_osu_lines[1] == 1


def test_cap_reached_uses_free_line():
    ai_budget.user_osu_lines[10] = ai_budget.osu_user_limit
    v, nlp = _voice(), FakeNLP()
    line = run(v.line_for_recent(nlp, _play(passed=False, hits=950, sid=4), "osu", "en", "jan"))
    assert nlp.calls == []
    assert line in v._lines["near_miss"]["en"]


def test_cache_by_score_id():
    v, nlp = _voice(), FakeNLP()
    a = run(v.line_for_recent(nlp, _play(passed=False, hits=950, sid=5), "osu", "es", "jan"))
    b = run(v.line_for_recent(nlp, _play(passed=False, hits=950, sid=5), "osu", "es", "jan"))
    assert a == b and len(nlp.calls) == 1


@pytest.mark.parametrize("reply", [None, "", "jaja 😂 qué fail", "x" * 200, "una\n\n\nlínea pero ok"])
def test_bad_ai_answer_falls_back(reply):
    v, nlp = _voice(), FakeNLP(reply=reply)
    line = run(v.line_for_recent(nlp, _play(passed=False, hits=950, sid=6), "osu", "es", "jan"))
    if reply and "\n" in reply:
        assert line == "una línea pero ok"  # se aplana a una línea
    else:
        assert line in v._lines["near_miss"]["es"]


def test_error_falls_back():
    v, nlp = _voice(), FakeNLP(raise_exc=True)
    line = run(v.line_for_recent(nlp, _play(passed=False, hits=950, sid=7), "osu", "en", "jan"))
    assert line in v._lines["near_miss"]["en"]


def test_kill_switch(monkeypatch):
    monkeypatch.setenv("OSU_VOICE_ENABLED", "0")
    v, nlp = _voice(), FakeNLP()
    assert run(v.line_for_recent(nlp, _play(passed=False, hits=950, sid=8), "osu", "en", "jan")) is None
    assert run(v.line_for_top(nlp, [_play(sid=9)], "osu", "en", "jan")) is None
    assert nlp.calls == []


def test_top_line_cached_per_top():
    v, nlp = _voice(), FakeNLP("todo DT, qué sorpresa.")
    scores = [_play(sid=i, pp=300 - i) for i in range(1, 6)]
    assert run(v.line_for_top(nlp, scores, "osu", "es", "jan", osu_user_id=7)) == "todo DT, qué sorpresa."
    run(v.line_for_top(nlp, scores, "osu", "es", "jan", osu_user_id=7))
    assert len(nlp.calls) == 1


def test_remember_top_threshold():
    v = _voice()
    v.remember_top(7, "osu", [_play(sid=i, pp=float(100 - i)) for i in range(20)])
    assert v.top_threshold(7, "osu", 10) == 91.0
    assert v.top_info(7, "osu")["top1_id"] == 0


def test_add_line_field():
    import discord

    e = ov.add_line_field(discord.Embed(), "hola")
    assert e.fields[-1].name.endswith("dalet") and "hola" in e.fields[-1].value
    assert len(ov.add_line_field(discord.Embed(), None).fields) == 0


def test_budget_osu_counters_persist():
    b = AiBudget()
    b.record_osu_line(AiScope(server_id=1, user_id=2))
    rows = b.drain_pending()
    kinds = {r[1] for r in rows}
    assert {"osu_server", "osu_user"} <= kinds
    b2 = AiBudget()
    b2.load(b2.day, [(r[1], r[2], r[3], r[4]) for r in rows])
    assert b2.user_osu_lines[2] == 1 and b2.server_osu_lines[1] == 1


def test_quick_line_skips_jev_and_respects_budget(monkeypatch):
    from services.nlp.service import NLPService

    svc = NLPService.__new__(NLPService)
    called = {"jev": 0, "quick": 0}

    async def fake_jev(*a, **k):
        called["jev"] += 1
        return {}

    async def fake_quick(prompt, system, max_tokens=50, timeout=4.0, temperature=0.9):
        called["quick"] += 1
        return "linea"

    svc._classify_with_jev = fake_jev
    svc._quick_line = fake_quick
    set_ai_scope(1, 10, None)
    assert run(svc.generate_reply("p", "c", "u", quick_line=True, system_prompt_override="s")) == "linea"
    assert called == {"jev": 0, "quick": 1}

    monkeypatch.setattr(ai_budget, "check", lambda *a, **k: "server")
    assert run(svc.generate_reply("p", "c", "u", quick_line=True)) is None
    assert called["quick"] == 1
