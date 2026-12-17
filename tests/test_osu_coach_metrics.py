"""Spec-032: juez con detalle por objeto y métricas del coach con mapas sintéticos."""
import pytest

from services.osu_coach import beatmap as bmod
from services.osu_coach import judge, judge_stable, metrics
from tests.coach_helpers import make_osu


def _press(t, x, y, key=1, hold=30):
    return [(t, x, y, key), (t + hold, x, y, 0)]


def _end(frames, after=1000):
    """Un frame final: el juez solo juzga objetos cuya ventana terminó antes del último frame."""
    t, x, y, _ = frames[-1]
    return frames + [(t + after, x, y, 0)]


def _circles(points):
    return "\n".join(f"{x},{y},{t},1,0" for x, y, t in points)


def test_timing_stats_and_bias_claim():
    st = metrics.timing_stats([-6.0, -7.0, -8.0, -6.5, -7.5] * 12)
    assert st["n"] == 60 and st["mean"] == pytest.approx(-7.0)
    assert st["ur"] == pytest.approx(st["sd"] * 10)
    assert metrics.bias_claim(st) == "early"
    noisy = metrics.timing_stats([-30.0, 25.0, -20.0, 28.0, 1.0] * 12)
    assert metrics.bias_claim(noisy) == "none"  # el IC95 incluye el 0
    few = metrics.timing_stats([-8.0, -7.0] * 10)
    assert metrics.bias_claim(few) == "none"  # menos de 50 golpes
    assert metrics.editor_time(83456) == "01:23:456"


def test_level_for():
    ref = {"300": 100, "100": 5, "50": 0, "miss": 2}
    assert metrics.level_for(dict(ref), ref, 107) == "full"
    assert metrics.level_for({"300": 99, "100": 6, "50": 0, "miss": 2}, ref, 107) == "timing"
    assert metrics.level_for({"300": 80, "100": 20, "50": 5, "miss": 2}, ref, 107) == "global"


def test_lazer_judge_records_dt_conversion_and_hr_flip():
    bm = bmod.parse(make_osu(_circles([(100, 100, 1000), (300, 100, 1500)])))
    frames = _press(1015, 100, 100) + _press(1490, 300, 100, key=2)
    res = judge.judge(bm, _end(frames), ["DT"], 1.5, timed_heads=True)
    assert res.counts["300"] == 2
    assert res.records[0]["error"] == pytest.approx(15 / 1.5)  # ms reales
    assert res.records[1]["key"] == "R"
    # HR voltea el mapa: el cursor tiene que estar en y = 384 - 100
    hr = judge.judge(bmod.parse(make_osu(_circles([(100, 100, 1000)]))), _end(_press(1000, 100, 284)), ["HR"], 1.0, True)
    assert hr.counts["300"] == 1


def test_notelock_event_and_miss_types():
    # dos círculos casi juntos en el tiempo: tocar el segundo mientras el primero sigue vivo -> notelock
    bm = bmod.parse(make_osu(_circles([(100, 100, 1000), (400, 100, 1100), (100, 300, 2000), (400, 300, 3000)])))
    frames = (
        _press(990, 400, 100)             # toque sobre el 2º antes de que empiece el 1º: notelock (el 2º acaba en miss)
        + _press(2000, 160, 300, key=2)   # 3º: a tiempo pero fuera del círculo, pasado en la dirección del salto
        + [(2900, 250, 300, 0), (3500, 250, 300, 0)]  # 4º: nadie toca
    )
    res = judge.judge(bm, _end(frames), [], 1.0, timed_heads=True)
    assert res.notelock_events and res.notelock_events[0][1] == 1
    presses = metrics.key_presses(frames)
    types = {m["i"]: m["type"] for m in metrics.classify_misses(res, presses)}
    assert types[1] == "notelock"
    assert types[2] in ("aim_over", "aim_under", "aim_side")
    assert types[3] == "no_tap"


def test_aim_over_and_under_projection():
    objs = bmod.parse(make_osu(_circles([(100, 100, 1000), (300, 100, 1200)]))).objects
    pos = [(100, 100), (300, 100)]
    along, side = metrics.aim_offset(objs, pos, 1, 340, 100, 40)
    assert along == pytest.approx(1.0) and side == pytest.approx(0)
    along, _ = metrics.aim_offset(objs, pos, 1, 260, 100, 40)
    assert along < 0


