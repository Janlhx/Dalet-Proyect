"""Spec-032 fase 0, opción B: geometría de sliders y juez de stable con mapas sintéticos."""

import math

import pytest

from tools.replay_lab import beatmap as bmod
from tools.replay_lab import judge_stable as js


def _osu(objects: str, sm=1.4, tick_rate=1, od=5, cs=4, timing="0,500,4,2,0,50,1,0") -> str:
    return (
        "osu file format v14\n\n[General]\nStackLeniency: 0.7\n\n[Difficulty]\n"
        f"HPDrainRate:5\nCircleSize:{cs}\nOverallDifficulty:{od}\nApproachRate:9\n"
        f"SliderMultiplier:{sm}\nSliderTickRate:{tick_rate}\n\n[TimingPoints]\n{timing}\n\n"
        f"[HitObjects]\n{objects}\n"
    )


def _slider(objects: str, **kw):
    bm = bmod.parse(_osu(objects, **kw))
    return bm, bm.objects[0]


# -- geometría -----------------------------------------------------------------------------
def test_linear_slider_duration_ticks_and_legacy_tail():
    # SM 1.4, beat 500 -> 0.28 px/ms; 280 px -> 1000 ms; tick cada 140 px
    _, o = _slider("100,100,1000,2,0,L|380:100,1,280")
    assert o.end_time == pytest.approx(2000)
    ev = bmod.slider_events(o)
    assert [(round(t), k) for t, k, _ in ev] == [(1500, "tick"), (1964, "tail")]
    assert bmod.ball_at(o, 1500) == pytest.approx((240, 100))


def test_tick_too_close_to_the_end_is_dropped():
    # 279 px: el tick de 140 sí, pero con tick_rate 2 el de 210 está a 69 px... y el de 279 no existe
    _, o = _slider("0,0,0,2,0,L|279:0,1,279", tick_rate=2)
    ticks = [p for _, k, p in bmod.slider_events(o) if k == "tick"]
    assert ticks == pytest.approx([70 / 279, 140 / 279, 210 / 279])


def test_repeat_slider_reverses_ticks_and_returns_to_head():
    _, o = _slider("0,0,0,2,0,L|280:0,2,280")
    ev = [(round(t), k, round(p, 2)) for t, k, p in bmod.slider_events(o)]
    assert ev == [(500, "tick", 0.5), (1000, "repeat", 1.0), (1500, "tick", 0.5), (1964, "tail", 0.0)]
    assert (o.end_x, o.end_y) == (0, 0)
    assert bmod.ball_at(o, 1750) == pytest.approx((70, 0))


def test_short_slider_tail_never_before_half():
    # 28 px -> 100 ms: 100 - 36 = 64 > 50, pero con 14 px (50 ms) la cola queda en la mitad
    _, o = _slider("0,0,0,2,0,L|14:0,1,14")
    tail = bmod.slider_events(o)[-1]
    assert tail[1] == "tail" and tail[0] == pytest.approx(25)


def test_perfect_circle_arc_passes_through_middle_point():
    length = math.pi * 100
    _, o = _slider(f"0,0,0,2,0,P|100:100|200:0,1,{length}")
    x, y = bmod.point_at(o.slider.path, 0.5)
    assert (x, y) == pytest.approx((100, 100), abs=1.0)
    assert bmod.path_length(o.slider.path) == pytest.approx(length, rel=1e-3)


def test_bezier_with_red_anchor_is_two_segments():
    _, o = _slider("0,0,0,2,0,B|100:0|100:0|100:100,1,200")
    assert bmod.point_at(o.slider.path, 0.5) == pytest.approx((100, 0), abs=1.0)
    assert o.slider.path[-1] == pytest.approx((100, 100), abs=0.5)


def test_catmull_passes_through_control_points():
    path = bmod._catmull([(0, 0), (100, 50), (200, 0)])
    assert path[0] == pytest.approx((0, 0))
    assert path[-1] == pytest.approx((200, 0))
    assert min(math.hypot(x - 100, y - 50) for x, y in path) < 0.01


def test_inherited_point_scales_velocity_and_tick_distance():
    timing = "0,500,4,2,0,50,1,0\n0,-50,4,2,0,50,0,0"  # SV ×2
    _, o = _slider("0,0,0,2,0,L|560:0,1,560", timing=timing)
    assert o.end_time == pytest.approx(1000)
    assert o.slider.tick_distance == pytest.approx(280)


