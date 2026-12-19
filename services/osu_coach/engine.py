"""Motor del coach (Spec-032): del .osr + .osu a un análisis. Síncrono y puro: el servicio lo corre en
`asyncio.to_thread` con timeout, fuera del event loop de Discord.
"""

import logging
import time

from services.osu_coach import beatmap as bmod
from services.osu_coach import judge as jlazer
from services.osu_coach import judge_stable as jstable
from services.osu_coach import metrics
from services.osu_coach import osr as osrmod

logger = logging.getLogger("dalet.services.osu_coach")

ENGINE_VERSION = "py-1"
MAX_MAP_MINUTES = 15


class CoachInputError(ValueError):
    """Replay que el coach no analiza. `code` -> texto coach.err.<code>."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


def inspect(data: bytes) -> osrmod.OsrInfo:
    """Lee y valida el replay (sección 11.1). Lanza CoachInputError con un código para el usuario."""
    try:
        info = osrmod.parse(data)
    except osrmod.OsrError as e:
        raise CoachInputError(e.code, str(e)) from e
    if info.mode != 0:
        raise CoachInputError("mode")
    bad = osrmod.unsupported_mods(info)
    if bad:
        raise CoachInputError("mods", "".join(bad))
    if len(info.frames) < 10:
        raise CoachInputError("corrupt", "sin frames")
    return info


def _rosu(osu_text: str, mods: list[str], rate: float):
    """(estrellas, combo máximo, strains aim+speed por tramo de 400 ms, largo del tramo). None si falla."""
    try:
        import rosu_pp_py as rosu

        m = rosu.Beatmap(content=osu_text)
        clean = [x for x in mods if x in ("EZ", "HR", "HD", "FL", "DT", "NC", "HT", "DC", "NF", "SD", "PF", "TD")]
        kwargs = {"mods": clean}
        if rate not in (1.0, 1.5, 0.75):
            kwargs["clock_rate"] = rate
        diff = rosu.Difficulty(**kwargs)
        attrs = diff.calculate(m)
        st = diff.strains(m)
        strains = [a + s for a, s in zip(st.aim, st.speed)]
        return float(attrs.stars), int(getattr(attrs, "max_combo", 0) or 0), strains, float(st.section_length)
    except Exception as e:  # el coach sigue sin estrellas ni "picos"
        logger.debug(f"[Spec-032] rosu-pp falló en el coach: {e}")
        return None, None, None, 400.0


def evaluate(info: osrmod.OsrInfo, osu_text: str) -> dict:
    """Simula, verifica contra la cabecera y calcula las métricas del nivel que corresponda."""
    t0 = time.perf_counter()
    bm = bmod.parse(osu_text)
    if not bm.objects:
        raise CoachInputError("map", "mapa sin objetos")
    if (bm.objects[-1].end_time - bm.objects[0].time) > MAX_MAP_MINUTES * 60000:
        raise CoachInputError("too_long")
    mods = osrmod.mod_list(info)
    rate = osrmod.clock_rate(info)
    ref = osrmod.header_counts(info)
    timed_heads = info.is_lazer and "CL" not in mods
    if timed_heads:
        res = jlazer.judge(bm, info.frames, mods, rate, timed_heads=True)
        engine = "lazer"
    else:
        res = jstable.judge(bm, info.frames, mods, rate)
        engine = "stable"
    level = metrics.level_for(res.counts, ref, res.objects)
    stars, map_combo, strains, section_ms = _rosu(osu_text, mods, rate)
    analysis = metrics.analyze(
        info=info,
        res=res,
        level=level,
        rate=rate,
        beatmap=bm,
        strains=strains,
        section_ms=section_ms,
        hr="HR" in mods,
    )
    return {
        "engine": engine,
        "engine_version": ENGINE_VERSION,
        "level": level,
        "player": info.player,
        "is_lazer": info.is_lazer,
        "failed": osrmod.is_failed(info),
        "online_id": int(info.online_id or 0) or int((info.lazer or {}).get("online_id") or 0) or None,
        "lazer_user_id": (info.lazer or {}).get("user_id"),
        "beatmap_md5": info.beatmap_md5,
        "counts": ref,
        "sim_counts": dict(res.counts),
        "max_combo": info.max_combo,
        "map_combo": map_combo,
        "accuracy": osrmod.accuracy(info),
        "mods": [m for m in mods if m not in ("CL",)] + (["CL"] if "CL" in mods else []),
        "rate": rate,
        "stars": round(stars, 2) if stars else None,
        "title": bm.title,
        "artist": bm.artist,
        "version": bm.diff_name,
        "objects": res.objects,
        "metrics": analysis,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
    }
