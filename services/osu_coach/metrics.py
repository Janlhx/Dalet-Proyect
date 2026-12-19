"""Métricas del coach (Spec-032, secciones 6.1 a 6.4). Todo puro: sin BD, sin red, sin Discord.

Regla de jan: **no desinformar.** Por eso cada número dice de qué nivel sale:

- Los conteos 300/100/50/miss, el combo y la precisión salen SIEMPRE de la cabecera del replay.
- Nivel "full": la simulación cuadró exacto con la cabecera. Solo entonces hay análisis por objeto:
  tipo de cada miss (incluido notelock), desglose por patrón y si el cursor se pasa o se queda corto.
- Nivel "timing": la simulación quedó cerca pero no exacta. Solo timing (UR y error medio de las
  cabezas, convertidos a tiempo real), timing por tercio y por sección, uso de teclas y caídas de vida.
  Nada por objeto.
- Nivel "global": ni eso. Cabecera, teclas y vida.

Un número siempre se puede mostrar; una AFIRMACIÓN ("tocas tarde", "peor en saltos") necesita pasar
las reglas de la sección 6.3 (`claim`). Si no pasa, el hecho viaja con `claim: "none"`.
"""

import bisect
import math
import statistics

# -- umbrales (sección 6) ------------------------------------------------------------
STREAM_GAP_MS = 125.0  # 1/4 a >= 120 BPM, en tiempo real
STREAM_MIN, BURST_MIN = 5, 3
JUMP_DIAMETERS = 2.5
JUMP_MAX_GAP_MS = 250.0
BREAK_GAP_MS = 2000.0  # hueco que cuenta como "después de un break" si el .osu no lo marca
PEAK_FRACTION = 0.20
SECTION_BEATS = 32  # ~8 compases de 4/4
MIN_TIMING_HITS = 50  # temprano/tarde y UR "con confianza"
MIN_GROUP_HITS = 20  # comparar grupos (patrón, tercio, sección)
MIN_JUMPS = 15
MIN_BIAS_MS = 3.0
UR_DIFF = 0.15
FAST_PRESS_MS = 125.0  # dos toques así de seguidos = ritmo de stream
BPM_BUCKET = 20
MIN_BPM_SIDE = 20
LIFE_DROP = 0.25
LIFE_DROP_WINDOW_MS = 5000.0
TIMING_MAX_DIFF_FRACTION = 0.03  # nivel "timing": la simulación difiere en <= 3% de los objetos (mín. 5)

LEFT, RIGHT = 1 | 4, 2 | 8


# -- utilidades -------------------------------------------------------------------------
def editor_time(ms: float) -> str:
    """Formato del editor de osu!: mm:ss:mmm (tiempo del mapa)."""
    ms = max(0, int(round(ms)))
    return f"{ms // 60000:02d}:{(ms // 1000) % 60:02d}:{ms % 1000:03d}"


def short_time(ms: float) -> str:
    ms = max(0, int(round(ms)))
    return f"{ms // 60000}:{(ms // 1000) % 60:02d}"


def timing_stats(errors: list) -> dict | None:
    """n, media, desviación, UR (desv × 10) e intervalo de confianza del 95% de la media."""
    n = len(errors)
    if n < 2:
        return None
    mean = statistics.fmean(errors)
    sd = statistics.pstdev(errors)
    half = 1.96 * sd / math.sqrt(n)
    return {"n": n, "mean": mean, "sd": sd, "ur": sd * 10, "ci95": (mean - half, mean + half)}


def bias_claim(st: dict | None) -> str:
    """'early' | 'late' | 'none' (sección 6.3: |media| >= 3 ms y el IC95 no incluye el 0, con >= 50 golpes)."""
    if not st or st["n"] < MIN_TIMING_HITS:
        return "none"
    lo, hi = st["ci95"]
    if abs(st["mean"]) >= MIN_BIAS_MS and (lo > 0 or hi < 0):
        return "late" if st["mean"] > 0 else "early"
    return "none"


def proportion_differs(bad_a: int, n_a: int, bad_b: int, n_b: int) -> bool:
    """Test de dos proporciones (z, 95%)."""
    if min(n_a, n_b) <= 0:
        return False
    p = (bad_a + bad_b) / (n_a + n_b)
    if p in (0.0, 1.0):
        return False
    se = math.sqrt(p * (1 - p) * (1 / n_a + 1 / n_b))
    return abs(bad_a / n_a - bad_b / n_b) / se >= 1.96


