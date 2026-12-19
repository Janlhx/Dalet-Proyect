"""Spec-032: lectura segura del .osr del coach (cabecera, frames, bloque de lazer, archivos malos)."""

import lzma

import pytest

from services.osu_coach import engine, osr
from tests.coach_helpers import make_osr

FRAMES = [(1000, 100, 100, 0), (1016, 101, 100, 5), (1050, 102, 100, 0)]


def test_header_frames_and_life():
    data = make_osr(
        FRAMES, md5="A" * 32, player="Litxe", counts=(10, 2, 1, 3), combo=42, mods=8 | 64, life="0|1,5000|0.5,9000|0.9"
    )
    info = osr.parse(data)
    assert info.mode == 0 and info.player == "Litxe" and info.beatmap_md5 == "a" * 32
    assert info.counts["300"] == 10 and info.counts["miss"] == 3 and info.max_combo == 42
    assert [f[0] for f in info.frames] == [1000, 1016, 1050]  # los frames de relleno no corren el tiempo
    assert info.life == [(0.0, 1.0), (5000.0, 0.5), (9000.0, 0.9)]
    assert osr.mod_list(info) == ["HD", "DT"] and osr.clock_rate(info) == 1.5
    assert osr.header_counts(info) == {"300": 10, "100": 2, "50": 1, "miss": 3}
    assert osr.accuracy(info) == pytest.approx(round(100 * (3000 + 200 + 50) / (300 * 16), 2))


def test_lazer_block_mods_rate_and_counts():
    lazer = {
        "mods": [{"acronym": "DT", "settings": {"speed_change": 1.3}}, {"acronym": "HD"}],
        "statistics": {"great": 9, "ok": 1, "meh": 0, "miss": 1, "slider_tail_hit": 2},
        "maximum_statistics": {"great": 11, "slider_tail_hit": 2},
        "user_id": 77,
        "rank": "F",
    }
    info = osr.parse(make_osr(FRAMES, version=30000019, counts=(9, 1, 0, 1), lazer=lazer))
    assert info.is_lazer and osr.clock_rate(info) == 1.3 and osr.mod_list(info) == ["DT", "HD"]
    assert osr.header_counts(info) == {"300": 9, "100": 1, "50": 0, "miss": 1}
    assert osr.accuracy(info) == pytest.approx(round(100 * (9 * 300 + 100 + 2 * 150) / (11 * 300 + 2 * 150), 2))
    assert osr.is_failed(info)
    assert osr.unsupported_mods(info) == []


def test_decimal_frame_times_are_accepted():
    assert [f[0] for f in osr.parse_frames("3125.21|1|2|0,16.5|3|4|1")] == [3125.21, 3141.71]


def test_lzma_bomb_is_capped():
    bomb = lzma.compress(b"0" * (40 * 1024 * 1024), format=lzma.FORMAT_ALONE)
    with pytest.raises(osr.OsrError) as e:
        osr.parse(make_osr([], raw_frames=bomb))
    assert e.value.code == "too_big"


def test_too_big_and_truncated_and_garbage():
    with pytest.raises(osr.OsrError) as e:
        osr.scan(b"\x00" * (osr.MAX_FILE_BYTES + 1))
    assert e.value.code == "too_big"
    data = make_osr(FRAMES)
    for bad in (data[:40], b"hello world", b""):
        with pytest.raises(osr.OsrError):
            osr.parse(bad)


@pytest.mark.parametrize("mods,code", [(128, "RX"), (8192, "AP"), (2048, "AT"), (1 << 22, "CN"), (4096, "SO")])
def test_inspect_rejects_mods(mods, code):
    with pytest.raises(engine.CoachInputError) as e:
        engine.inspect(make_osr(FRAMES * 5, mods=mods))
    assert e.value.code == "mods" and code in e.value.detail


def test_inspect_rejects_other_modes_and_unknown_lazer_mods():
    with pytest.raises(engine.CoachInputError) as e:
        engine.inspect(make_osr(FRAMES * 5, mode=1))
    assert e.value.code == "mode"
    lazer = {"mods": [{"acronym": "WG"}], "statistics": {}}
    with pytest.raises(engine.CoachInputError) as e:
        engine.inspect(make_osr(FRAMES * 5, version=30000019, lazer=lazer))
    assert e.value.code == "mods"
    # DA (dificultad ajustada) cambia el mapa: fuera
    lazer = {"mods": [{"acronym": "DA", "settings": {"circle_size": 7}}]}
    with pytest.raises(engine.CoachInputError):
        engine.inspect(make_osr(FRAMES * 5, version=30000019, lazer=lazer))
