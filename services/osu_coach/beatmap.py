"""Lectura mínima de un .osu para juzgar círculos y cabezas de slider (Spec-032, fase 0).

Lo que se calcula y por qué:
- Posición y tiempo de cada objeto (círculos, sliders, spinners).
- Fin de cada slider (posición y tiempo): solo hace falta para el apilado ("stacking").
- Apilado al estilo stable/lazer (formato >= 6): los círculos casi en el mismo sitio se dibujan
  desplazados hacia arriba a la izquierda. Sin esto, el cursor parecería "fuera" en los stacks.
- Mods de dificultad: HR (OD/CS/AR ×1.4/×1.3, volteo vertical) y EZ (÷2).
"""

import bisect
import math
from dataclasses import dataclass

STACK_DISTANCE = 3.0


@dataclass
class HitObject:
    kind: str  # 'circle' | 'slider' | 'spinner'
    x: float
    y: float
    time: float
    end_time: float
    end_x: float
    end_y: float
    stack: int = 0
    new_combo: bool = False
    slider: "SliderData | None" = None


@dataclass
class SliderData:
    """Lo que hace falta para simular un slider como en stable (Spec-032, juez de stable)."""

    path: list  # puntos del recorrido ya recortado a `length` (coordenadas del .osu)
    length: float
    slides: int
    velocity: float  # osu!px por ms
    tick_distance: float
    span_duration: float
    cum: list | None = None  # distancias acumuladas del recorrido (se llena al primer uso)


@dataclass
class Beatmap:
    version: int
    cs: float
    od: float
    ar: float
    hp: float
    stack_leniency: float
    objects: list
    breaks: list = None  # [(inicio, fin)] en tiempo del mapa
    beats: list = None  # [(tiempo, duración de un pulso)] de los puntos de tiempo no heredados
    title: str = ""
    artist: str = ""
    diff_name: str = ""


def _sections(text: str) -> dict:
    out, cur = {}, None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("//"):
            continue
        if line.startswith("[") and line.endswith("]"):
            cur = line[1:-1]
            out[cur] = []
        elif cur:
            out[cur].append(line)
    return out


def _kv(lines) -> dict:
    d = {}
    for line in lines:
        if ":" in line:
            k, v = line.split(":", 1)
            d[k.strip()] = v.strip()
    return d


# -- curvas de slider (aproximación suficiente para posición final) -------------
def _bezier(points, steps=50):
    if len(points) == 1:
        return list(points)
    out = []
    for i in range(steps + 1):
        t = i / steps
        pts = list(points)
        while len(pts) > 1:
            pts = [((1 - t) * a[0] + t * b[0], (1 - t) * a[1] + t * b[1]) for a, b in zip(pts, pts[1:])]
        out.append(pts[0])
    return out


def _perfect(points):
    (ax, ay), (bx, by), (cx, cy) = points
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-6:
        return None
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / d
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / d
    r = math.hypot(ax - ux, ay - uy)
    t0 = math.atan2(ay - uy, ax - ux)
    t1 = math.atan2(by - uy, bx - ux)
    t2 = math.atan2(cy - uy, cx - ux)

    def norm(a):
        while a < t0:
            a += 2 * math.pi
        while a >= t0 + 2 * math.pi:
            a -= 2 * math.pi
        return a

    t1n, t2n = norm(t1), norm(t2)
    if t1n > t2n:  # recorrer en el otro sentido
        t2n -= 2 * math.pi
    steps = max(2, int(abs(t2n - t0) * r / 2))
    return [
        (ux + r * math.cos(t0 + (t2n - t0) * i / steps), uy + r * math.sin(t0 + (t2n - t0) * i / steps))
        for i in range(steps + 1)
    ]


