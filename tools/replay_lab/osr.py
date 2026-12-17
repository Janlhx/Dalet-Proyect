"""Lectura de un .osr para el laboratorio (Spec-032, fase 0).

El lector seguro vive en `services/osu_coach/osr.py` (lo usa el bot). Aquí solo queda `load`, que además
pasa la cabecera por `osrparse` (dependencia de desarrollo) para comprobar que los dos lectores coinciden.
"""

from services.osu_coach.osr import (  # noqa: F401
    FIRST_LAZER_VERSION,
    MAX_DECOMPRESSED,
    MAX_FRAMES,
    MOD_BITS,
    TARGET_PRACTICE_BIT,
    OsrError,
    OsrInfo,
    clock_rate,
    lazer_counts,
    lzma_capped,
    mod_list,
    parse_frames,
    scan,
)


def load(path: str) -> OsrInfo:
    """Escaneo seguro; osrparse valida la cabecera y el lector propio arma los frames."""
    with open(path, "rb") as f:
        data = f.read()
    info = scan(data)
    from osrparse import Replay  # dependencia solo de dev

    try:
        rep = Replay.from_string(data)
        if (rep.beatmap_hash, rep.count_miss, rep.max_combo) != (info.beatmap_md5, info.counts["miss"], info.max_combo):
            raise OsrError("osrparse y el lector propio no coinciden en la cabecera")
        info.reader = "osrparse"
    except ValueError as e:
        if isinstance(e, OsrError):
            raise
        # osrparse 7.0.1 hace int() del tiempo y algunos replays de lazer traen decimales ('3125.21')
        info.reader = "propio (osrparse falló con los frames)"
    info.frames = parse_frames(info.frames_text)
    return info
