"""Juez de stable en Python (Spec-032, opción B de la fase 0).

En stable todavía no cuadra exacto (0 de 8 en la fase 0, diferencia media de 5 objetos), así que el coach
lo usa solo para el nivel "timing" (UR y error medio de las cabezas). Si algún replay cuadra exacto, ese
replay sí sube al nivel "completo".

Simula lo que el juez mínimo (`judge.py`) no simula y que en stable decide el 300/100/50 de cada slider:

- Cabeza: se toca como un círculo (ventana de 50, notelock), pero su precisión no da 300/100/50 por sí
  sola: solo cuenta como "parte tocada" del slider.
- Ticks, repeticiones y cola: en cada uno se mira si el jugador está "siguiendo" la bola. Seguir =
  alguna tecla apretada y el cursor dentro del radio: 1× el radio del círculo para empezar a seguir,
  2.4× (el "follow circle") mientras ya sigue. La cola de stable se mira 36 ms antes del final.
- Nota del slider = proporción de partes tocadas (cabeza + ticks + repeticiones + cola):
  todas -> 300, al menos la mitad -> 100, alguna -> 50, ninguna -> miss.
- Combo: cada cabeza, tick, repetición y cola suma 1; fallar cabeza, tick o repetición rompe el combo
  (slider break); fallar la cola no lo rompe, solo no suma.
- Notelock de stable: un objeto solo se puede tocar si el anterior ya se juzgó; si no, el toque
  se ignora. El anterior queda como miss cuando pasa su ventana de 50.
- Spinners: 300 si da las vueltas que pide el OD, 100/50 si se queda cerca, miss si casi no gira.
"""

import bisect
import math

from services.osu_coach import beatmap as bmod
from services.osu_coach.judge import MISS_WINDOW, JudgeResult, windows

FOLLOW_AREA = 2.4
NOTELOCK = "strict"  # "strict" (stable, el que mejor cuadra) | "start" (ver judge)
PART_LOG = None  # depuración: lista de (tipo, tocado) por parte de slider
TRACK_AFTER_HEAD = False  # el seguimiento solo empieza cuando la cabeza ya se juzgó
INTERP = False  # cursor interpolado entre frames al mirar un tick
KEYS = 1 | 2 | 4 | 8  # M1, M2, K1, K2 (el 16 es el humo)


def presses(frames: list) -> list[tuple[float, float, float, str]]:
    """(tiempo, x, y, tecla) por cada tecla que pasa de suelta a presionada (cada tecla por separado)."""
    out, prev = [], 0
    for t, x, y, keys in frames:
        for mask, name in ((1 | 4, "L"), (2 | 8, "R")):
            if keys & mask and not prev & mask:
                out.append((t, x, y, name))
        prev = keys
    return out


def _frame_at(frames: list, times: list, t: float, lo: int = 0):
    """Índice del último frame con tiempo <= t (búsqueda binaria desde lo)."""
    i = bisect.bisect_right(times, t, lo) - 1
    return max(i, 0)


def spinner_rotations(frames: list, times: list, start: float, end: float) -> float:
    """Vueltas completas con tecla apretada alrededor del centro del campo."""
    i = bisect.bisect_left(times, start)
    total, last = 0.0, None
    while i < len(frames) and frames[i][0] <= end:
        _, x, y, keys = frames[i]
        ang = math.atan2(y - 192, x - 256)
        if keys & KEYS and last is not None:
            d = ang - last
            while d > math.pi:
                d -= 2 * math.pi
            while d < -math.pi:
                d += 2 * math.pi
            total += d
        last = ang if keys & KEYS else None
        i += 1
    return abs(total) / (2 * math.pi)


def spinner_grade(rotations: float, duration_ms: float, od: float) -> str:
    """Regla de stable: vueltas pedidas = segundos × (3 / 5 / 7.5 según OD)."""
    per_sec = 5 + (od - 5) * 0.5 if od > 5 else 5 - (5 - od) * 0.4  # 3 @OD0, 5 @OD5, 7.5 @OD10
    required = int(duration_ms / 1000 * per_sec)
    if rotations >= required:
        return "300"
    if rotations >= required - 1 and required > 1:
        return "100"
    if rotations >= 1 or required <= 1:
        return "50" if rotations < required else "300"
    return "miss"


