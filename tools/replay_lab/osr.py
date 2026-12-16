"""Lectura segura de un .osr (Spec-032, fase 0).

- La cabecera y los frames los lee `osrparse` (librería de dev, ver requirements-dev.txt).
- Antes, este módulo recorre el archivo a mano para: (1) comprobar que la descompresión LZMA no
  explote (límite de salida, anti "bomba de compresión") y (2) leer el bloque extra de lazer
  (versión >= 30000001), que osrparse no lee. Formato según `LegacyScoreDecoder.cs` de ppy/osu.
"""
import json
import lzma
import struct
from dataclasses import dataclass, field

FIRST_LAZER_VERSION = 30000001
MAX_DECOMPRESSED = 30 * 1024 * 1024  # 30 MB
MAX_FRAMES = 300_000
TARGET_PRACTICE_BIT = 1 << 23


class OsrError(ValueError):
    pass


class _Reader:
    def __init__(self, data: bytes):
        self.data, self.pos = data, 0

    def take(self, n: int) -> bytes:
        if n < 0 or self.pos + n > len(self.data):
            raise OsrError("archivo truncado")
        out = self.data[self.pos:self.pos + n]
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
        raise OsrError(f"la descompresión supera el límite de {cap // (1024 * 1024)} MB")
    return out


@dataclass
class OsrInfo:
    mode: int
    version: int
    beatmap_md5: str
    player: str
    counts: dict
    max_combo: int
    perfect: bool
    mods: int
    file_size: int
    frames_text_size: int
    lazer: dict | None = None
    frames: list = field(default_factory=list)  # (t_ms, x, y, keys) con tiempo absoluto
    frames_text: str = ""
    reader: str = "osrparse"

    @property
    def is_lazer(self) -> bool:
        return self.version >= FIRST_LAZER_VERSION


def scan(data: bytes) -> OsrInfo:
    """Valida y lee lo que osrparse no lee (bloque de lazer)."""
    r = _Reader(data)
    mode = r.u8()
    version = r.i32()
    md5 = r.string(64)
    player = r.string(64)
    r.string(64)  # md5 del replay
    c300, c100, c50, geki, katu, miss = (r.i16() for _ in range(6))
    r.i32()  # score
    combo = r.i16()
    perfect = bool(r.u8())
    mods = r.i32()
    r.string(1 << 20)  # gráfica de vida
    r.i64()  # timestamp
    n = r.i32()
    if n < 0 or n > len(data):
        raise OsrError("tamaño de datos del replay inválido")
    frames_text = lzma_capped(r.take(n))
    r.i64()  # id del puntaje online
    if mods & TARGET_PRACTICE_BIT:
        r.take(8)
    lazer = None
    if version >= FIRST_LAZER_VERSION and r.pos < len(data):
        ln = r.i32()
        if ln > 0:
            raw = lzma_capped(r.take(ln), cap=2 * 1024 * 1024)
            try:
                lazer = json.loads(raw.decode("utf-8"))
            except ValueError as e:
                raise OsrError(f"bloque de lazer ilegible: {e}") from e
    return OsrInfo(
        mode=mode, version=version, beatmap_md5=md5, player=player,
        counts={"300": c300, "100": c100, "50": c50, "geki": geki, "katu": katu, "miss": miss},
        max_combo=combo, perfect=perfect, mods=mods, file_size=len(data), frames_text_size=len(frames_text),
        lazer=lazer, frames_text=frames_text.decode("ascii", errors="replace"),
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
    for i, ev in enumerate(events):
        parts = ev.split("|")
        if len(parts) < 4:
            continue
        w, x, y, z = float(parts[0]), float(parts[1]), float(parts[2]), int(float(parts[3]))
        if w == -12345 and i == len(events) - 1:
            continue  # semilla RNG
        t += w
        if i < 2 and x == 256 and y == -500:
            continue  # frames de relleno
        if w < 0:
            continue
        frames.append((t, x, y, z))
        if len(frames) > MAX_FRAMES:
            raise OsrError("demasiados frames")
    return frames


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


# -- mods -----------------------------------------------------------------------
MOD_BITS = {
    "NF": 1, "EZ": 2, "TD": 4, "HD": 8, "HR": 16, "SD": 32, "DT": 64, "RX": 128, "HT": 256,
    "NC": 512, "FL": 1024, "AT": 2048, "SO": 4096, "AP": 8192, "PF": 16384, "V2": 1 << 29,
    "CN": 1 << 22, "TP": TARGET_PRACTICE_BIT,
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
        "300": int(stats.get("great") or 0), "100": int(stats.get("ok") or 0),
        "50": int(stats.get("meh") or 0), "miss": int(stats.get("miss") or 0),
    }
