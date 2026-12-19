"""Hechos del coach (Spec-032, secciones 9.2 y 9.4): lo único que la IA ve, y lo que arma la tarjeta.

Cada hecho lleva un id (F1, F2...), su valor ya redondeado como se muestra, y `claim`: lo único que se
puede afirmar con él. Si `claim` es "none", el número se puede decir pero no sacar conclusiones.
"""

import json
import logging
import os

logger = logging.getLogger("dalet.services.osu_coach")

SUGGESTIONS_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data", "osu_coach_suggestions.json"
)
NOT_MEASURABLE = ["reading", "mental_state", "fatigue_cause", "equipment", "offset", "other_players", "pp", "cheating"]
AIM_TYPES = ("aim_over", "aim_under", "aim_side")
MIN_HISTORY = 3
S1_MIN_MAPS = 5

_suggestions: dict | None = None


def suggestions() -> dict:
    global _suggestions
    if _suggestions is None:
        try:
            with open(SUGGESTIONS_PATH, encoding="utf-8") as f:
                data = json.load(f)
            _suggestions = {k: v for k, v in data.items() if not k.startswith("_") and isinstance(v, dict)}
        except (OSError, ValueError) as e:
            logger.error(f"[Spec-032] no se pudo leer la tabla de sugerencias: {e}", exc_info=e)
            _suggestions = {}
    return _suggestions


def suggestion_text(sid: str, lang: str) -> str:
    entry = suggestions().get(sid) or {}
    return entry.get("es" if str(lang).lower().startswith("es") else "en") or ""


def _r(v, nd=0):
    if v is None:
        return None
    v = round(float(v), nd)
    return int(v) if nd == 0 else v


def miss_type_counts(misses: list) -> dict:
    out: dict[str, int] = {}
    for m in misses or []:
        out[m["type"]] = out.get(m["type"], 0) + 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


# -- historial (sección 8) -----------------------------------------------------------------
def similar_history(history: list[dict], stars: float | None, band: float = 0.75) -> list[dict]:
    """Replays previos de dificultad parecida (±0.75★ tras mods) con UR."""
    if stars is None:
        return []
    return [
        h
        for h in history or []
        if h.get("stars") is not None and h.get("ur_real") is not None and abs(float(h["stars"]) - stars) <= band
    ]