def level_for(sim: dict, ref: dict, objects: int) -> str:
    """'full' si cuadra exacto; 'timing' si queda cerca; 'global' si no."""
    diff = sum(abs(sim.get(k, 0) - ref.get(k, 0)) for k in ("300", "100", "50", "miss"))
    if diff == 0:
        return "full"
    if diff <= max(5, int(TIMING_MAX_DIFF_FRACTION * max(objects, 1))):
        return "timing"
    return "global"


# -- patrones (6.1) ---------------------------------------------------------------------
def _end_pos(objs, positions, i, hr: bool = False):
    """Dónde termina el objeto i en el campo (los sliders terminan en su cola; HR voltea el mapa)."""
    o = objs[i]
    if o.kind == "slider":
        return (o.end_x, 384 - o.end_y if hr else o.end_y)
    return positions[i]


def tag_objects(
    objs: list,
    positions: list,
    radius: float,
    rate: float,
    breaks: list | None = None,
    peak_flags: list | None = None,
    hr: bool = False,
) -> list[set]:
    """Etiquetas por objeto: stream, burst, jump, slider, after_break, peak, third0/1/2."""
    tags = [set() for _ in objs]
    n = len(objs)
    if not n:
        return tags
    breaks = breaks or []
    # streams / bursts: rachas de círculos con <= 125 ms reales entre cada uno
    run = [0]
    for i in range(1, n + 1):
        cont = (
            i < n
            and objs[i].kind == "circle"
            and objs[i - 1].kind == "circle"
            and (objs[i].time - objs[i - 1].time) / rate <= STREAM_GAP_MS
        )
        if cont:
            run.append(i)
            continue
        if len(run) >= STREAM_MIN:
            for j in run:
                tags[j].add("stream")
        elif len(run) >= BURST_MIN:
            for j in run:
                tags[j].add("burst")
        run = [i]
    t0, t1 = objs[0].time, objs[-1].time
    span = max(1.0, t1 - t0)
    for i, o in enumerate(objs):
        if o.kind == "slider":
            tags[i].add("slider")
        tags[i].add(f"third{min(2, int(3 * (o.time - t0) / span))}")
        if peak_flags and peak_flags[i]:
            tags[i].add("peak")
        if i == 0 or o.kind == "spinner":
            continue
        prev = objs[i - 1]
        if (
            prev.kind == "spinner"
            or any(prev.time < b0 and o.time >= b1 for b0, b1 in breaks)
            or ((o.time - prev.end_time) / rate >= BREAK_GAP_MS)
        ):
            tags[i].add("after_break")
            continue
        px, py = _end_pos(objs, positions, i - 1, hr)
        cx, cy = positions[i]
        gap = (o.time - prev.end_time) / rate
        if (
            o.kind != "spinner"
            and math.hypot(cx - px, cy - py) >= JUMP_DIAMETERS * 2 * radius
            and gap <= JUMP_MAX_GAP_MS
        ):
            tags[i].add("jump")
    return tags


def peak_flags_from_strains(objs: list, strains: list | None, section_ms: float, rate: float) -> list[bool]:
    """True para los objetos en el 20% de tramos de 400 ms más difíciles (strains de rosu-pp, tiempo real)."""
    if not objs or not strains:
        return [False] * len(objs)
    t0 = objs[0].time
    idx = [min(len(strains) - 1, max(0, int((o.time - t0) / rate / section_ms))) for o in objs]
    used = sorted({strains[k] for k in idx})
    if not used:
        return [False] * len(objs)
    cut = used[max(0, int(math.ceil(len(used) * (1 - PEAK_FRACTION))) - 1)]
    return [strains[k] >= cut and strains[k] > 0 for k in idx]


def sections(objs: list, beats: list | None) -> list[tuple[float, float]]:
    """Tramos de ~8 compases (32 pulsos del punto de tiempo vigente), en tiempo del mapa."""
    if not objs:
        return []
    t, end = objs[0].time, objs[-1].end_time
    beats = beats or [(0.0, 500.0)]
    out = []
    while t <= end and len(out) < 400:
        beat = beats[0][1]
        for bt, bl in beats:
            if bt <= t:
                beat = bl
            else:
                break
        length = max(2000.0, SECTION_BEATS * beat)
        out.append((t, t + length))
        t += length
    return out


# -- teclas (nivel global) ---------------------------------------------------------------
def key_presses(frames: list) -> list[tuple[float, float, float, str, float]]:
    """(inicio, x, y, tecla, duración) por cada pulsación de cada tecla (L = M1/K1, R = M2/K2)."""
    out, open_at, prev = [], {}, 0
    for t, x, y, keys in frames:
        for mask, name in ((LEFT, "L"), (RIGHT, "R")):
            down, was = bool(keys & mask), bool(prev & mask)
            if down and not was:
                open_at[name] = len(out)
                out.append([t, x, y, name, 0.0])
            elif was and not down and name in open_at:
                k = open_at.pop(name)
                out[k][4] = t - out[k][0]
        prev = keys
    out.sort(key=lambda p: p[0])
    return [tuple(p) for p in out]