# -- juez ----------------------------------------------------------------------------------
def _follow(o, until, keys=1, step=8.0, start=None):
    """Frames que siguen la bola con la tecla apretada (presiona en `start`)."""
    t = o.time if start is None else start
    frames = []
    while t <= until:
        x, y = bmod.ball_at(o, t)
        frames.append((t, x, y, keys))
        t += step
    return frames


def test_full_follow_is_300_and_counts_combo():
    bm, o = _slider("100,100,1000,2,0,L|380:100,1,280")
    frames = [(900.0, 100, 100, 0)] + _follow(o, 2100)
    res = js.judge(bm, frames, [], 1.0)
    assert res.counts == {"300": 1, "100": 0, "50": 0, "miss": 0}
    assert res.max_combo == 3  # cabeza + tick + cola


def test_releasing_before_tick_breaks_and_gives_100():
    bm, o = _slider("100,100,1000,2,0,L|380:100,1,280")
    frames = [(900.0, 100, 100, 0)] + _follow(o, 1400)
    frames += [(t, *bmod.ball_at(o, t), 0) for t in range(1408, 1800, 8)]
    frames += [(t, *bmod.ball_at(o, t), 1) for t in range(1800, 2100, 8)]
    res = js.judge(bm, frames, [], 1.0)
    # cabeza y cola sí, tick no: 2 de 3 -> 100; el tick fallado rompe el combo
    assert res.counts["100"] == 1
    assert res.max_combo == 1


def test_missed_tail_does_not_break_combo():
    bm, o = _slider("100,100,1000,2,0,L|380:100,1,280")
    frames = [(900.0, 100, 100, 0)] + _follow(o, 1900)
    frames += [(1908.0, 380, 100, 0), (2100.0, 380, 100, 0)]
    res = js.judge(bm, frames, [], 1.0)
    assert res.counts["100"] == 1
    assert res.max_combo == 2


def test_follow_circle_is_wider_once_tracking():
    bm, o = _slider("100,100,1000,2,0,L|380:100,1,280")
    r = bmod.radius(4)
    # Sigue a 2× el radio: dentro del follow circle (2.4×), pero no se podría empezar ahí.
    frames = [(900.0, 100, 100, 0)] + [(t, x, y + (0 if t < 1100 else 2 * r), 1) for t, x, y, _ in _follow(o, 2100)]
    assert js.judge(bm, frames, [], 1.0).counts["300"] == 1
    frames = [(900.0, 100, 100, 0), (1000.0, 100, 100, 1), (1008.0, 100, 100, 0)]
    frames += [(t, x, y + 2 * r, 1) for t, x, y, _ in _follow(o, 2100, start=1016)]
    assert js.judge(bm, frames, [], 1.0).counts["50"] == 1  # solo la cabeza


def test_stable_notelock_ignores_click_on_next_object():
    # OD 5: ventana de 50 = 149.5 ms. El toque en 1000 sobre el segundo círculo se ignora (el primero
    # sigue abierto); en 1160 el primero ya es miss y el segundo se toca 110 ms tarde -> 50.
    bm = bmod.parse(_osu("100,100,1000,1,0\n300,100,1050,1,0"))
    frames = [
        (900.0, 300, 100, 0),
        (1000.0, 300, 100, 1),
        (1010.0, 300, 100, 0),
        (1160.0, 300, 100, 1),
        (1170.0, 300, 100, 0),
        (1500.0, 300, 100, 0),
    ]
    res = js.judge(bm, frames, [], 1.0)
    assert res.notelocks == 1
    assert res.counts == {"300": 0, "100": 0, "50": 1, "miss": 1}


def test_spinner_grade_by_rotations():
    assert js.spinner_grade(10, 2000, 5) == "300"  # pide 10
    assert js.spinner_grade(9.5, 2000, 5) == "100"
    assert js.spinner_grade(0.2, 2000, 5) == "miss"


def test_spinner_rotations_counts_turns_with_key():
    frames = []
    for i in range(0, 361, 10):
        a = math.radians(i * 4)  # 4 vueltas
        frames.append((float(i * 4), 256 + 50 * math.cos(a), 192 + 50 * math.sin(a), 1))
    times = [f[0] for f in frames]
    assert js.spinner_rotations(frames, times, 0, 2000) == pytest.approx(4, abs=0.05)