def test_tags_stream_burst_jump_and_break():
    pts = [(100 + 10 * i, 100, 1000 + 100 * i) for i in range(6)]          # 6 círculos a 100 ms: stream
    pts += [(100, 100, 3000), (110, 100, 3100), (120, 100, 3200)]          # 3 a 100 ms: burst
    pts += [(450, 350, 3400)]                                               # lejos y rápido: salto
    pts += [(100, 100, 9000)]                                               # después de un hueco largo
    bm = bmod.parse(make_osu(_circles(pts)))
    pos = bmod.playfield_positions(bm, [])
    tags = metrics.tag_objects(bm.objects, pos, bmod.radius(4), 1.0)
    assert all("stream" in tags[i] for i in range(6))
    assert all("burst" in tags[i] for i in range(6, 9))
    assert "jump" in tags[9] and "after_break" in tags[10]
    # con DT a 1.5x, 150 ms del mapa son 100 ms reales: también es stream
    slow = bmod.parse(make_osu(_circles([(100 + 10 * i, 100, 1000 + 150 * i) for i in range(5)])))
    assert all("stream" in tg for tg in metrics.tag_objects(slow.objects, bmod.playfield_positions(slow, []), 40, 1.5))
    assert not any("stream" in tg for tg in metrics.tag_objects(slow.objects, bmod.playfield_positions(slow, []), 40, 1.0))


def test_key_usage_alternation_and_switch_bpm():
    frames = []
    t = 0
    for i in range(40):  # lento (300 ms ≈ 50 BPM de 1/4): una sola tecla
        frames += _press(t, 0, 0, key=1, hold=50)
        t += 300
    for i in range(40):  # rápido (100 ms = 150 BPM de 1/4): alternando
        frames += _press(t, 0, 0, key=1 if i % 2 else 2, hold=40)
        t += 100
    ku = metrics.key_usage(metrics.key_presses(frames), 1.0)
    assert ku["alternation"] == pytest.approx(1.0)
    assert ku["switch_bpm"] is not None and 50 < ku["switch_bpm"] <= 150
    assert ku["hold_ms"] == pytest.approx(40, abs=10)


def test_life_drops():
    life = [(0, 1.0), (2000, 0.95), (4000, 0.6), (6000, 0.7), (20000, 1.0), (22000, 0.4)]
    out = metrics.life_drops(life)
    assert out["min"] == 0.4 and out["min_t"] == 22000
    assert len(out["drops"]) == 2
    assert [d["t"] for d in out["drops"]] == sorted(d["t"] for d in out["drops"])  # orden cronológico
    assert out["drops"][-1]["t"] == 22000


def test_life_drops_keep_biggest_three_in_time_order():
    # 4 caídas: 40% a los 2 s, 30% a los 22 s, 70% a los 42 s, 50% a los 62 s
    life = [(0, 1.0), (2000, 0.6), (20000, 1.0), (22000, 0.7), (40000, 1.0), (42000, 0.3),
            (60000, 1.0), (62000, 0.5), (80000, 1.0)]
    drops = metrics.life_drops(life)["drops"]
    assert [d["t"] for d in drops] == [2000, 42000, 62000]  # las 3 más grandes, en orden


def test_proportion_test():
    assert metrics.proportion_differs(30, 100, 5, 100)
    assert not metrics.proportion_differs(10, 100, 9, 100)


def test_stable_judge_keeps_records():
    bm = bmod.parse(make_osu(_circles([(100, 100, 1000), (300, 100, 1500)])))
    frames = _press(990, 100, 100) + _press(1550, 300, 100, key=2)
    res = judge_stable.judge(bm, _end(frames), [], 1.0)
    assert res.results == {0: "300", 1: "100"}
    assert res.records[1]["error"] == pytest.approx(50) and res.records[1]["key"] == "R"


def test_analyze_levels_hide_per_object_data():
    from types import SimpleNamespace
    bm = bmod.parse(make_osu(_circles([(100 + 30 * (i % 5), 100, 1000 + 200 * i) for i in range(60)])))
    frames = []
    for i, o in enumerate(bm.objects):
        frames += _press(o.time + (5 if i % 2 else -5), 100 + 30 * (i % 5), 100, key=1 + (i % 2))
    frames = _end(frames)
    res = judge.judge(bm, frames, [], 1.0, timed_heads=True)
    info = SimpleNamespace(frames=frames, life=[])
    full = metrics.analyze(info=info, res=res, level="full", rate=1.0, beatmap=bm)
    timing = metrics.analyze(info=info, res=res, level="timing", rate=1.0, beatmap=bm)
    glob = metrics.analyze(info=info, res=res, level="global", rate=1.0, beatmap=bm)
    assert "misses" in full and "patterns" in full and full["timing"]["n"] == 60
    assert "misses" not in timing and "patterns" not in timing and timing["timing"]["n"] == 60
    assert "timing" not in glob and "keys" in glob