def key_usage(presses: list, rate: float) -> dict:
    """Alternado en toques rápidos, duración media de cada toque y BPM a partir del que alternas."""
    if not presses:
        return {"presses": 0}
    left = sum(1 for p in presses if p[3] == "L")
    durations = [p[4] / rate for p in presses if p[4] > 0]
    pairs = []  # (intervalo real, alterna)
    for a, b in zip(presses, presses[1:]):
        gap = (b[0] - a[0]) / rate
        if 0 < gap <= 400:
            pairs.append((gap, a[3] != b[3]))
    fast = [alt for gap, alt in pairs if gap <= FAST_PRESS_MS]
    out = {
        "presses": len(presses),
        "left_share": left / len(presses),
        "hold_ms": statistics.median(durations) if durations else None,
        "fast_pairs": len(fast),
        "alternation": (sum(fast) / len(fast)) if fast else None,
        "switch_bpm": None,
    }
    # BPM de cambio (idea de ReTrace): el ritmo, en BPM de 1/4, desde el que alternas en >= 50% de los pares,
    # con >= 20 pares a cada lado del cambio.
    buckets: dict[int, list] = {}
    for gap, alt in pairs:
        bpm = 15000.0 / gap
        buckets.setdefault(int(bpm // BPM_BUCKET) * BPM_BUCKET, []).append(alt)
    keys = sorted(buckets)
    for k in keys:
        below = [a for kk in keys if kk < k for a in buckets[kk]]
        above = [a for kk in keys if kk >= k for a in buckets[kk]]
        if len(below) < MIN_BPM_SIDE or len(above) < MIN_BPM_SIDE:
            continue
        if (
            sum(above) / len(above) >= 0.5
            and sum(below) / len(below) < 0.5
            and sum(buckets[k]) / len(buckets[k]) >= 0.5
        ):
            out["switch_bpm"] = k
            break
    return out


def life_drops(life: list) -> dict:
    """Punto más bajo de la barra de vida y caídas grandes (>= 25% en <= 5 s). Resolución ~1-2 s."""
    if not life:
        return {"available": False}
    low_t, low_v = min(life, key=lambda p: p[1])
    drops = []
    j = 0
    for i, (t, v) in enumerate(life):
        while life[j][0] < t - LIFE_DROP_WINDOW_MS:
            j += 1
        peak_t, peak_v = max(life[j : i + 1], key=lambda p: p[1])
        if peak_v - v >= LIFE_DROP and (not drops or t - drops[-1]["t"] > LIFE_DROP_WINDOW_MS):
            drops.append({"t": t, "from": peak_v, "to": v})
    # Las 3 caídas más grandes, mostradas en orden cronológico.
    drops = sorted(sorted(drops, key=lambda d: d["from"] - d["to"], reverse=True)[:3], key=lambda d: d["t"])
    return {"available": True, "min": low_v, "min_t": low_t, "drops": drops}


# -- misses (6.4) --------------------------------------------------------------------------
def _direction(objs, positions, i, hr: bool = False):
    """Vector unitario objeto anterior -> objeto i (None si no hay anterior útil)."""
    if i == 0:
        return None
    prev = objs[i - 1]
    px, py = _end_pos(objs, positions, i - 1, hr)
    cx, cy = positions[i]
    d = math.hypot(cx - px, cy - py)
    if d < 1e-6 or prev.kind == "spinner":
        return None
    return ((cx - px) / d, (cy - py) / d)


def aim_offset(objs, positions, i, x, y, radius, hr: bool = False) -> tuple[float, float] | None:
    """(a lo largo, de lado) del cursor respecto al centro, en radios, según la dirección del salto."""
    d = _direction(objs, positions, i, hr)
    if d is None:
        return None
    cx, cy = positions[i]
    vx, vy = x - cx, y - cy
    along = (vx * d[0] + vy * d[1]) / radius
    side = (-vx * d[1] + vy * d[0]) / radius
    return along, side


def classify_misses(res, presses: list, hr: bool = False) -> list[dict]:
    """Tipo de cada miss del juez (solo se usa si la simulación cuadró exacto)."""
    objs, pos, r = res.objs, res.positions, res.radius
    w50 = res.hit_windows[2]
    locked = {i for _, i in res.notelock_events}
    # Toques que ya juzgaron otro objeto no explican este miss (en un stream, el toque del vecino cae cerca)
    used = {(round(rec["t"], 3), rec["key"]) for rec in res.records.values()}
    free = [p for p in presses if (round(p[0], 3), p[3]) not in used]
    times = [p[0] for p in free]
    out = []
    for i, o in enumerate(objs):
        if res.results.get(i) != "miss" or o.kind == "spinner":
            continue
        kind = "unclassified"
        rec = res.records.get(i)
        if i in locked:
            kind = "notelock"
        elif rec is not None:
            kind = "tap_early" if rec["error"] < 0 else "tap_late"
        else:
            lo = bisect.bisect_left(times, o.time - w50)
            hi = bisect.bisect_right(times, o.time + w50)
            near = free[lo:hi]
            if not near:
                kind = "no_tap"
            else:
                p = min(near, key=lambda q: abs(q[0] - o.time))
                cx, cy = pos[i]
                if math.hypot(p[1] - cx, p[2] - cy) > r:
                    off = aim_offset(objs, pos, i, p[1], p[2], r, hr)
                    if off is None:
                        kind = "aim_side"
                    else:
                        along, side = off
                        kind = "aim_side" if abs(side) > abs(along) else ("aim_over" if along > 0 else "aim_under")
        out.append({"i": i, "time": o.time, "type": kind, "kind": o.kind})
    return out


# -- grupos ------------------------------------------------------------------------------
def group_stats(res, tags: list[set], name: str, full: bool) -> dict:
    members = [i for i, tg in enumerate(tags) if name in tg and res.objs[i].kind != "spinner"]
    errors = [res.records[i]["error"] for i in members if i in res.records and res.results.get(i) != "miss"]
    st = timing_stats(errors)
    out = {
        "group": name,
        "objects": len(members),
        "hits": len(errors),
        "ur": st["ur"] if st else None,
        "mean": st["mean"] if st else None,
    }
    if full:
        bad = sum(1 for i in members if res.results.get(i) in ("100", "50", "miss"))
        out.update(
            {
                "miss": sum(1 for i in members if res.results.get(i) == "miss"),
                "bad": bad,
                "error_rate": bad / len(members) if members else None,
            }
        )
    return out


def compare(a: dict, b: dict, full: bool, rate_only: bool = False) -> str:
    """'worse_in_a' | 'worse_in_b' | 'none' (sección 6.3). `rate_only`: solo la tasa de error (patrones)."""
    if a["hits"] < MIN_GROUP_HITS or b["hits"] < MIN_GROUP_HITS or a["ur"] is None or b["ur"] is None:
        return "none"
    if full and proportion_differs(a["bad"], a["objects"], b["bad"], b["objects"]):
        return "worse_in_a" if a["error_rate"] > b["error_rate"] else "worse_in_b"
    if rate_only:
        return "none"
    if a["ur"] >= b["ur"] * (1 + UR_DIFF):
        return "worse_in_a"
    if b["ur"] >= a["ur"] * (1 + UR_DIFF):
        return "worse_in_b"
    return "none"


def mean_strain(objs, tags, strains, section_ms, rate, third: int) -> float | None:
    if not strains or not objs:
        return None
    t0 = objs[0].time
    vals = [
        strains[min(len(strains) - 1, max(0, int((o.time - t0) / rate / section_ms)))]
        for i, o in enumerate(objs)
        if f"third{third}" in tags[i]
    ]
    return statistics.fmean(vals) if vals else None


# -- todo junto -------------------------------------------------------------------------
def analyze(
    *,
    info,
    res,
    level: str,
    rate: float,
    beatmap=None,
    strains: list | None = None,
    section_ms: float = 400.0,
    hr: bool = False,
) -> dict:
    """Calcula todo lo que el nivel permite. `res` puede ser None (nivel global)."""
    out: dict = {"level": level}
    presses = key_presses(info.frames)
    out["keys"] = key_usage(presses, rate)
    out["life"] = life_drops(info.life)
    if res is None or level == "global":
        return out

    errors = (
        [res.records[i]["error"] for i in res.records if res.results.get(i) != "miss" and res.objs[i].kind != "spinner"]
        if res.records
        else list(res.errors_real)
    )
    st = timing_stats(errors)
    out["timing"] = st
    out["bias"] = bias_claim(st)
    out["timing_confident"] = bool(st and st["n"] >= MIN_TIMING_HITS)

    peaks = peak_flags_from_strains(res.objs, strains, section_ms, rate)
    tags = tag_objects(res.objs, res.positions, res.radius, rate, getattr(beatmap, "breaks", None), peaks, hr)
    full = level == "full"

    thirds = [group_stats(res, tags, f"third{k}", full) for k in range(3)]
    out["thirds"] = thirds
    end_claim = compare(thirds[2], thirds[0], full)
    s_first = mean_strain(res.objs, tags, strains, section_ms, rate, 0)
    s_last = mean_strain(res.objs, tags, strains, section_ms, rate, 2)
    map_harder_end = bool(s_first and s_last and s_last >= s_first * (1 + UR_DIFF))
    if end_claim == "worse_in_a":
        out["end_claim"] = "map_harder_at_end" if map_harder_end else "worse_at_end"
    elif end_claim == "worse_in_b":
        out["end_claim"] = "better_at_end"
    else:
        out["end_claim"] = "none"
    out["map_harder_end"] = map_harder_end

    # Tramos de ~8 compases: el de más UR (solo los que tienen >= 20 golpes)
    secs = []
    for a, b in sections(res.objs, getattr(beatmap, "beats", None)):
        errs = [
            res.records[i]["error"]
            for i, o in enumerate(res.objs)
            if a <= o.time < b and i in res.records and res.results.get(i) != "miss" and o.kind != "spinner"
        ]
        s2 = timing_stats(errs)
        if s2 and s2["n"] >= MIN_GROUP_HITS:
            secs.append({"start": a, "end": b, "ur": s2["ur"], "n": s2["n"]})
    out["sections"] = secs
    out["worst_section"] = max(secs, key=lambda s: s["ur"]) if len(secs) >= 3 else None

    # Pico de dificultad vs resto (muro de habilidad vs partes tranquilas), sin causas mentales
    if strains:
        for i, tg in enumerate(tags):
            if "peak" not in tg:
                tg.add("calm")
        peak_g, calm_g = group_stats(res, tags, "peak", full), group_stats(res, tags, "calm", full)
        c = compare(peak_g, calm_g, full)
        out["peak"] = {
            "peak": peak_g,
            "calm": calm_g,
            "claim": {"worse_in_a": "skill_wall", "worse_in_b": "calm_worse"}.get(c, "none"),
        }

    if not full:
        return out

    # ---- solo nivel completo: por objeto ----
    out["misses"] = classify_misses(res, presses, hr)
    out["slider_breaks"] = len(res.slider_breaks)
    patterns = {}
    for name in ("stream", "burst", "jump", "slider", "after_break"):
        g = group_stats(res, tags, name, True)
        if g["objects"]:
            patterns[name] = g
    others = [
        i for i, tg in enumerate(tags) if not ({"stream", "burst", "jump"} & tg) and res.objs[i].kind != "spinner"
    ]
    for i in others:
        tags[i].add("rest")
    patterns["rest"] = group_stats(res, tags, "rest", True)
    out["patterns"] = patterns
    out["pattern_claims"] = {
        name: compare(patterns[name], patterns["rest"], True, rate_only=True)
        for name in ("stream", "jump")
        if name in patterns
    }
    for m in out["misses"]:
        m["tags"] = sorted(t for t in tags[m["i"]] if not t.startswith("third") and t not in ("calm", "rest"))

    # Cursor en saltos: ¿te pasas o te quedas corto? (proyección del toque sobre la dirección del salto)
    along = []
    for i, tg in enumerate(tags):
        rec = res.records.get(i)
        if "jump" in tg and rec is not None:
            off = aim_offset(res.objs, res.positions, i, rec["x"], rec["y"], res.radius, hr)
            if off is not None:
                along.append(off[0])
    aim = {"jumps": len(along), "claim": "none", "mean": None}
    if along:
        sa = timing_stats(along) if len(along) >= 2 else None
        aim["mean"] = statistics.fmean(along)
        if sa and len(along) >= MIN_JUMPS:
            lo, hi = sa["ci95"]
            if abs(sa["mean"]) >= 0.1 and (lo > 0 or hi < 0):
                aim["claim"] = "overshoot" if sa["mean"] > 0 else "undershoot"
    out["aim"] = aim

    # Alternado en streams (por objeto): pares consecutivos de la misma racha tocados con teclas distintas
    alt = total = notes = 0
    for i in range(1, len(res.objs)):
        if "stream" in tags[i]:
            notes += 1
        if "stream" in tags[i] and "stream" in tags[i - 1] and i in res.records and (i - 1) in res.records:
            total += 1
            alt += res.records[i]["key"] != res.records[i - 1]["key"]
    out["stream_alternation"] = {"notes": notes, "pairs": total, "ratio": alt / total if total else None}
    return out