def _catmull(points, detail=50):
    out = []
    for i in range(len(points) - 1):
        p0 = points[i - 1] if i > 0 else points[i]
        p1, p2 = points[i], points[i + 1]
        p3 = points[i + 2] if i + 2 < len(points) else (2 * p2[0] - p1[0], 2 * p2[1] - p1[1])
        for s in range(detail):
            t = s / detail
            t2, t3 = t * t, t * t * t
            out.append(
                tuple(
                    0.5
                    * (
                        2 * p1[k]
                        + (-p0[k] + p2[k]) * t
                        + (2 * p0[k] - 5 * p1[k] + 4 * p2[k] - p3[k]) * t2
                        + (-p0[k] + 3 * p1[k] - 3 * p2[k] + p3[k]) * t3
                    )
                    for k in (0, 1)
                )
            )
    out.append(points[-1])
    return out


def slider_path(curve_type: str, points: list, length: float) -> list:
    """Puntos del recorrido, recortado (o alargado en línea recta) a la longitud del .osu."""
    path = None
    if curve_type == "P" and len(points) == 3:
        path = _perfect(points)
    if path is None and curve_type == "C":
        path = _catmull(points)
    if path is None and curve_type == "L":
        path = list(points)
    if path is None:  # Bézier: segmentos separados por puntos repetidos
        path, seg = [], [points[0]]
        for p in points[1:]:
            if p == seg[-1]:
                path += _bezier(seg)
                seg = [p]
            else:
                seg.append(p)
        path += _bezier(seg)
    if len(path) < 2:
        return path
    out, acc = [path[0]], 0.0
    for a, b in zip(path, path[1:]):
        d = math.hypot(b[0] - a[0], b[1] - a[1])
        if acc + d >= length and d > 0:
            t = (length - acc) / d
            out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
            return out
        acc += d
        out.append(b)
    if acc < length and len(out) >= 2:  # alargar en la dirección final
        a, b = out[-2], out[-1]
        d = math.hypot(b[0] - a[0], b[1] - a[1]) or 1.0
        out.append((b[0] + (b[0] - a[0]) / d * (length - acc), b[1] + (b[1] - a[1]) / d * (length - acc)))
    return out


def path_length(path: list) -> float:
    return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(path, path[1:]))


def _cumulative(path: list) -> list:
    out, acc = [0.0], 0.0
    for a, b in zip(path, path[1:]):
        acc += math.hypot(b[0] - a[0], b[1] - a[1])
        out.append(acc)
    return out


def point_at(path: list, progress: float, cum: list | None = None) -> tuple[float, float]:
    """Punto a `progress` (0..1) de la longitud del recorrido. `cum`: distancias acumuladas (caché)."""
    if len(path) < 2:
        return path[0]
    cum = cum or _cumulative(path)
    target = max(0.0, min(1.0, progress)) * cum[-1]
    k = bisect.bisect_left(cum, target)
    if k <= 0:
        return path[0]
    if k >= len(path):
        return path[-1]
    d = cum[k] - cum[k - 1]
    u = (target - cum[k - 1]) / d if d > 0 else 0.0
    a, b = path[k - 1], path[k]
    return (a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u)


LEGACY_LAST_TICK_OFFSET = -36.0


def slider_events(o: HitObject) -> list[tuple[float, str, float]]:
    """(tiempo, tipo, progreso en el recorrido) de ticks, repeticiones y la cola "legacy".

    Igual que `SliderEventGenerator` de lazer: ticks cada `tick_distance` salvo los que caen a menos de
    10 ms del final del tramo; en los tramos de vuelta los ticks van al revés. La cola de stable se
    juzga 36 ms antes del final (pero nunca antes de la mitad del slider).
    """
    s = o.slider
    if s is None:
        return []
    out = []
    length = min(100000.0, s.length)
    tick_d = max(0.0, min(length, s.tick_distance))
    min_from_end = s.velocity * 10
    for span in range(s.slides):
        start = o.time + span * s.span_duration
        rev = span % 2 == 1
        ticks = []
        if tick_d > 0 and length > 0:
            d = tick_d
            while d <= length:
                if d >= length - min_from_end:
                    break
                prog = d / length
                tp = 1 - prog if rev else prog
                ticks.append((start + tp * s.span_duration, "tick", prog))
                d += tick_d
        if rev:
            ticks.reverse()
        out += ticks
        if span < s.slides - 1:
            out.append((start + s.span_duration, "repeat", 0.0 if rev else 1.0))
    total = s.slides * s.span_duration
    final_start = o.time + (s.slides - 1) * s.span_duration
    tail_t = max(o.time + total / 2, final_start + s.span_duration + LEGACY_LAST_TICK_OFFSET)
    out.append((tail_t, "tail", 1.0 if s.slides % 2 == 1 else 0.0))
    return out


