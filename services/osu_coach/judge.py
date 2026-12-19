"""Juez de lazer en Python: círculos + cabezas de slider (Spec-032).

En la fase 0 cuadró exacto en 43 de 44 jugadas de lazer pasadas (sin Classic), así que es el motor del
nivel "completo" del coach. Además de los conteos deja, por objeto, el juicio, el momento y la posición
del cursor del toque (`JudgeResult.records`) y los toques ignorados por notelock, para que
`services/osu_coach/metrics.py` pueda explicar cada miss.

Modelo:
- Ventanas (tiempo del mapa): 300 = 80-6·OD, 100 = 140-8·OD, 50 = 200-10·OD, con el redondeo de
  stable (un golpe vale si |error| <= floor(ventana) - 0.5). Ventana de miss por tocar muy pronto: 400 ms.
- Notelock aproximado (política "por orden de inicio" de lazer): un objeto solo se puede tocar si el
  anterior ya se juzgó o si ya pasó su momento; si no, el toque se ignora (el círculo "shakea").
  Al tocar un objeto, los anteriores sin juzgar quedan como miss.
- Sliders: solo la cabeza. En lazer sin Classic la cabeza da su propio 300/100/50/miss (igual que
  la estadística de lazer). En stable (o lazer con CL) el juicio del slider depende de ticks y cola,
  que este juez no simula: se aproxima como 300 si tocó la cabeza y miss si no.
- Spinners: se cuentan como 300 (no se simulan vueltas).
"""

import math
import statistics
from dataclasses import dataclass, field

from services.osu_coach import beatmap as bmod

MISS_WINDOW = 400.0
LEFT, RIGHT = 1 | 4, 2 | 8  # M1|K1, M2|K2


@dataclass
class JudgeResult:
    counts: dict
    errors_real: list = field(default_factory=list)  # hit errors en ms reales (÷ velocidad)
    notelocks: int = 0
    objects: int = 0
    timed_heads: bool = False
    max_combo: int | None = None
    # Detalle por objeto (índices de `objs`, la lista de objetos juzgados): resultado final y toque
    objs: list = field(default_factory=list)
    positions: list = field(default_factory=list)
    results: dict = field(default_factory=dict)  # i -> '300' | '100' | '50' | 'miss'
    records: dict = field(default_factory=dict)  # i -> {"t", "x", "y", "key", "error"} del toque que lo juzgó
    notelock_events: list = field(default_factory=list)  # (t, i): toque sobre i ignorado por notelock
    slider_breaks: list = field(default_factory=list)  # i de sliders con cabeza/tick/repetición fallados
    radius: float = 0.0
    hit_windows: tuple = (0.0, 0.0, 0.0)

    @property
    def ur(self) -> float | None:
        if len(self.errors_real) < 2:
            return None
        return statistics.pstdev(self.errors_real) * 10

    @property
    def mean_error(self) -> float | None:
        return statistics.fmean(self.errors_real) if self.errors_real else None

    @property
    def ci95(self) -> tuple[float, float] | None:
        n = len(self.errors_real)
        if n < 2:
            return None
        m, sd = statistics.fmean(self.errors_real), statistics.pstdev(self.errors_real)
        half = 1.96 * sd / math.sqrt(n)
        return (m - half, m + half)


def windows(od: float) -> tuple[float, float, float]:
    return tuple(math.floor(w) - 0.5 for w in (80 - 6 * od, 140 - 8 * od, 200 - 10 * od))


def presses(frames: list) -> list[tuple[float, float, float, str]]:
    """(tiempo, x, y, tecla) por cada tecla que pasa de suelta a presionada."""
    out, prev = [], 0
    for t, x, y, keys in frames:
        for mask, name in ((LEFT, "L"), (RIGHT, "R")):
            if keys & mask and not prev & mask:
                out.append((t, x, y, name))
        prev = keys
    out.sort(key=lambda p: p[0])
    return out


def judge(bm: bmod.Beatmap, frames: list, mods: list[str], rate: float, timed_heads: bool) -> JudgeResult:
    cs, od, _ = bmod.apply_mods(bm, mods)
    w300, w100, w50 = windows(od)
    r = bmod.radius(cs)
    pos = bmod.playfield_positions(bm, mods)
    # Si el replay termina antes que el mapa (fail o salida), lo que viene después no se juzgó.
    last_t = frames[-1][0] if frames else 0.0
    keep = [
        k for k, o in enumerate(bm.objects) if (o.end_time <= last_t if o.kind == "spinner" else o.time + w50 <= last_t)
    ]
    objs = [bm.objects[k] for k in keep]
    pos = [pos[k] for k in keep]
    idx = [i for i, o in enumerate(objs) if o.kind != "spinner"]
    result: dict[int, str] = {}
    res = JudgeResult(
        counts={"300": 0, "100": 0, "50": 0, "miss": 0},
        objects=len(objs),
        timed_heads=timed_heads,
        objs=objs,
        positions=pos,
        radius=r,
        hit_windows=(w300, w100, w50),
    )

    def prev_of(k):  # objeto anterior (no spinner) para el notelock
        return idx[k - 1] if k > 0 else None

    def grade(offset):
        a = abs(offset)
        if a <= w300:
            return "300"
        if a <= w100:
            return "100"
        if a <= w50:
            return "50"
        return "miss"

    first_open = 0  # primer índice en `idx` que puede seguir sin juzgar
    for t, x, y, key in presses(frames):
        # misses automáticos: ventanas que ya pasaron
        while first_open < len(idx) and (idx[first_open] in result or t > objs[idx[first_open]].time + w50):
            i = idx[first_open]
            if i not in result:
                result[i] = "miss"
            first_open += 1
        for k in range(first_open, len(idx)):
            i = idx[k]
            o = objs[i]
            if o.time - t > MISS_WINDOW:
                break
            if i in result:
                continue
            px, py = pos[i]
            if math.hypot(x - px, y - py) > r:
                continue
            p = prev_of(k)
            hittable = p is None or p in result or t >= objs[p].time
            if not hittable:
                res.notelocks += 1
                res.notelock_events.append((t, i))
                break
            g = grade(t - o.time)
            result[i] = g
            res.records[i] = {"t": t, "x": x, "y": y, "key": key, "error": (t - o.time) / rate}
            if g != "miss":
                res.errors_real.append((t - o.time) / rate)
            for kk in range(first_open, k):  # los anteriores sin juzgar quedan como miss
                result.setdefault(idx[kk], "miss")
            break
    for i in idx:
        result.setdefault(i, "miss")

    for i, o in enumerate(objs):
        if o.kind == "spinner":
            g = "300"
        elif o.kind == "slider" and not timed_heads:
            g = "miss" if result[i] == "miss" else "300"
        else:
            g = result[i]
        res.counts[g] += 1
        res.results[i] = g
    return res
