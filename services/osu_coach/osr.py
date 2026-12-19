"""Lectura segura de un .osr (Spec-032).

Sin dependencias externas: el archivo se recorre a mano con las reglas del formato oficial y de
`LegacyScoreDecoder.cs` de ppy/osu (bloque extra de lazer, versión >= 30000001).

Protecciones (sección 11.1 de la spec):
- tamaño máximo del archivo (lo comprueba también el comando antes de descargar);
- strings con longitud máxima;
- LZMA con límite de salida (`max_length`) contra bombas de compresión, y máximo de frames;
- el bloque de lazer también con límite.
"""

import json
import lzma
import struct
from dataclasses import dataclass, field

FIRST_LAZER_VERSION = 30000001
MAX_FILE_BYTES = 3 * 1024 * 1024  # 3 MB (el replay más grande de la fase 0 pesó 130 KB)
MAX_DECOMPRESSED = 30 * 1024 * 1024  # 30 MB
MAX_LAZER_BLOCK = 2 * 1024 * 1024
MAX_FRAMES = 300_000
TARGET_PRACTICE_BIT = 1 << 23


class OsrError(ValueError):
    """Archivo inválido. `code` es la clave de texto que ve el usuario (coach.err.<code>)."""

    def __init__(self, message: str, code: str = "corrupt"):
        super().__init__(message)
        self.code = code


class _Reader:
    def __init__(self, data: bytes):
        self.data, self.pos = data, 0

    def take(self, n: int) -> bytes:
        if n < 0 or self.pos + n > len(self.data):
            raise OsrError("archivo truncado")
        out = self.data[self.pos : self.pos + n]
        self.pos += n
        return out

    def u8(self):
        return self.take(1)[0]

    def i16(self):
        return struct.unpack("<h", self.take(2))[0]

    def i32(self):
        return struct.unpack("<i", self.take(4))[0]

    def i64(self):
        return struct.unpack("<q", self.take(8))[0]

    def uleb(self):
        result = shift = 0
        while True:
            b = self.u8()
            result |= (b & 0x7F) << shift
            if not b & 0x80:
                return result
            shift += 7
            if shift > 35:
                raise OsrError("longitud de string inválida")

    def string(self, max_len: int = 4096) -> str:
        flag = self.u8()
        if flag == 0x00:
            return ""
        if flag != 0x0B:
            raise OsrError(f"string mal formado (0x{flag:02x})")
        n = self.uleb()
        if n > max_len:
            raise OsrError("string demasiado largo")
        return self.take(n).decode("utf-8", errors="replace")


def lzma_capped(data: bytes, cap: int = MAX_DECOMPRESSED) -> bytes:
    """Descomprime LZMA "alone" (el formato de osu!) sin pasar de `cap` bytes."""
    d = lzma.LZMADecompressor(format=lzma.FORMAT_AUTO)
    try:
        out = d.decompress(data, max_length=cap)
    except lzma.LZMAError as e:
        raise OsrError(f"LZMA inválido: {e}") from e
    if len(out) >= cap and not d.eof:
        raise OsrError(f"la descompresión supera el límite de {cap // (1024 * 1024)} MB", code="too_big")
    return out


@dataclass
class OsrInfo:
    mode: int
    version: int
    beatmap_md5: str
    player: str
    replay_md5: str
    counts: dict
    score: int
    max_combo: int
    perfect: bool
    mods: int
    life: list  # [(tiempo ms, vida 0..1)]
    timestamp_ticks: int
    online_id: int
    file_size: int
    frames_text_size: int
    lazer: dict | None = None
    frames: list = field(default_factory=list)  # (t_ms, x, y, keys) con tiempo absoluto
    frames_text: str = ""

    @property
    def is_lazer(self) -> bool:
        return self.version >= FIRST_LAZER_VERSION


def _life_graph(text: str) -> list:
    out = []
    for part in text.split(","):
        if "|" not in part:
            continue
        a, b = part.split("|", 1)
        try:
            out.append((float(a), max(0.0, min(1.0, float(b)))))
        except ValueError:
            continue
    out.sort(key=lambda p: p[0])
    return out