def ball_at(o: HitObject, t: float) -> tuple[float, float]:
    """Posición de la bola del slider en el tiempo t (coordenadas del .osu, sin mods ni stack)."""
    s = o.slider
    if s is None or s.span_duration <= 0:
        return (o.x, o.y)
    prog = (t - o.time) / s.span_duration
    prog = max(0.0, min(float(s.slides), prog))
    span = min(int(prog), s.slides - 1)
    frac = prog - span
    if span % 2 == 1:
        frac = 1 - frac
    if s.cum is None:
        s.cum = _cumulative(s.path)
    return point_at(s.path, frac, s.cum)


# -- parseo ------------------------------------------------------------------------------
def parse(text: str) -> Beatmap:
    first = text.lstrip("﻿").splitlines()[0] if text else ""
    try:
        version = int(first.strip().split("v")[-1])
    except ValueError:
        version = 14
    sec = _sections(text)
    general, diff = _kv(sec.get("General", [])), _kv(sec.get("Difficulty", []))
    meta = _kv(sec.get("Metadata", []))
    od = float(diff.get("OverallDifficulty", 5))
    bm = Beatmap(
        version=version,
        cs=float(diff.get("CircleSize", 5)),
        od=od,
        ar=float(diff.get("ApproachRate", od)),
        hp=float(diff.get("HPDrainRate", 5)),
        stack_leniency=float(general.get("StackLeniency", 0.7)),
        objects=[],
        breaks=[],
        beats=[],
        title=meta.get("Title", ""),
        artist=meta.get("Artist", ""),
        diff_name=meta.get("Version", ""),
    )
    for line in sec.get("Events", []):
        p = [q.strip() for q in line.split(",")]
        if len(p) >= 3 and p[0] in ("2", "Break"):
            try:
                bm.breaks.append((float(p[1]), float(p[2])))
            except ValueError:
                pass
    slider_mult = float(diff.get("SliderMultiplier", 1.4))
    tick_rate = float(diff.get("SliderTickRate", 1))
    timing = []  # (time, beat_length, uninherited)
    for line in sec.get("TimingPoints", []):
        p = line.split(",")
        if len(p) < 2:
            continue
        uninherited = len(p) < 7 or p[6].strip() == "1"
        beat_len = float(p[1])
        if uninherited:
            beat_len = min(60000.0, max(6.0, beat_len))
        timing.append((float(p[0]), beat_len, uninherited))
    timing.sort(key=lambda x: x[0])
    bm.beats = [(tp_time, val) for tp_time, val, unin in timing if unin]

    def timing_at(t):
        beat, sv = 500.0, 1.0
        for tp_time, val, unin in timing:
            if tp_time > t:
                break
            if unin:
                beat, sv = val, 1.0
            elif val < 0:
                sv = min(10.0, max(0.1, -100.0 / val))
        return beat, sv

    for line in sec.get("HitObjects", []):
        p = line.split(",")
        if len(p) < 4:
            continue
        x, y, t, typ = float(p[0]), float(p[1]), float(p[2]), int(p[3])
        nc = bool(typ & 4)
        if typ & 2 and len(p) >= 8:
            parts = p[5].split("|")
            ctype = parts[0]
            pts = [(x, y)] + [(float(a), float(b)) for a, b in (q.split(":") for q in parts[1:] if ":" in q)]
            slides = max(1, int(p[6]))
            length = float(p[7])
            path = slider_path(ctype, pts, length)
            if length <= 0 and path:  # sin longitud en el .osu: la del recorrido
                length = path_length(path)
            beat, sv = timing_at(t)
            scoring = 100.0 * slider_mult * sv
            velocity = scoring / beat if beat > 0 else 1.0
            duration = slides * length / velocity if velocity > 0 else 0.0
            tick_mult = 1.0 / sv if version < 8 else 1.0
            tick_distance = scoring / tick_rate * tick_mult if tick_rate > 0 else 0.0
            ex, ey = (path[-1] if slides % 2 == 1 else (x, y)) if path else (x, y)
            data = SliderData(path or [(x, y)], length, slides, velocity, tick_distance, duration / slides)
            bm.objects.append(HitObject("slider", x, y, t, t + duration, ex, ey, new_combo=nc, slider=data))
        elif typ & 8:
            end = float(p[5]) if len(p) > 5 and p[5].strip().lstrip("-").isdigit() else t
            bm.objects.append(HitObject("spinner", 256, 192, t, end, 256, 192, new_combo=nc))
        else:
            bm.objects.append(HitObject("circle", x, y, t, t, x, y, new_combo=nc))
    bm.objects.sort(key=lambda o: o.time)
    return bm


