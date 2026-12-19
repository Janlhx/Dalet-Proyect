"""Spec-032 (sección 13): logros de osu! que Dalet colecciona."""

import asyncio
import json
import re
import sqlite3

import pytest

from database.repositories.osu_achievement_repository import OsuAchievementRepository
from database.repositories.osu_milestone_repository import OsuMilestoneRepository
from services import osu_achievements as oa
from ui.locales import t


def run(coro):
    return asyncio.run(coro)


class _FakeDB:
    def __init__(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.execute("CREATE TABLE OsuAccounts (UserID INTEGER PRIMARY KEY, OsuUsername TEXT)")

    async def execute(self, query, *args):
        cur = self.conn.execute(query, args)
        self.conn.commit()
        return cur

    async def fetch_all(self, query, *args):
        return self.conn.execute(query, args).fetchall()


def _repos():
    db = _FakeDB()
    r = OsuAchievementRepository()
    r.execute, r.fetch_all = db.execute, db.fetch_all
    m = OsuMilestoneRepository()
    m.execute, m.fetch_all = db.execute, db.fetch_all
    return r, m, db


def _play(
    passed=True,
    pp=150.0,
    sid=1,
    misses=0,
    combo=1000,
    map_combo=1000,
    stars=5.5,
    mods=("HD",),
    official_sr=None,
    ended="2025-03-01T10:00:00Z",
    hits=None,
    total=1000,
    perfect=None,
):
    p = {
        "id": sid,
        "passed": passed,
        "rank": "S" if passed else "F",
        "pp": pp if passed else None,
        "max_combo": combo,
        "mods": [{"acronym": m} for m in mods],
        "ended_at": ended,
        "statistics": {"count_300": hits if hits is not None else total - misses, "count_miss": misses},
        "beatmap": {
            "id": 77,
            "difficulty_rating": stars,
            "max_combo": map_combo,
            "count_circles": total,
            "version": "X",
        },
        "beatmapset": {"artist": "A", "title": "B"},
    }
    if official_sr is not None:
        p["official_sr"] = official_sr
    if perfect is not None:
        p["perfect"] = perfect
    return p


def _codes(hits):
    return sorted(h["code"] for h in hits)


# -- catálogo ---------------------------------------------------------------------
EMOJI = re.compile("[\U0001f300-\U0001faff☀-⛿✀-➿]")
ALLOWED_GLYPHS = re.compile("[★✦✓✕▸▫│]")  # glifos de ui/atoms.py


def test_catalog_is_valid_and_localized():
    cat = oa.load_catalog()
    codes = [a["code"] for a in cat["achievements"]]
    assert len(codes) == len(set(codes)) >= 20
    for a in cat["achievements"]:
        assert a["category"] in cat["categories"]
        assert a["source"] in ("api", "replay", "usage")
        for lang in ("es", "en"):
            for part in ("name", "desc"):
                key = f"ach.{a['code']}.{part}"
                text = t(key, lang)
                assert text and text != key, key
                assert not EMOJI.search(ALLOWED_GLYPHS.sub("", text)), key
    assert t("ach.card_line", "es", names="Casi") == "Logro: Casi"
    assert t("ach.card_line", "en", names="Almost") == "Achievement: Almost"


def test_coach_achievements_are_active_with_coach():
    """Spec-032 fase 1: con /coach, los logros del coach se pueden desbloquear y su categoría se ve."""
    active = {a["code"] for a in oa.active_achievements()}
    all_codes = {a["code"] for a in oa.load_catalog()["achievements"]}
    coach = {c for c in all_codes if c.startswith("coach_")}
    assert coach and coach <= active
    assert {a["code"] for a in oa.coach_achievements()} == coach


# -- reglas puras -------------------------------------------------------------------
def test_stats_rules():
    assert _codes(oa.evaluate_stats({"pp": 2500, "global_rank": 85000})) == ["pp_1k", "pp_2k", "rank_100k"]
    assert _codes(oa.evaluate_stats({"pp": 999.9, "global_rank": 100000})) == []
    assert _codes(oa.evaluate_stats({"pp": 12000, "global_rank": 950})) == [
        "pp_10k",
        "pp_1k",
        "pp_2k",
        "pp_5k",
        "rank_100k",
        "rank_10k",
        "rank_1k",
    ]
    assert oa.evaluate_stats({"pp": 0, "global_rank": None}) == []


def test_fc_rules():
    # combo == combo máximo del mapa, 0 misses, HD no cambia estrellas
    assert "fc_5star" in _codes(oa.evaluate_play(_play(stars=5.5)))
    # un miss: no es FC
    assert "fc_5star" not in _codes(oa.evaluate_play(_play(misses=1)))
    # slider break (combo menor) sin bandera perfect: no es FC
    assert "fc_5star" not in _codes(oa.evaluate_play(_play(combo=900)))
    # bandera perfect de la API aunque el mapa no traiga combo máximo
    assert "fc_5star" in _codes(oa.evaluate_play(_play(map_combo=0, combo=500, perfect=True)))
    # DT cambia las estrellas: sin SR oficial con mods no se da (mejor no dar que dar mal)
    assert not [c for c in _codes(oa.evaluate_play(_play(stars=4.5, mods=("DT",)))) if c.startswith("fc_")]
    # con SR oficial (con mods) sí, y cuenta las estrellas CON mods
    codes = _codes(oa.evaluate_play(_play(stars=4.5, mods=("HD", "DT"), official_sr=6.3)))
    assert "fc_5star" in codes and "fc_6star" in codes and "fc_7star" not in codes
    hit = next(h for h in oa.evaluate_play(_play(official_sr=6.3, mods=("DT",))) if h["code"] == "fc_6star")
    assert hit["value"] == 6.3 and hit["evidence"]["score_id"] == 1 and hit["evidence"]["mods"] == "DT"


def test_play_pp_rules_and_score_date():
    hits = oa.evaluate_play(_play(pp=210.4, ended="2024-07-09T22:10:00Z"))
    assert {"top_100pp", "top_200pp"} <= set(_codes(hits)) and "top_300pp" not in _codes(hits)
    assert all(h["unlocked_at"] == "2024-07-09 22:10:00" for h in hits)  # fecha del puntaje
    assert not [c for c in _codes(oa.evaluate_play(_play(passed=False, pp=400))) if c.startswith("top_")]


def test_hidden_rules():
    assert "wysi" in _codes(oa.evaluate_play(_play(combo=727, map_combo=1000)))
    fail = _play(passed=False, hits=995, total=1000, stars=4.0)
    assert "last_note" in _codes(oa.evaluate_play(fail))
    assert "last_note" not in _codes(oa.evaluate_play(_play(passed=False, hits=900, total=1000)))
    assert _codes(oa.evaluate_meta(10)) == ["collector"] and oa.evaluate_meta(9) == []


# -- servicio con BD -------------------------------------------------------------------
class _OsuRepo:
    def __init__(self, linked="jan"):
        self.linked = linked

    async def get_linked_username(self, uid, server="bancho"):
        return self.linked


@pytest.fixture
def svc(monkeypatch):
    r, m, db = _repos()
    s = oa.OsuAchievementService(repo=r, milestone_repo=m)
    allowed = {"value": True}

    async def can_store(uid, sid):
        return allowed["value"]

    from services.privacy_service import privacy

    monkeypatch.setattr(privacy, "can_store", can_store)
    s._allowed_flag, s._db = allowed, db
    return s


def test_only_own_bancho_account(svc):
    play = _play(pp=150)
    assert run(svc.observe_play(_OsuRepo("jan"), 1, 5, "otra_persona", "bancho", "osu", play, {})) == []
    assert run(svc.observe_play(_OsuRepo("jan"), 1, 5, "jan", "akatsuki", "osu", play, {})) == []
    assert "top_100pp" in run(svc.observe_play(_OsuRepo("jan"), 1, 5, "JAN", "bancho", "osu", play, {}))


def test_privacy_blocks(svc):
    svc._allowed_flag["value"] = False
    assert run(svc.observe_play(_OsuRepo("jan"), 1, 5, "jan", "bancho", "osu", _play(pp=150), {})) == []
    assert run(svc.backfill(object(), None, 1, 5, "osu", 123)) == []


def test_unlock_once_and_milestone_once(svc):
    user = {"statistics": {"pp": 1500, "global_rank": 120000}}
    first = run(svc.observe_play(_OsuRepo(), 1, 5, "jan", "bancho", "osu", _play(pp=150, sid=9), user))
    assert set(first) == {"top_100pp", "fc_5star", "pp_1k"}
    again = run(svc.observe_play(_OsuRepo(), 1, 5, "jan", "bancho", "osu", _play(pp=180, sid=10), user))
    assert again == []
    rows = svc._db.conn.execute("SELECT Kind, ScoreID FROM OsuMilestones WHERE UserID = 1").fetchall()
    assert rows and all(k == "achievement" for k, _ in rows)
    # Spec-029: como mucho un hito por tipo y día, así que tres logros a la vez dejan un solo hito
    assert len(rows) == 1
    row = run(svc.repo.list_for_user(1, "osu"))[0]
    assert row["source"] == "api" and row["evidence"]


def test_almost_counter_dedupes_scores(svc):
    def fail(sid):
        return _play(passed=False, sid=sid, hits=960, total=1000, stars=4.5)

    for sid in (1, 1, 1, 2, 3, 4):  # el mismo fail visto varias veces cuenta una vez
        assert "almost" not in run(svc.observe_play(_OsuRepo(), 1, 5, "jan", "bancho", "osu", fail(sid), {}))
    assert "almost" in run(svc.observe_play(_OsuRepo(), 1, 5, "jan", "bancho", "osu", fail(5), {}))
    # en mapas fáciles o lejos del final no suma
    easy = _play(passed=False, sid=50, hits=990, total=1000, stars=3.0)
    assert oa.counts_as_near_fail(easy, oa.near_fail_rule()["rule"]) is False


def test_top_uses_earliest_qualifying_play(svc):
    scores = [
        _play(pp=320, sid=1, ended="2025-06-01T00:00:00Z"),
        _play(pp=250, sid=2, ended="2024-01-01T00:00:00Z"),
    ]
    run(svc.observe_top(_OsuRepo(), 1, 5, "jan", "bancho", "osu", scores, {}))
    rows = {r["code"]: r for r in run(svc.repo.list_for_user(1, "osu"))}
    assert rows["top_100pp"]["unlocked_at"].startswith("2024-01-01")
    assert rows["top_300pp"]["unlocked_at"].startswith("2025-06-01")


class _OsuService:
    def __init__(self, scores):
        self.scores, self.calls, self.attr_calls = scores, 0, 0

    async def get_user_best_scores(self, uid, mode, limit=100):
        self.calls += 1
        return self.scores

    async def get_beatmap_attributes(self, bid, ruleset_id=0, mods=None):
        self.attr_calls += 1
        return {"star_rating": 6.4}


class _Analytics:
    async def get_osu_progress(self, uid, mode="osu", limit=30):
        return [  # más nuevo primero, como el repositorio real
            {"recorded_at": "2025-05-01 00:00:00", "pp": 2100, "global_rank": 90000},
            {"recorded_at": "2025-02-01 00:00:00", "pp": 1200, "global_rank": 150000},
        ]


def test_retro_backfill_once_with_real_dates(svc):
    osu = _OsuService(
        [
            _play(pp=120, sid=1, ended="2023-05-05T05:05:05Z"),
            _play(pp=90, sid=2, stars=4.0, mods=("DT",), ended="2023-09-09T00:00:00Z"),  # FC con DT sin SR oficial
        ]
    )
    codes = run(svc.backfill(osu, _Analytics(), 1, 5, "osu", 123))
    assert {"top_100pp", "fc_5star", "fc_6star", "pp_1k", "pp_2k", "rank_100k"} <= set(codes)
    rows = {r["code"]: r for r in run(svc.repo.list_for_user(1, "osu"))}
    assert all(r["source"] == "retro" for r in rows.values())
    assert rows["top_100pp"]["unlocked_at"] == "2023-05-05 05:05:05"
    assert rows["pp_1k"]["unlocked_at"].startswith("2025-02-01")
    assert rows["pp_2k"]["unlocked_at"].startswith("2025-05-01")
    assert osu.calls == 1 and osu.attr_calls == 1
    # retroactivo no crea hitos de Spec-029 (no son recientes)
    has_table = svc._db.conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'OsuMilestones'").fetchone()
    assert not has_table or svc._db.conn.execute("SELECT COUNT(*) FROM OsuMilestones").fetchone()[0] == 0
    # y no se repite
    assert run(svc.backfill(osu, _Analytics(), 1, 5, "osu", 123)) == [] and osu.calls == 1


def test_rarity_and_summary(svc):
    for uid in (1, 2, 3, 4):
        svc._db.conn.execute("INSERT INTO OsuAccounts (UserID, OsuUsername) VALUES (?, 'x')", (uid,))
    run(svc.repo.unlock(1, "osu", "pp_1k", 1000, {}, "api", 5, "2025-01-01 00:00:00"))
    run(svc.repo.unlock(2, "osu", "pp_1k", 1000, {}, "api", 5, "2025-01-02 00:00:00"))
    summary = run(svc.summary(1, "osu"))
    from services.dalet_usage import usage_achievements

    assert summary["count"] == 1 and summary["total"] == len(oa.active_achievements()) + len(usage_achievements())
    assert summary["rarity"]["pp_1k"] == 50.0
    run(svc.repo.unlock(3, "osu", "pp_1k", 1000, {}, "api", 5, "2025-01-02 00:00:00"))
    assert run(svc.rarity("osu"))["pp_1k"] == 50.0  # cacheado 1 h


def test_forget_user_deletes_achievements(monkeypatch, svc):
    import database.repositories.osu_achievement_repository as mod
    from services.privacy_service import PrivacyService

    run(svc.repo.unlock(1, "osu", "pp_1k", 1000, {}, "api", 5, "2025-01-01 00:00:00"))
    run(svc.repo.set_state(1, "osu", "retro_done", "x"))
    monkeypatch.setattr(mod, "osu_achievements", svc.repo)
    p = PrivacyService()

    async def noop(*a, **k):
        return None

    p.execute = noop
    run(p.forget_user(1))
    assert run(svc.repo.count_for_user(1)) == 0
    assert run(svc.repo.get_state(1, "osu", "retro_done")) is None


# -- presentación ------------------------------------------------------------------------
def _page_text(pages, key):
    return json.dumps(dict(pages)[key].to_dict(), ensure_ascii=False)


def test_pages_hidden_and_coach_privacy():
    from handlers.modules.osu_achievements_view import add_unlocked_field, build_achievement_pages

    cat = oa.load_catalog()
    visible = [a for a in cat["achievements"] if a["code"] in ("pp_1k", "wysi", "coach_metronome")]
    summary = {
        "unlocked": {
            "pp_1k": {"code": "pp_1k", "value": 1234, "unlocked_at": "2025-01-01 00:00:00", "source": "api"},
            "coach_metronome": {"code": "coach_metronome", "value": 87, "unlocked_at": "2025-02-01 00:00:00"},
        },
        "visible": visible,
        "total": 3,
        "count": 2,
        "latest": {"code": "coach_metronome", "unlocked_at": "2025-02-01 00:00:00"},
        "rarity": {"pp_1k": 12.5},
    }
    other = build_achievement_pages("jan", "osu!", summary, "es", viewer_is_owner=False)
    assert "2 / 3 logros" in _page_text(other, "summary")
    assert "???" in _page_text(other, "dalet")
    assert "1,234pp" in _page_text(other, "progress") and "12.5%" in _page_text(other, "progress")
    assert "UR 87" not in _page_text(other, "coach")  # números del coach ajenos: solo el nombre
    mine = build_achievement_pages("jan", "osu!", summary, "es", viewer_is_owner=True)
    assert "`UR 87`" in _page_text(mine, "coach")
    import discord

    card = add_unlocked_field(discord.Embed(), ["fc_6star"], "es")
    assert card.fields[-1].value.endswith("Logro: Primer FC de 6★")


def test_summary_page_counts_order_and_rarest():
    from handlers.modules.osu_achievements_view import build_achievement_pages
    from services.dalet_usage import usage_achievements

    cat = oa.load_catalog()
    visible = oa.active_achievements(cat) + usage_achievements(cat)  # como summary()
    usage_code = usage_achievements(cat)[0]["code"]
    summary = {
        "unlocked": {
            "pp_1k": {"code": "pp_1k", "value": 1200, "unlocked_at": "2025-01-01 00:00:00"},
            "pp_2k": {"code": "pp_2k", "value": 2100, "unlocked_at": "2025-03-01 00:00:00"},
            usage_code: {"code": usage_code, "value": 1, "unlocked_at": "2025-02-01 00:00:00"},
        },
        "visible": visible,
        "total": len(visible),
        "count": 3,
        "latest": {"code": "pp_2k", "unlocked_at": "2025-03-01 00:00:00"},
        "rarity": {"pp_1k": 40.0, "pp_2k": 3.5, usage_code: 80.0},
    }
    pages = build_achievement_pages("jan", "osu!", summary, "en", viewer_is_owner=True)
    keys = [k for k, _ in pages]
    assert keys == ["summary", "progress", "plays", "dalet_use", "coach", "dalet"]  # Spec-032 fase 1: Coach visible
    n_progress = sum(1 for a in visible if a["category"] == "progress")
    text = _page_text(pages, "summary")
    assert f"Progress │ `2/{n_progress}`" in text
    assert "Rarest you have: **2,000 total pp** · 3.5% of linked players" in text
    assert dict(pages)["plays"].footer.text.startswith(f"Page 3/{len(pages)}")
    # Secretos sin desbloquear: ???, nunca el nombre
    secrets = _page_text(pages, "dalet")
    assert "???" in secrets and oa.name("wysi", "en") not in secrets


def _rarest_summary(unlocked_codes, rarity, population=None):
    from services.dalet_usage import usage_achievements

    cat = oa.load_catalog()
    visible = oa.active_achievements(cat) + usage_achievements(cat)
    unlocked = {
        c: {"code": c, "value": 1, "unlocked_at": f"2025-01-0{i + 1} 00:00:00"} for i, c in enumerate(unlocked_codes)
    }
    out = {
        "unlocked": unlocked,
        "visible": visible,
        "total": len(visible),
        "count": len(unlocked),
        "latest": unlocked[unlocked_codes[-1]],
        "rarity": rarity,
    }
    if population is not None:
        out["rarity_population"] = population
    return out


def test_pick_hardest_tiers_and_catalog_order():
    by = oa.by_code()
    # misma cadena: gana el escalón más alto, sin importar el orden de entrada
    assert oa.pick_hardest([by["pp_5k"], by["pp_1k"], by["pp_2k"]])["code"] == "pp_5k"
    assert oa.pick_hardest([by["rank_1k"], by["rank_100k"]])["code"] == "rank_1k"
    assert oa.pick_hardest([by["streak_chat"], by["regular"], by["veteran"]])["code"] == "veteran"
    # cadenas distintas: el que va más tarde en el catálogo
    assert oa.pick_hardest([by["fc_7star"], by["pp_1k"]])["code"] == "fc_7star"
    assert oa.pick_hardest([]) is None


def test_rarest_tie_break_prefers_harder_tier():
    from handlers.modules.osu_achievements_view import build_achievement_pages

    # Todos al 100%: antes salía "1,000 total pp"; ahora gana el escalón más alto de la cadena.
    summary = _rarest_summary(
        ["pp_1k", "pp_5k", "pp_2k"], {"pp_1k": 100.0, "pp_2k": 100.0, "pp_5k": 100.0}, {"api": 25, "usage": 25}
    )
    text = _page_text(build_achievement_pages("jan", "osu!", summary, "en", viewer_is_owner=True), "summary")
    assert "Rarest you have: **5,000 total pp** · 100% of linked players" in text
    # cadenas distintas empatadas: top 10,000 (le gana a top 100,000 en su cadena) va después de los pp
    summary = _rarest_summary(
        ["pp_5k", "rank_100k", "rank_10k"], {"pp_5k": 50.0, "rank_100k": 50.0, "rank_10k": 50.0}, {"api": 25}
    )
    text = _page_text(build_achievement_pages("jan", "osu!", summary, "en", viewer_is_owner=True), "summary")
    assert f"Rarest you have: **{oa.name('rank_10k', 'en')}**" in text
    # un % más bajo sigue mandando aunque sea un escalón menor
    summary = _rarest_summary(["pp_1k", "pp_5k"], {"pp_1k": 4.0, "pp_5k": 20.0}, {"api": 25})
    text = _page_text(build_achievement_pages("jan", "osu!", summary, "en", viewer_is_owner=True), "summary")
    assert "Rarest you have: **1,000 total pp** · 4% of linked players" in text


def test_usage_achievements_never_count_as_hardest(monkeypatch):
    from handlers.modules.osu_achievements_view import build_achievement_pages

    by = oa.by_code()
    osu_codes = ["linked", "pp_5k", "rank_100k", "top_300pp"]
    picked = oa.pick_hardest([by[c] for c in osu_codes])
    assert picked["category"] != "dalet_use" and picked["code"] == "top_300pp"
    # pocos vinculados: "El más difícil", nunca "Cuenta vinculada"
    monkeypatch.setattr(oa, "ACH_RARITY_MIN_POPULATION", 10)
    summary = _rarest_summary(osu_codes, {c: 100.0 for c in osu_codes}, {"api": 3, "usage": 3})
    text = _page_text(build_achievement_pages("jan", "osu!", summary, "en", viewer_is_owner=True), "summary")
    assert f"Hardest you have: **{oa.name('top_300pp', 'en')}**" in text
    assert oa.name("linked", "en") not in text.split("Hardest you have")[1]
    # con base suficiente, aunque el de uso tenga el % más bajo, gana el de osu! más raro
    summary = _rarest_summary(
        osu_codes, {"linked": 1.0, "pp_5k": 30.0, "rank_100k": 20.0, "top_300pp": 50.0}, {"api": 25, "usage": 25}
    )
    text = _page_text(build_achievement_pages("jan", "osu!", summary, "en", viewer_is_owner=True), "summary")
    assert f"Rarest you have: **{oa.name('rank_100k', 'en')}** · 20% of linked players" in text


def test_only_usage_achievements_pick_one_of_those(monkeypatch):
    from handlers.modules.osu_achievements_view import build_achievement_pages

    by = oa.by_code()
    assert oa.pick_hardest([by["linked"], by["regular"], by["veteran"]])["code"] == "veteran"
    monkeypatch.setattr(oa, "ACH_RARITY_MIN_POPULATION", 10)
    summary = _rarest_summary(["linked", "use_recent"], {"linked": 100.0, "use_recent": 100.0}, {"usage": 3})
    text = _page_text(build_achievement_pages("jan", "osu!", summary, "en", viewer_is_owner=True), "summary")
    assert "Hardest you have: **" in text
    hardest = text.split("Hardest you have: **")[1].split("**")[0]
    assert hardest in (oa.name("linked", "en"), oa.name("use_recent", "en"))


def test_pick_hardest_secrets_above_osu():
    by = oa.by_code()
    assert oa.pick_hardest([by["pp_10k"], by["wysi"], by["linked"]])["code"] == "wysi"


def test_rarest_minimum_population_hides_percentages(monkeypatch):
    from handlers.modules.osu_achievements_view import build_achievement_pages

    monkeypatch.setattr(oa, "ACH_RARITY_MIN_POPULATION", 10)
    summary = _rarest_summary(["pp_1k", "pp_5k"], {"pp_1k": 100.0, "pp_5k": 100.0}, {"api": 3, "usage": 3})
    for lang, label in (("en", "Hardest you have"), ("es", "El más difícil que tienes")):
        pages = build_achievement_pages("jan", "osu!", summary, lang, viewer_is_owner=True)
        text = _page_text(pages, "summary")
        assert f"{label}: **{oa.name('pp_5k', lang)}**" in text
        assert "100%" not in text and "100%" not in _page_text(pages, "progress")
    # osu! sin base suficiente pero "Con Dalet" sí: el % de uso se ve en su página, pero el resumen sigue
    # mostrando el logro de osu! (los de uso nunca cuentan como el más raro/difícil si hay otros)
    summary = _rarest_summary(["pp_5k", "use_recent"], {"pp_5k": 100.0, "use_recent": 40.0}, {"api": 3, "usage": 50})
    pages = build_achievement_pages("jan", "osu!", summary, "en", viewer_is_owner=True)
    assert "Hardest you have: **5,000 total pp**" in _page_text(pages, "summary")
    assert "40% of Dalet users" in _page_text(pages, "dalet_use")
    assert "% of linked players" not in _page_text(pages, "progress")
    # el umbral es configurable
    monkeypatch.setattr(oa, "ACH_RARITY_MIN_POPULATION", 3)
    pages = build_achievement_pages("jan", "osu!", summary, "en", viewer_is_owner=True)
    assert "100% of linked players" in _page_text(pages, "progress")


def test_summary_reports_rarity_population(svc):
    for uid in (1, 2, 3, 4):
        svc._db.conn.execute("INSERT INTO OsuAccounts (UserID, OsuUsername) VALUES (?, 'x')", (uid,))
    run(svc.repo.unlock(1, "osu", "pp_1k", 1000, {}, "api", 5, "2025-01-01 00:00:00"))
    assert run(svc.summary(1, "osu"))["rarity_population"]["api"] == 4


def test_category_args():
    from handlers.modules.osu_achievements_view import achievement_args, parse_category

    assert parse_category("Jugadas") == "plays" and parse_category("secretos") == "dalet"
    assert parse_category("dalet") == "dalet_use" and parse_category("mania") is None
    assert achievement_args(("plays",)) == ("osu", "plays")
    assert achievement_args(("mania", "secrets")) == ("mania", "dalet")
    assert achievement_args(()) == ("osu", None)


def _view_summary():
    cat = oa.load_catalog()
    visible = oa.active_achievements(cat)
    return {"unlocked": {}, "visible": visible, "total": len(visible), "count": 0, "latest": None, "rarity": {}}


@pytest.mark.asyncio
async def test_view_navigation_and_invoker_only():
    from unittest.mock import AsyncMock, MagicMock

    from handlers.modules.osu_achievements_view import AchievementsView, build_achievement_pages

    pages = build_achievement_pages("jan", "osu!", _view_summary(), "es", viewer_is_owner=True)
    view = AchievementsView(pages, owner_id=1, lang="es", start="plays")
    assert view.embed is dict(pages)["plays"] and not view.prev_button.disabled
    assert [o.label for o in view.select.options][:3] == ["Resumen", "Progreso", "Jugadas"]

    stranger = MagicMock()
    stranger.user.id = 2
    stranger.response.send_message = AsyncMock()
    assert await view.interaction_check(stranger) is False
    assert stranger.response.send_message.await_args.kwargs["ephemeral"] is True

    me = MagicMock()
    me.user.id = 1
    me.response.edit_message = AsyncMock()
    assert await view.interaction_check(me) is True
    await view.go_to(me, len(pages) - 1)
    assert view.next_button.disabled and view.embed is pages[-1][1]
    await view.go_to(me, 0)
    assert view.prev_button.disabled and me.response.edit_message.await_count == 2

    view.message = MagicMock(edit=AsyncMock(side_effect=Exception("gone")))
    await view.on_timeout()  # el error al editar se ignora
    assert all(item.disabled for item in view.children)


# -- paridad y cooldown -----------------------------------------------------------------------
def test_cooldown_bucket_shared():
    from services.cooldowns import BUCKET_SECONDS, PREFIX_COMMAND_BUCKETS, SLASH_COMMAND_BUCKETS

    assert PREFIX_COMMAND_BUCKETS["achievements"] == SLASH_COMMAND_BUCKETS["achievements"] == "osu_achievements"
    assert BUCKET_SECONDS["osu_achievements"] > 0


@pytest.mark.asyncio
async def test_slash_prefix_parity():
    from unittest.mock import MagicMock

    import discord
    from discord.ext import commands

    bot = commands.Bot(command_prefix=["d."], intents=discord.Intents.default())
    for attr in (
        "user_repo",
        "osu_repo",
        "admin_repo",
        "analytics_repo",
        "osu_service",
        "nlp_service",
        "memory_service",
    ):
        setattr(bot, attr, MagicMock())
    await bot.load_extension("handlers.dalet_slash_commands")
    await bot.load_extension("handlers.dalet_osucommands")
    assert "achievements" in {c.name for c in bot.tree.get_commands()}
    cmd = bot.get_command("achievements")
    assert cmd is not None and bot.get_command("logros") is cmd and bot.get_command("ach") is cmd
    slash = next(c for c in bot.tree.get_commands() if c.name == "achievements")
    slash_cats = {ch.value for p in slash.parameters if p.name == "category" for ch in p.choices}
    from handlers.modules.osu_achievements_view import CATEGORY_ALIASES

    assert slash_cats and slash_cats <= set(CATEGORY_ALIASES.values())  # d.ach acepta las mismas páginas