def scan(data: bytes) -> OsrInfo:
    """Valida y lee la cabecera, los frames (texto) y el bloque de lazer."""
    if len(data) > MAX_FILE_BYTES:
        raise OsrError("archivo demasiado grande", code="too_big")
    r = _Reader(data)
    mode = r.u8()
    version = r.i32()
    if not (20000000 <= version <= 99999999):
        raise OsrError("versión de cliente inválida")
    md5 = r.string(64)
    player = r.string(64)
    replay_md5 = r.string(64)
    c300, c100, c50, geki, katu, miss = (r.i16() for _ in range(6))
    score = r.i32()
    combo = r.i16()
    perfect = bool(r.u8())
    mods = r.i32()
    life = _life_graph(r.string(1 << 20))
    ticks = r.i64()
    n = r.i32()
    if n < 0 or n > len(data):
        raise OsrError("tamaño de datos del replay inválido")
    frames_text = lzma_capped(r.take(n))
    online_id = r.i64()
    if mods & TARGET_PRACTICE_BIT:
        r.take(8)
    lazer = None
    if version >= FIRST_LAZER_VERSION and r.pos < len(data):
        ln = r.i32()
        if ln > 0:
            raw = lzma_capped(r.take(ln), cap=MAX_LAZER_BLOCK)
            try:
                lazer = json.loads(raw.decode("utf-8"))
            except ValueError as e:
                raise OsrError(f"bloque de lazer ilegible: {e}") from e
            if not isinstance(lazer, dict):
                lazer = None
    if min(c300, c100, c50, miss, combo) < 0 or len(md5) != 32:
        raise OsrError("cabecera incoherente")
    return OsrInfo(
        mode=mode,
        version=version,
        beatmap_md5=md5.lower(),
        player=player,
        replay_md5=replay_md5,
        counts={"300": c300, "100": c100, "50": c50, "geki": geki, "katu": katu, "miss": miss},
        score=score,
        max_combo=combo,
        perfect=perfect,
        mods=mods,
        life=life,
        timestamp_ticks=ticks,
        online_id=online_id,
        file_size=len(data),
        frames_text_size=len(frames_text),
        lazer=lazer,
        frames_text=frames_text.decode("ascii", errors="replace"),
    )


def parse_frames(text: str) -> list:
    """Frames 'w|x|y|z' con tiempo acumulado, con las mismas reglas que LegacyScoreDecoder de lazer:

    - el tiempo se acumula ANTES de descartar nada (osrparse 7.0.1 descarta los frames de relleno
      256|-500 sin sumar su tiempo, y eso corre todo el replay unos cientos de ms);
    - los frames con tiempo negativo se saltan, pero su tiempo cuenta;
    - acepta tiempos con decimales (algunos replays de lazer; osrparse hace int() y falla).
    """
    frames, t = [], 0.0
    events = [e for e in text.rstrip(",").split(",") if e]
    if len(events) > MAX_FRAMES + 10:
        raise OsrError("demasiados frames", code="too_big")
    for i, ev in enumerate(events):
        parts = ev.split("|")
        if len(parts) < 4:
            continue
        try:
            w, x, y, z = float(parts[0]), float(parts[1]), float(parts[2]), int(float(parts[3]))
        except ValueError:
            continue
        if w == -12345 and i == len(events) - 1:
            continue  # semilla RNG
        t += w
        if i < 2 and x == 256 and y == -500:
            continue  # frames de relleno
        if w < 0:
            continue
        frames.append((t, x, y, z))
    return frames


def parse(data: bytes) -> OsrInfo:
    """Lee todo el replay (cabecera + frames). Lanza OsrError si algo no cuadra."""
    info = scan(data)
    info.frames = parse_frames(info.frames_text)
    info.frames_text = ""  # ya no hace falta: liberar memoria
    return info


# -- mods -----------------------------------------------------------------------
MOD_BITS = {
    "NF": 1,
    "EZ": 2,
    "TD": 4,
    "HD": 8,
    "HR": 16,
    "SD": 32,
    "DT": 64,
    "RX": 128,
    "HT": 256,
    "NC": 512,
    "FL": 1024,
    "AT": 2048,
    "SO": 4096,
    "AP": 8192,
    "PF": 16384,
    "V2": 1 << 29,
    "CN": 1 << 22,
    "TP": TARGET_PRACTICE_BIT,
}
# Lo que el coach no analiza (sección 5): no juega una persona, o cambia lo que se mide.
REJECTED_MODS = {"RX", "AP", "AT", "CN", "TP", "AU", "SO"}
# Mods de lazer que el juez entiende (los demás: se rechaza con un mensaje claro)
SUPPORTED_LAZER_MODS = {
    "NM",
    "NF",
    "EZ",
    "HD",
    "HR",
    "SD",
    "PF",
    "DT",
    "NC",
    "HT",
    "DC",
    "FL",
    "CL",
    "TD",
    "MR",
    "SV2",
    "V2",
    "BL",
}