# -- mods y derivados ------------------------------------------------------------
def apply_mods(bm: Beatmap, mods: list[str]) -> tuple[float, float, float]:
    """(cs, od, ar) con HR/EZ aplicados."""
    cs, od, ar = bm.cs, bm.od, bm.ar
    if "HR" in mods:
        cs, od, ar = min(10.0, cs * 1.3), min(10.0, od * 1.4), min(10.0, ar * 1.4)
    if "EZ" in mods:
        cs, od, ar = cs / 2, od / 2, ar / 2
    return cs, od, ar


def preempt(ar: float) -> float:
    return 1200 + 600 * (5 - ar) / 5 if ar < 5 else 1200 - 750 * (ar - 5) / 5


def radius(cs: float) -> float:
    return (54.4 - 4.48 * cs) * 1.00041


def apply_stacking(objs: list, ar: float, stack_leniency: float) -> None:
    """Algoritmo de apilado de formato >= 6 (mismo que OsuBeatmapProcessor de lazer)."""
    threshold = preempt(ar) * stack_leniency
    for o in objs:
        o.stack = 0

    def dist(ax, ay, bx, by):
        return math.hypot(ax - bx, ay - by)

    for i in range(len(objs) - 1, -1, -1):
        oi = objs[i]
        if oi.stack != 0 or oi.kind == "spinner":
            continue
        n = i
        if oi.kind == "circle":
            while n > 0:
                n -= 1
                on = objs[n]
                if on.kind == "spinner":
                    continue
                if oi.time - on.end_time > threshold:
                    break
                if on.kind == "slider" and dist(on.end_x, on.end_y, oi.x, oi.y) < STACK_DISTANCE:
                    offset = oi.stack - on.stack + 1
                    for j in range(n + 1, i + 1):
                        oj = objs[j]
                        if dist(on.end_x, on.end_y, oj.x, oj.y) < STACK_DISTANCE:
                            oj.stack -= offset
                    break
                if dist(on.x, on.y, oi.x, oi.y) < STACK_DISTANCE:
                    on.stack = oi.stack + 1
                    oi = on
        elif oi.kind == "slider":
            while n > 0:
                n -= 1
                on = objs[n]
                if on.kind == "spinner":
                    continue
                if oi.time - on.time > threshold:
                    break
                if dist(on.end_x, on.end_y, oi.x, oi.y) < STACK_DISTANCE:
                    on.stack = oi.stack + 1
                    oi = on


def playfield_positions(bm: Beatmap, mods: list[str]) -> list[tuple[float, float]]:
    """Posición final de cada objeto: volteo HR + desplazamiento del stack."""
    cs, _, ar = apply_mods(bm, mods)
    if bm.version >= 6:
        apply_stacking(bm.objects, ar, bm.stack_leniency)
    scale = (1.0 - 0.7 * (cs - 5) / 5) / 2
    out = []
    for o in bm.objects:
        x, y = o.x, o.y
        if "HR" in mods:
            y = 384 - y
        off = o.stack * scale * -6.4
        out.append((x + off, y + off))
    return out
