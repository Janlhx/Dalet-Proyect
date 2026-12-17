"""Spec-032 fase 0: piezas del laboratorio de replays que no necesitan archivos reales."""

import lzma

import pytest

from tools.replay_lab import beatmap as bmod
from tools.replay_lab import judge as jmod
from tools.replay_lab import osr as osrmod


def test_frames_keep_time_of_padding_frames():
    # Los dos frames de relleno (256|-500) se descartan, pero su tiempo cuenta (como lazer).
    text = "0|256|-500|0,-1|256|-500|0,100|10|20|5,16|11|21|0,-12345|0|0|777,"
    frames = osrmod.parse_frames(text)
    assert frames == [(99.0, 10.0, 20.0, 5), (115.0, 11.0, 21.0, 0)]


def test_frames_accept_decimal_times():
    frames = osrmod.parse_frames("3125.21|1|2|0,16.5|3|4|1")
    assert frames[-1][0] == pytest.approx(3141.71)


def test_lzma_bomb_is_rejected():
    bomb = lzma.compress(b"0" * (2 * 1024 * 1024), format=lzma.FORMAT_ALONE)
    with pytest.raises(osrmod.OsrError):
        osrmod.lzma_capped(bomb, cap=1024 * 1024)
    assert osrmod.lzma_capped(lzma.compress(b"ok", format=lzma.FORMAT_ALONE)) == b"ok"


def test_windows_radius_and_mods():
    assert jmod.windows(8) == (31.5, 75.5, 119.5)  # floor(ventana) - 0.5, como stable
    assert bmod.radius(4) == pytest.approx((54.4 - 4.48 * 4) * 1.00041)
    bm = bmod.Beatmap(version=14, cs=4, od=8, ar=9, hp=5, stack_leniency=0.7, objects=[])
    cs, od, ar = bmod.apply_mods(bm, ["HR"])
    assert (round(cs, 2), od, ar) == (5.2, 10.0, 10.0)
    assert bmod.apply_mods(bm, ["EZ"]) == (2.0, 4.0, 4.5)


OSU = """osu file format v14

[General]
StackLeniency: 0.7

[Difficulty]
HPDrainRate:5
CircleSize:4
OverallDifficulty:8
ApproachRate:9
SliderMultiplier:1.4
SliderTickRate:1

[TimingPoints]
0,500,4,2,0,100,1,0

[HitObjects]
100,100,1000,1,0
300,100,1500,1,0
100,300,2000,1,0
"""


def test_judge_counts_hr_flip_and_notelock():
    bm = bmod.parse(OSU)
    # presiones: perfecta, tarde (100), y una que llega antes de que termine el notelock del 2.º
    frames = [
        (0, 0, 0, 0),
        (1000, 100, 100, 5),
        (1010, 100, 100, 0),
        (1550, 300, 100, 10),
        (1560, 300, 100, 0),
        (2000, 100, 300, 5),
        (2600, 100, 300, 0),
    ]
    res = jmod.judge(bm, frames, [], 1.0, timed_heads=True)
    assert res.counts == {"300": 2, "100": 1, "50": 0, "miss": 0}
    assert res.mean_error == pytest.approx(50 / 3)
    # Con HR el mapa se voltea: el mismo cursor ya no está sobre los círculos de y=100.
    hr = jmod.judge(bmod.parse(OSU), frames, ["HR"], 1.0, timed_heads=True)
    assert hr.counts["miss"] >= 2
    # notelock: tocar el 2.º círculo cuando el 1.º sigue vivo y antes de su momento se ignora
    close = OSU.replace("300,100,1500,1,0", "300,100,1200,1,0")
    locked = [(0, 0, 0, 0), (900, 300, 100, 5), (905, 300, 100, 0), (1000, 100, 100, 10), (2700, 100, 100, 0)]
    res2 = jmod.judge(bmod.parse(close), locked, [], 1.0, timed_heads=True)
    assert res2.notelocks == 1 and res2.counts["300"] == 1 and res2.counts["miss"] == 2


def test_stacking_offsets_stacked_circles():
    text = OSU.replace("300,100,1500,1,0", "100,100,1100,1,0")
    bm = bmod.parse(text)
    pos = bmod.playfield_positions(bm, [])
    assert pos[0][0] < pos[1][0] == 100  # el anterior del stack se corre arriba a la izquierda