def judge(bm: bmod.Beatmap, frames: list, mods: list[str], rate: float) -> JudgeResult:
    cs, od, _ = bmod.apply_mods(bm, mods)
    w300, w100, w50 = windows(od)
    r = bmod.radius(cs)
    pos = bmod.playfield_positions(bm, mods)
    hr = "HR" in mods
    scale = (1.0 - 0.7 * (cs - 5) / 5) / 2
    times = [f[0] for f in frames]
    last_t = times[-1] if times else 0.0

    keep = [
        k for k, o in enumerate(bm.objects) if (o.end_time <= last_t if o.kind == "spinner" else o.time + w50 <= last_t)
    ]
    objs = [bm.objects[k] for k in keep]
    pos = [pos[k] for k in keep]
    idx = [i for i, o in enumerate(objs) if o.kind != "spinner"]
    head: dict[int, tuple[str, float]] = {}  # i -> (nota de la cabeza, tiempo del juicio)
    res = JudgeResult(
        counts={"300": 0, "100": 0, "50": 0, "miss": 0},
        objects=len(objs),
        timed_heads=False,
        objs=objs,
        positions=pos,
        radius=r,
        hit_windows=(w300, w100, w50),
    )

    def grade(offset):
        a = abs(offset)
        return "300" if a <= w300 else "100" if a <= w100 else "50" if a <= w50 else "miss"

    first_open = 0
    for t, x, y, key in presses(frames):
        while first_open < len(idx) and (idx[first_open] in head or t > objs[idx[first_open]].time + w50):
            i = idx[first_open]
            head.setdefault(i, ("miss", objs[i].time + w50))
            first_open += 1
        if first_open >= len(idx):
            break
        k = first_open
        i = idx[k]
        o = objs[i]
        if o.time - t > MISS_WINDOW:
            continue
        # Notelock: el toque va al primer objeto sin juzgar bajo el cursor. Con NOTELOCK="strict" solo
        # vale si es el primero abierto; con "start", también uno posterior si el tiempo ya pasó el
        # inicio de todos los anteriores sin juzgar (esos quedan como miss).
        target = None
        for kk in range(k, len(idx)):
            j = idx[kk]
            if objs[j].time - t > MISS_WINDOW:
                break
            if j in head:
                continue
            qx, qy = pos[j]
            if math.hypot(x - qx, y - qy) <= r:
                target = kk
                break
        if target is None:
            continue
        if target != k:
            prev = objs[idx[target - 1]]
            if NOTELOCK == "strict" or t < prev.time:
                res.notelocks += 1
                res.notelock_events.append((t, idx[target]))
                continue
            for kk in range(k, target):
                head.setdefault(idx[kk], ("miss", t))
        i = idx[target]
        o = objs[i]
        g = grade(t - o.time)
        head[i] = (g, t)
        res.records[i] = {"t": t, "x": x, "y": y, "key": key, "error": (t - o.time) / rate}
        if g != "miss":
            res.errors_real.append((t - o.time) / rate)
    for i in idx:
        head.setdefault(i, ("miss", objs[i].time + w50))

    events = []  # (tiempo, efecto en el combo: +1 / 0 / -1)
    for i, o in enumerate(objs):
        if o.kind == "spinner":
            g = spinner_grade(spinner_rotations(frames, times, o.time, o.end_time), (o.end_time - o.time) / rate, od)
            res.counts[g] += 1
            res.results[i] = g
            events.append((o.end_time, -1 if g == "miss" else 1))
            continue
        hg, ht = head[i]
        if o.kind == "circle":
            res.counts[hg] += 1
            res.results[i] = hg
            events.append((ht, -1 if hg == "miss" else 1))
            continue
        hit = 1 if hg != "miss" else 0
        events.append((ht, 1 if hit else -1))
        parts = bmod.slider_events(o)
        off = o.stack * scale * -6.4
        tracking = False
        broke = not hit
        lo = _frame_at(frames, times, o.time)
        hi = bisect.bisect_right(times, o.end_time)
        # Puntos de evaluación: cada frame dentro del slider y cada tick.
        ev_times = sorted(set([t for t in times[lo:hi] if t >= o.time] + [p[0] for p in parts]))
        pi = 0
        for et in ev_times:
            fi = _frame_at(frames, times, et, lo)
            _, cx, cy, keys = frames[fi]
            if INTERP and fi + 1 < len(frames) and frames[fi + 1][0] > frames[fi][0]:
                f2 = frames[fi + 1]
                u = (et - frames[fi][0]) / (f2[0] - frames[fi][0])
                cx, cy = cx + (f2[1] - cx) * u, cy + (f2[2] - cy) * u
            bx, by = bmod.ball_at(o, et)
            if hr:
                by = 384 - by
            bx, by = bx + off, by + off
            radius = r * FOLLOW_AREA if tracking else r
            start_ok = et >= (ht if TRACK_AFTER_HEAD else o.time)
            tracking = bool(keys & KEYS) and start_ok and math.hypot(cx - bx, cy - by) <= radius
            while pi < len(parts) and parts[pi][0] <= et:
                pt, kind, _ = parts[pi]
                if PART_LOG is not None:
                    PART_LOG.append((kind, tracking))
                if tracking:
                    hit += 1
                    events.append((pt, 1))
                elif kind != "tail":
                    events.append((pt, -1))
                    broke = True
                pi += 1
        total = 1 + len(parts)
        g = "300" if hit == total else "100" if hit * 2 >= total else "50" if hit > 0 else "miss"
        res.counts[g] += 1
        res.results[i] = g
        if broke and hit > 0:
            res.slider_breaks.append(i)

    combo = best = 0
    for _, d in sorted(events, key=lambda e: e[0]):
        combo = combo + 1 if d > 0 else 0 if d < 0 else combo
        best = max(best, combo)
    res.max_combo = best
    return res
