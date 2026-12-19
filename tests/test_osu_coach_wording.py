"""Spec-032: "sin sesgo" solo cuando el IC95 incluye el 0; caídas de vida en orden; nada de causas."""

from handlers.modules import osu_coach_view as view
from services.osu_coach import facts, metrics


def _ev(mean, lo, hi, n=652):
    st = {"n": n, "mean": mean, "sd": 12.4, "ur": 124.0, "ci95": (lo, hi)}
    return {"level": "timing", "rate": 1.0, "metrics": {"timing": st, "bias": metrics.bias_claim(st)}}


def test_no_bias_strength_only_when_ci_includes_zero():
    codes = [s["code"] for s in facts.strengths(_ev(-1.4, -2.4, -0.5), None)]
    assert "no_bias" not in codes
    codes = [s["code"] for s in facts.strengths(_ev(0.4, -0.5, 1.4), None)]
    assert "no_bias" in codes


def test_tiny_bias_line_when_ci_excludes_zero():
    lines = view._timing_lines(_ev(-1.4, -2.4, -0.5), "en")
    joined = "\n".join(lines)
    assert "tiny bias" in joined and "early" in joined and "no clear" not in joined
    joined = "\n".join(view._timing_lines(_ev(1.6, 0.4, 2.8), "es"))
    assert "sesgo mínimo" in joined and "tarde" in joined
    joined = "\n".join(view._timing_lines(_ev(0.4, -0.5, 1.4), "en"))
    assert "no clear" in joined


def test_life_drop_fact_uses_the_biggest_drop():
    ev = {
        "level": "timing",
        "rate": 1.0,
        "counts": {},
        "metrics": {
            "life": {
                "available": True,
                "min": 0.14,
                "min_t": 176000,
                "drops": [
                    {"t": 164000, "from": 1.0, "to": 0.71},
                    {"t": 171000, "from": 0.58, "to": 0.18},
                    {"t": 226000, "from": 1.0, "to": 0.64},
                ],
            }
        },
    }
    lines = view._life_lines(ev, "en")
    times = [l for l in lines[1:]]
    assert "2:44" in times[0] and "2:51" in times[1] and "3:46" in times[2]
