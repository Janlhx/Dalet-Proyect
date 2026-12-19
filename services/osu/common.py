"""Piezas compartidas de services/osu_service.py (Spec-034 fase 2)."""

import asyncio
import logging
import time
from collections import OrderedDict

import httpx

try:
    from cachetools import TTLCache
except ImportError:

    class TTLCache(OrderedDict):
        """Fallback LRU+TTL acotado en stdlib cuando cachetools no está instalado en el entorno."""

        def __init__(self, maxsize: int = 128, ttl: float = 3600):
            super().__init__()
            self._maxsize = max(1, int(maxsize))
            self._ttl = float(ttl)
            self._expiry: dict = {}

        def _purge(self):
            now = time.monotonic()
            expired = [k for k, exp in self._expiry.items() if now >= exp]
            for k in expired:
                self._expiry.pop(k, None)
                OrderedDict.pop(self, k, None)

        def __contains__(self, key) -> bool:
            self._purge()
            return super().__contains__(key)

        def __getitem__(self, key):
            self._purge()
            val = super().__getitem__(key)
            self.move_to_end(key)
            return val

        def get(self, key, default=None):
            self._purge()
            if super().__contains__(key):
                val = super().__getitem__(key)
                self.move_to_end(key)
                return val
            return default

        def __setitem__(self, key, value):
            self._purge()
            super().__setitem__(key, value)
            self._expiry[key] = time.monotonic() + self._ttl
            self.move_to_end(key)
            while len(self) > self._maxsize:
                old_key, _ = self.popitem(last=False)
                self._expiry.pop(old_key, None)


try:
    import rosu_pp_py as rp
except ImportError:
    rp = None


logger = logging.getLogger("dalet.services.osu")


class OsuUserNotFoundError(ValueError):
    """Se lanza cuando el jugador solicitado no existe en el servidor de osu! indicado."""


class OsuRateLimitedError(RuntimeError):
    """Spec-016: la API de osu! siguió devolviendo 429 tras agotar los reintentos."""

    def __init__(self, endpoint: str, retry_after: float | None = None):
        super().__init__(f"osu! API rate limited on '{endpoint}' (retry_after={retry_after})")
        self.endpoint = endpoint
        self.retry_after = retry_after


class _RateLimiter:
    """
    Spec-016: token bucket global para la API v2 de osu!.
    La guía de osu! pide no pasar de ~60 peticiones/minuto sostenidas; dejamos ráfagas cortas
    pero repartimos el resto en el tiempo en vez de golpear la API de golpe.
    """

    def __init__(self, per_minute: int = 60, burst: int = 20):
        self.rate = max(1, per_minute) / 60.0
        self.capacity = max(1, burst)
        self.tokens = float(self.capacity)
        self.updated = time.monotonic()
        self._lock = asyncio.Lock()

    async def acquire(self):
        async with self._lock:
            while True:
                now = time.monotonic()
                self.tokens = min(self.capacity, self.tokens + (now - self.updated) * self.rate)
                self.updated = now
                if self.tokens >= 1:
                    self.tokens -= 1
                    return
                await asyncio.sleep((1 - self.tokens) / self.rate)


def _retry_after_seconds(resp: "httpx.Response", attempt: int) -> float:
    """Lee Retry-After (segundos) o usa backoff exponencial 1s, 2s, 4s (tope 30s)."""
    raw = resp.headers.get("Retry-After") if resp is not None else None
    try:
        val = float(raw) if raw is not None else 0.0
    except (TypeError, ValueError):
        val = 0.0
    if val <= 0:
        val = float(2 ** (attempt - 1))
    return min(val, 30.0)


MOD_BITFLAGS = [
    (1, "NF"),
    (2, "EZ"),
    (8, "HD"),
    (16, "HR"),
    (32, "SD"),
    (64, "DT"),
    (128, "RX"),
    (256, "HT"),
    (512, "NC"),
    (1024, "FL"),
    (2048, "AT"),
    (4096, "SO"),
    (8192, "AP"),
    (16384, "PF"),
    (32768, "4K"),
    (65536, "5K"),
    (131072, "6K"),
    (262144, "7K"),
    (524288, "8K"),
    (1048576, "FI"),
    (2097152, "RD"),
    (16777216, "9K"),
    (536870912, "V2"),
    (1073741824, "MR"),
]


def decode_mods_bitmask(mods_val) -> list[str]:
    """Convierte un entero bitwise de mods de osu! (usado por Akatsuki y Gatari) en una lista de acrónimos."""
    if isinstance(mods_val, list):
        return [m if isinstance(m, str) else str(m.get("acronym", "")) for m in mods_val if m]
    try:
        bits = int(mods_val or 0)
    except Exception:
        return []
    if bits <= 0:
        return []

    mods = []
    for flag, name in MOD_BITFLAGS:
        if bits & flag:
            mods.append(name)
    if "NC" in mods and "DT" in mods:
        mods.remove("DT")
    if "PF" in mods and "SD" in mods:
        mods.remove("SD")
    return mods


_DEFAULT_SPEED = {"DT": 1.5, "NC": 1.5, "HT": 0.75, "DC": 0.75}


def mods_text(mods_val, empty: str = "None") -> str:
    """Mods como texto compacto ("HDDT", "DT(1.2x)HD") para el chat y las herramientas de la IA.

    Acepta el formato lazer de la API v2 ({"acronym": "DT", "settings": {"speed_change": 1.2}}),
    acrónimos sueltos y el bitmask de Akatsuki/Gatari. Omite CL (Classic), que no aporta nada.
    """
    if not isinstance(mods_val, list):
        acronyms = decode_mods_bitmask(mods_val)
        return "".join(a for a in acronyms if a != "CL") or empty
    parts = []
    for m in mods_val:
        if not m:
            continue
        acr = decode_mods_bitmask([m])
        acr = acr[0].strip().upper() if acr else ""
        if not acr or acr == "CL":
            continue
        settings = m.get("settings") if isinstance(m, dict) else None
        speed = settings.get("speed_change") if isinstance(settings, dict) else None
        if speed is not None and acr in _DEFAULT_SPEED:
            try:
                speed = float(speed)
                if abs(speed - _DEFAULT_SPEED[acr]) >= 0.005:
                    acr = f"{acr}({speed:g}x)"
            except (TypeError, ValueError):
                pass
        parts.append(acr)
    return "".join(parts) or empty


def parse_song_name(song_name: str) -> tuple[str, str, str]:
    """Separa 'Artist - Title [Version]' de Akatsuki/Gatari en (artist, title, version)."""
    s = (song_name or "Unknown - Unknown [Normal]").strip()
    version = "Normal"
    if s.endswith("]") and "[" in s:
        idx = s.rfind("[")
        version = s[idx + 1 : -1].strip() or "Normal"
        s = s[:idx].strip()
    if " - " in s:
        artist, title = s.split(" - ", 1)
        return artist.strip(), title.strip(), version
    return "", s, version
