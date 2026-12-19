"""Spec-034: tests de caracterización de OsuAnalyzer.calculate_skills.

"Caracterización" = fijar lo que el código hace HOY (no lo que debería hacer), para poder
reorganizarlo sin cambiar el resultado de /skills. Si un cambio a propósito altera los números,
regenera el archivo dorado con:  python tests/test_skills_characterization.py --regen
"""

import json
import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from handlers.modules.dalet_osuanalyzer import OsuAnalyzer  # noqa: E402

GOLDEN = Path(__file__).parent / "fixtures" / "skills_golden.json"
MOD_SETS = [[], ["HD"], ["DT"], ["HD", "DT"], ["HR"], ["HD", "HR"], ["EZ"], ["NC", "HD"], ["FL"], ["HT"]]


def make_plays(seed: int, n: int = 25, with_attrs: bool = True, lazer_mods: bool = False) -> list:
    rng = random.Random(seed)
    plays = []
    for i in range(n):
        sr = round(rng.uniform(2.5, 8.5), 2)
        mods = MOD_SETS[rng.randrange(len(MOD_SETS))]
        circles, sliders = rng.randint(200, 1500), rng.randint(50, 700)
        bm = {
            "id": 1000 + i,
            "version": f"Diff {i}",
            "difficulty_rating": sr,
            "ar": round(rng.uniform(7, 10.5), 1),
            "cs": round(rng.uniform(2.5, 6.5), 1),
            "accuracy": round(rng.uniform(6, 10), 1),
            "bpm": rng.choice([150, 170, 180, 200, 220, 240, 270]),
            "count_circles": circles,
            "count_sliders": sliders,
            "count_spinners": rng.randint(0, 3),
            "hit_length": rng.randint(60, 420),
            "total_length": rng.randint(70, 450),
            "max_combo": circles + sliders * 2,
        }
        play = {
            "beatmap": bm,
            "beatmap_id": bm["id"],
            "beatmapset": {"title": f"Song {i}"},
            "mods": [{"acronym": m} for m in mods] if lazer_mods else list(mods),
            "accuracy": round(rng.uniform(0.9, 1.0), 4),
            "pp": round(rng.uniform(100, 700), 2),
            "max_combo": rng.randint(100, bm["max_combo"]),
            "statistics": {
                "count_300": circles,
                "count_100": rng.randint(0, 30),
                "count_50": 0,
                "count_miss": rng.randint(0, 5),
            },
        }
        if with_attrs:
            play["beatmap_attributes"] = {
                "aim_difficulty": round(sr * rng.uniform(0.4, 0.6), 3),
                "speed_difficulty": round(sr * rng.uniform(0.3, 0.55), 3),
                "star_rating": sr,
            }
        plays.append(play)
    return plays


CASES = {
    f"{mode}-{lang}-{variant}": (mode, lang, variant)
    for mode in ("osu", "taiko", "fruits", "mania")
    for lang in ("es", "en")
    for variant in ("attrs", "noattrs", "lazer")
} | {"osu-es-empty": ("osu", "es", "empty"), "osu-en-few": ("osu", "en", "few")}


def run_case(mode: str, lang: str, variant: str) -> dict:
    seed = sum(map(ord, f"{mode}{variant}"))
    plays = {
        "attrs": lambda: make_plays(seed),
        "noattrs": lambda: make_plays(seed, with_attrs=False),
        "lazer": lambda: make_plays(seed, lazer_mods=True),
        "empty": lambda: [],
        "few": lambda: make_plays(seed, n=3),
    }[variant]()
    # ida y vuelta por JSON: compara solo datos (tuplas -> listas, floats tal cual)
    return json.loads(
        json.dumps(OsuAnalyzer.calculate_skills(plays, mode=mode, lang=lang), sort_keys=True, default=str)
    )


def _golden() -> dict:
    return json.loads(GOLDEN.read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", sorted(CASES))
def test_calculate_skills_matches_golden(case):
    assert run_case(*CASES[case]) == _golden()[case]


if __name__ == "__main__" and "--regen" in sys.argv:
    GOLDEN.write_text(
        json.dumps({k: run_case(*v) for k, v in sorted(CASES.items())}, indent=1, sort_keys=True, ensure_ascii=False),
        encoding="utf-8",
    )
    print("regenerado", GOLDEN)
