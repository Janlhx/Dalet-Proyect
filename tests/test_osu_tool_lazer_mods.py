"""Herramientas osu! del chat con mods en formato lazer (dicts) de la API v2.

Antes: "sequence item 0: expected str instance, dict found" en get_recent_osu_play / get_top_osu_play.
"""

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from services.nlp_service import NLPService
from services.osu_service import mods_text

LAZER_MODS = [{"acronym": "HD"}, {"acronym": "DT", "settings": {"speed_change": 1.2}}, {"acronym": "CL"}]


def _score(mods):
    return {
        "beatmapset": {"title": "Blue Zenith", "artist": "xi"},
        "beatmap": {"version": "FOUR DIMENSIONS"},
        "rank": "A",
        "accuracy": 0.9712,
        "mods": mods,
        "pp": 512.3,
        "passed": True,
        "statistics": {"count_miss": 2},
    }


def _nlp(scores):
    nlp = NLPService(osu_service=MagicMock())
    nlp.osu_service.get_user = AsyncMock(
        return_value={"id": 1, "username": "kuro", "statistics": {"pp": 9000, "global_rank": 1500}}
    )
    nlp.osu_service.get_user_recent_scores = AsyncMock(return_value=scores)
    nlp.osu_service.get_user_best_scores = AsyncMock(return_value=scores)
    return nlp


@pytest.mark.parametrize(
    "mods,expected",
    [
        ([{"acronym": "HD"}, {"acronym": "DT"}], "HDDT"),
        ([{"acronym": "DT", "settings": {"speed_change": 1.5}}], "DT"),
        ([{"acronym": "DT", "settings": {"speed_change": 1.2}}, {"acronym": "HD"}], "DT(1.2x)HD"),
        ([{"acronym": "HT", "settings": {"speed_change": 0.8}}], "HT(0.8x)"),
        ([{"acronym": "CL"}], "None"),
        (["HD", "HR"], "HDHR"),
        (72, "HDDT"),
        ([], "None"),
        (None, "None"),
    ],
)
def test_mods_text(mods, expected):
    assert mods_text(mods) == expected


def test_recent_play_with_lazer_mods():
    nlp = _nlp([_score(LAZER_MODS)])
    data = json.loads(asyncio.run(nlp._execute_osu_tool("get_recent_osu_play", {"username": "kuro"})))
    assert "error" not in data
    assert data["mods"] == "HDDT(1.2x)"


def test_top_play_index_with_lazer_mods_without_settings():
    nlp = _nlp([_score([{"acronym": "HD"}, {"acronym": "HR"}])])
    data = json.loads(asyncio.run(nlp._execute_osu_tool("get_top_osu_play", {"username": "kuro", "index": 1})))
    assert data["mods"] == "HDHR"


def test_top_five_with_lazer_mods():
    nlp = _nlp([_score(LAZER_MODS), _score([])])
    data = json.loads(asyncio.run(nlp._execute_osu_tool("get_top_osu_play", {"username": "kuro"})))
    assert "(HDDT(1.2x))" in data["top_5_plays"][0]
    assert "(None)" in data["top_5_plays"][1]