def history_compare(ev: dict, history: list[dict]) -> dict | None:
    """Dónde cae el UR de este replay entre tus replays parecidos (mín. 3 previos). None si no hay base."""
    ur = ((ev.get("metrics") or {}).get("timing") or {}).get("ur")
    if ur is None or ev.get("level") == "global":
        return None
    prev = similar_history(history, ev.get("stars"))
    if len(prev) < MIN_HISTORY:
        return {"enough": False, "previous": len(prev)}
    urs = sorted(float(h["ur_real"]) for h in prev)
    rank = 1 + sum(1 for u in urs if u < ur)
    total = len(urs) + 1
    claim = "best" if rank == 1 else "worst" if rank == total else "near_best" if rank == 2 else "none"
    return {
        "enough": True,
        "previous": len(prev),
        "rank": rank,
        "total": total,
        "claim": claim,
        "best_prev": _r(urs[0]),
        "median_prev": _r(urs[len(urs) // 2]),
    }


# -- fortalezas (sección 10) ---------------------------------------------------------------
def strengths(ev: dict, hist: dict | None) -> list[dict]:
    """1-2 cosas que hiciste bien, con las mismas reglas de confianza que los fallos."""
    m = ev.get("metrics") or {}
    out = []
    st = m.get("timing")
    if st and st["n"] >= 50 and -3 <= st["ci95"][0] <= 0 <= st["ci95"][1] <= 3:
        out.append({"code": "no_bias", "lo": _r(st["ci95"][0], 1), "hi": _r(st["ci95"][1], 1)})
    if hist and hist.get("enough") and hist.get("claim") in ("best", "near_best"):
        out.append({"code": "history_best", "rank": hist["rank"], "total": hist["total"]})
    thirds = m.get("thirds") or []
    if (
        len(thirds) == 3
        and min(t["hits"] for t in (thirds[0], thirds[2])) >= 20
        and m.get("end_claim") in ("none", "better_at_end")
    ):
        if thirds[2]["ur"] is not None and thirds[0]["ur"] is not None and thirds[2]["ur"] <= thirds[0]["ur"]:
            out.append({"code": "steady", "first": _r(thirds[0]["ur"]), "last": _r(thirds[2]["ur"])})
    if ev.get("level") == "full":
        if (ev.get("counts") or {}).get("miss") == 0:
            out.append({"code": "no_miss"})
        for name, claim in (m.get("pattern_claims") or {}).items():
            if claim == "worse_in_b":
                g = m["patterns"][name]
                out.append(
                    {
                        "code": f"solid_{name}",
                        "rate": _r(100 * g["error_rate"]),
                        "rest": _r(100 * m["patterns"]["rest"]["error_rate"]),
                    }
                )
    keys = m.get("keys") or {}
    if keys.get("alternation") is not None and keys.get("fast_pairs", 0) >= 40 and keys["alternation"] >= 0.85:
        out.append({"code": "alternation", "pct": _r(100 * keys["alternation"])})
    return out[:2]


# -- sugerencias (9.4) -----------------------------------------------------------------------
def allowed_suggestions(ev: dict, history: list[dict] | None = None) -> list[str]:
    m = ev.get("metrics") or {}
    out = []
    bias = m.get("bias")
    if bias in ("early", "late"):
        same = {h.get("beatmap_md5") for h in history or [] if h.get("bias") == bias}
        same.add(ev.get("beatmap_md5"))
        if len(same) >= S1_MIN_MAPS:
            out.append("S1")
    if ev.get("level") == "full":
        counts = miss_type_counts(m.get("misses"))
        aim = sum(counts.get(k, 0) for k in AIM_TYPES)
        if counts.get("aim_over", 0) >= 4 and aim and counts["aim_over"] / aim >= 0.6:
            out.append("S2")
        alt = (m.get("stream_alternation") or {}).get("ratio")
        if (m.get("pattern_claims") or {}).get("stream") == "worse_in_a" and alt is not None and alt < 0.5:
            out.append("S3")
        if counts.get("notelock", 0) >= 2:
            out.append("S4")
    if m.get("end_claim") == "worse_at_end":
        out.append("S5")
    return [s for s in out if s in suggestions()]


# -- hechos para la IA ---------------------------------------------------------------------
def build(ev: dict, hist: dict | None = None, history: list[dict] | None = None) -> dict:
    """El JSON corto de la sección 9.2. Solo números ya redondeados como se muestran en la tarjeta."""
    m = ev.get("metrics") or {}
    facts = []

    def add(kind, **kw):
        facts.append({"id": f"F{len(facts) + 1}", "kind": kind, **kw})

    c = ev.get("counts") or {}
    add(
        "result",
        source="replay_header",
        accuracy=_r(ev.get("accuracy"), 2),
        misses=c.get("miss"),
        count_100=c.get("100"),
        count_50=c.get("50"),
        combo=ev.get("max_combo"),
        map_combo=ev.get("map_combo"),
        claim="none",
    )
    st = m.get("timing")
    if st:
        add("ur", value=_r(st["ur"]), unit="ur_real", n=st["n"], claim="none")
        add(
            "mean_error",
            value=_r(st["mean"], 1),
            ci95=[_r(st["ci95"][0], 1), _r(st["ci95"][1], 1)],
            unit="ms",
            claim=m.get("bias", "none"),
        )
    thirds = m.get("thirds") or []
    if len(thirds) == 3 and all(t["ur"] is not None for t in thirds) and min(t["hits"] for t in thirds) >= 20:
        add("ur_by_third", value=[_r(t["ur"]) for t in thirds], claim=m.get("end_claim", "none"))
    peak = m.get("peak")
    if peak and peak["peak"]["ur"] is not None and peak["calm"]["ur"] is not None:
        if (
            ev.get("level") == "full"
            and peak["peak"].get("error_rate") is not None
            and peak["calm"].get("error_rate") is not None
        ):
            add(
                "hard_vs_easy_parts",
                metric="error_rate_pct",
                hard=_r(100 * peak["peak"]["error_rate"]),
                easy=_r(100 * peak["calm"]["error_rate"]),
                claim=peak["claim"],
            )
        else:
            add(
                "hard_vs_easy_parts",
                metric="ur_real",
                hard=_r(peak["peak"]["ur"]),
                easy=_r(peak["calm"]["ur"]),
                claim=peak["claim"],
            )
    keys = m.get("keys") or {}
    if keys.get("alternation") is not None and keys.get("fast_pairs", 0) >= 20:
        add("key_alternation", value_pct=_r(100 * keys["alternation"]), switch_bpm=keys.get("switch_bpm"), claim="none")
    life = m.get("life") or {}
    if life.get("available") and life.get("drops"):
        d = max(life["drops"], key=lambda x: x["from"] - x["to"])
        add("life_drop", at=_short(d["t"]), from_pct=_r(100 * d["from"]), to_pct=_r(100 * d["to"]), claim="none")
    if ev.get("level") == "full":
        counts = miss_type_counts(m.get("misses"))
        if counts:
            add("misses_by_type", value=counts, total=sum(counts.values()), claim="none")
        for name, claim in (m.get("pattern_claims") or {}).items():
            g, rest = m["patterns"][name], m["patterns"]["rest"]
            if g.get("error_rate") is None or rest.get("error_rate") is None:
                continue
            add(
                "pattern_compare",
                a=name,
                b="rest",
                metric="error_rate_pct",
                a_value=_r(100 * g["error_rate"]),
                b_value=_r(100 * rest["error_rate"]),
                claim=claim,
            )
        aim = m.get("aim") or {}
        if aim.get("jumps", 0) >= 15:
            add("jump_aim", jumps=aim["jumps"], claim=aim.get("claim", "none"))
    if hist and hist.get("enough"):
        add("history", metric="ur_real", rank=f"{hist['rank']}/{hist['total']}", claim=hist["claim"])
    return {
        "level": ev.get("level"),
        "map": {
            "title": ev.get("title"),
            "version": ev.get("version"),
            "stars": ev.get("stars"),
            "mods": ev.get("mods") or [],
            "clock_rate": ev.get("rate"),
        },
        "facts": facts,
        "allowed_suggestions": allowed_suggestions(ev, history),
        "not_measurable": NOT_MEASURABLE,
    }


def _short(ms: float) -> str:
    from services.osu_coach.metrics import short_time

    return short_time(ms)