def mod_list(info: OsrInfo) -> list[str]:
    """Acrónimos de mods. Si hay bloque de lazer, manda ese (trae CL y velocidades personalizadas)."""
    if info.lazer and isinstance(info.lazer.get("mods"), list):
        return [str(m.get("acronym", "")).upper() for m in info.lazer["mods"] if isinstance(m, dict)]
    out = [k for k, bit in MOD_BITS.items() if info.mods & bit]
    if "NC" in out and "DT" in out:
        out.remove("DT")
    if "PF" in out and "SD" in out:
        out.remove("SD")
    return out


def unsupported_mods(info: OsrInfo) -> list[str]:
    """Mods que hacen que el coach no analice el replay (vacío = se puede)."""
    mods = set(mod_list(info))
    bad = mods & REJECTED_MODS
    if info.lazer:
        bad |= {m for m in mods if m not in SUPPORTED_LAZER_MODS}
        for m in info.lazer.get("mods") or []:
            if not isinstance(m, dict):
                continue
            settings = m.get("settings") or {}
            # Ajustes que cambian el mapa (CS/OD/AR personalizados en DA, etc.) quedan fuera
            if str(m.get("acronym", "")).upper() in ("EZ", "HR", "DT", "NC", "HT", "DC") and set(settings) - {
                "speed_change",
                "adjust_pitch",
                "retries",
            }:
                bad.add(str(m.get("acronym", "")).upper())
    return sorted(bad)


def clock_rate(info: OsrInfo) -> float:
    if info.lazer and isinstance(info.lazer.get("mods"), list):
        for m in info.lazer["mods"]:
            if not isinstance(m, dict):
                continue
            ac = str(m.get("acronym", "")).upper()
            speed = (m.get("settings") or {}).get("speed_change")
            if ac in ("DT", "NC"):
                return float(speed or 1.5)
            if ac in ("HT", "DC"):
                return float(speed or 0.75)
        return 1.0
    mods = mod_list(info)
    if "DT" in mods or "NC" in mods:
        return 1.5
    if "HT" in mods:
        return 0.75
    return 1.0


def lazer_counts(info: OsrInfo) -> dict | None:
    """Conteos de lazer (great/ok/meh/miss) si vienen en el bloque extra."""
    stats = (info.lazer or {}).get("statistics")
    if not isinstance(stats, dict):
        return None
    return {
        "300": int(stats.get("great") or 0),
        "100": int(stats.get("ok") or 0),
        "50": int(stats.get("meh") or 0),
        "miss": int(stats.get("miss") or 0),
    }


def header_counts(info: OsrInfo) -> dict:
    """Los conteos que el juego guardó (la verdad para la tarjeta). En lazer, los del bloque extra."""
    return lazer_counts(info) or {k: info.counts[k] for k in ("300", "100", "50", "miss")}


# Pesos de lazer para la precisión (HitResult de osu!standard; los bonus no cuentan)
_LAZER_ACC_WEIGHTS = {
    "great": 300,
    "ok": 100,
    "meh": 50,
    "miss": 0,
    "large_tick_hit": 30,
    "large_tick_miss": 0,
    "small_tick_hit": 10,
    "small_tick_miss": 0,
    "slider_tail_hit": 150,
}


def accuracy(info: OsrInfo) -> float:
    """Precisión en % como la muestra el juego: lazer (con ticks y colas) o la fórmula de stable."""
    stats = (info.lazer or {}).get("statistics")
    max_stats = (info.lazer or {}).get("maximum_statistics")
    if isinstance(stats, dict) and isinstance(max_stats, dict) and "CL" not in mod_list(info):
        got = sum(_LAZER_ACC_WEIGHTS.get(k, 0) * int(v or 0) for k, v in stats.items())
        top = sum(_LAZER_ACC_WEIGHTS.get(k, 0) * int(v or 0) for k, v in max_stats.items())
        if top > 0:
            return round(100.0 * got / top, 2)
    c = header_counts(info)
    total = c["300"] + c["100"] + c["50"] + c["miss"]
    if total <= 0:
        return 0.0
    return round(100.0 * (300 * c["300"] + 100 * c["100"] + 50 * c["50"]) / (300 * total), 2)


def is_failed(info: OsrInfo) -> bool:
    return str((info.lazer or {}).get("rank", "")).upper() == "F"
