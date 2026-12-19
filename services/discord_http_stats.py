"""
Instrumentación de las peticiones HTTP que Dalet hace a la API de Discord.

Sirve para saber cuántas peticiones hace el bot y cuáles fallan, porque Cloudflare bloquea
la IP entera si hay más de 10.000 respuestas inválidas (401, 403 o 429) en 10 minutos.

- `install(bot)` envuelve `bot.http.request`: cuenta cada petición por ruta (plantilla sin IDs,
  p. ej. `POST /channels/{channel_id}/messages`) y por resultado ('2xx' o el código de error).
- Un handler sobre el logger `discord.http` cuenta los 429 que discord.py reintenta en silencio
  (esos nunca llegan como excepción, pero también suman al límite de Cloudflare).
- Cada 60 s se escribe una línea INFO con el resumen del último minuto (solo si hubo tráfico) y
  un WARNING si el ritmo o los errores se acercan a lo peligroso.
- `snapshot()` devuelve los números para el dashboard.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections import Counter, deque

import discord

logger = logging.getLogger("dalet.discord_http")

INVALID_KEYS = ("401", "403", "429", "retried_429")
WARN_REQ_PER_SEC = 20.0  # media del último minuto
WARN_INVALID_10M = 300  # 401+403+429+retried_429 en 10 minutos (Cloudflare corta en 10.000)
REPORT_INTERVAL = 60.0

_RETRY_MSG_PREFIX = "We are being rate limited."
_RETRY_MSG_MARK = "Retrying in"
_GLOBAL_MSG_PREFIX = "Global rate limit has been hit"


def normalize_url(url: str) -> str:
    """Convierte una URL real de la API en una plantilla sin IDs ni tokens.

    `https://discord.com/api/v10/channels/123/messages/456/reactions/%E2%9C%85/@me`
    -> `/channels/{id}/messages/{id}/reactions/{emoji}/@me`
    """
    path = str(url or "").split("?", 1)[0]
    m = re.search(r"/api/v\d+(/.*)$", path)
    if m:
        path = m.group(1)
    out: list[str] = []
    prev = ""
    for seg in path.split("/"):
        if not seg:
            out.append(seg)
            continue
        if prev == "reactions":
            seg = "{emoji}"
        elif seg.isdigit():
            seg = "{id}"
        elif len(out) >= 2 and out[-1] == "{id}" and out[-2] in ("webhooks", "interactions"):
            seg = "{token}"
        out.append(seg)
        prev = seg
    return "/".join(out) or "/"


class DiscordHttpStats:
    """Contadores por minuto con un anillo de los últimos 60 minutos."""

    def __init__(self, clock=time.time):
        self._clock = clock
        self._buckets: deque = deque(maxlen=60)

    def _bucket(self, now: float | None = None) -> dict:
        minute = int((self._clock() if now is None else now) // 60)
        if not self._buckets or self._buckets[-1]["minute"] != minute:
            self._buckets.append(
                {
                    "minute": minute,
                    "requests": 0,
                    "status": Counter(),
                    "routes": Counter(),
                    "retried_routes": Counter(),
                    "global": 0,
                }
            )
        return self._buckets[-1]

    # ---------------- registro ----------------
    def record(self, route_key: str, outcome: str, now: float | None = None) -> None:
        b = self._bucket(now)
        b["requests"] += 1
        b["status"][str(outcome)] += 1
        b["routes"][route_key] += 1

    def record_retried_429(self, route_key: str, now: float | None = None) -> None:
        b = self._bucket(now)
        b["status"]["retried_429"] += 1
        b["retried_routes"][route_key] += 1

    def record_global(self, now: float | None = None) -> None:
        self._bucket(now)["global"] += 1

    # ---------------- lectura ----------------
    def _window(self, minutes: int, now: float | None = None, include_current: bool = True) -> list[dict]:
        cur = int((self._clock() if now is None else now) // 60)
        hi = cur if include_current else cur - 1
        lo = hi - minutes + 1
        return [b for b in self._buckets if lo <= b["minute"] <= hi]

    @staticmethod
    def _merge(buckets: list[dict]) -> dict:
        total = {"requests": 0, "status": Counter(), "routes": Counter(), "retried_routes": Counter(), "global": 0}
        for b in buckets:
            total["requests"] += b["requests"]
            total["status"].update(b["status"])
            total["routes"].update(b["routes"])
            total["retried_routes"].update(b["retried_routes"])
            total["global"] += b["global"]
        return total

    def invalid_last(self, minutes: int = 10, now: float | None = None) -> int:
        merged = self._merge(self._window(minutes, now))
        return sum(merged["status"].get(k, 0) for k in INVALID_KEYS)

    def last_minute(self, now: float | None = None) -> dict:
        """El último minuto COMPLETO (el anterior al actual)."""
        return self._merge(self._window(1, now, include_current=False))

    def snapshot(self, now: float | None = None) -> dict:
        minute = self.last_minute(now)
        hour = self._merge(self._window(60, now))
        return {
            "last_minute": {
                "requests": minute["requests"],
                "status": dict(minute["status"]),
            },
            "last_hour": {
                "requests": hour["requests"],
                "status": dict(hour["status"]),
                "global_429": hour["global"],
                "top_routes": hour["routes"].most_common(10),
                "top_retried_routes": hour["retried_routes"].most_common(5),
            },
            "invalid_last_10m": self.invalid_last(10, now),
        }

    def summary_line(self, now: float | None = None) -> str | None:
        """Línea INFO del último minuto completo; None si no hubo tráfico."""
        m = self.last_minute(now)
        retried = m["status"].get("retried_429", 0)
        if m["requests"] == 0 and retried == 0:
            return None
        statuses = " ".join(f"{k}={v}" for k, v in sorted(m["status"].items()) if k != "retried_429")
        top = ", ".join(f"{r} {n}" for r, n in m["routes"].most_common(3)) or "-"
        return (
            f"Discord HTTP 1m: {m['requests']} req | {statuses or '-'} retried429={retried} "
            f"global429={m['global']} | top: {top}"
        )

    def warnings(self, now: float | None = None) -> list[str]:
        out = []
        m = self.last_minute(now)
        rate = (m["requests"] + m["status"].get("retried_429", 0)) / 60.0
        if rate > WARN_REQ_PER_SEC:
            out.append(f"Ritmo alto hacia Discord: {rate:.1f} req/s en el último minuto")
        invalid = self.invalid_last(10, now)
        if invalid > WARN_INVALID_10M:
            out.append(
                f"Muchas respuestas inválidas de Discord: {invalid} (401/403/429) en 10 min "
                f"(Cloudflare bloquea la IP a las 10000)"
            )
        return out


stats = DiscordHttpStats()


class _RateLimitLogHandler(logging.Handler):
    """Cuenta los 429 que discord.py reintenta solo (los avisa por el logger 'discord.http')."""

    def __init__(self, target: DiscordHttpStats | None = None):
        super().__init__(level=logging.WARNING)
        self.target = target

    def emit(self, record: logging.LogRecord) -> None:
        try:
            target = self.target or stats
            msg = str(record.msg)
            if msg.startswith(_RETRY_MSG_PREFIX) and _RETRY_MSG_MARK in msg:
                args = record.args if isinstance(record.args, tuple) else ()
                if len(args) >= 2:
                    target.record_retried_429(f"{args[0]} {normalize_url(args[1])}")
            elif msg.startswith(_GLOBAL_MSG_PREFIX):
                target.record_global()
        except Exception:
            pass  # un handler de logging nunca debe romper la petición


_log_handler: _RateLimitLogHandler | None = None
_reporter_task: asyncio.Task | None = None


def _install_log_handler() -> None:
    global _log_handler
    if _log_handler is None:
        _log_handler = _RateLimitLogHandler()
        logging.getLogger("discord.http").addHandler(_log_handler)


async def _reporter_loop(interval: float = REPORT_INTERVAL) -> None:
    while True:
        await asyncio.sleep(interval)
        try:
            line = stats.summary_line()
            if line:
                logger.info(line)
            for w in stats.warnings():
                logger.warning(w)
        except Exception as e:
            logger.debug(f"Error en el resumen HTTP de Discord: {e}")


def _ensure_reporter() -> None:
    global _reporter_task
    if _reporter_task is not None and not _reporter_task.done():
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return  # sin loop (tests síncronos): no hay resumen periódico
    _reporter_task = loop.create_task(_reporter_loop())


def wrap_http_client(http, target: DiscordHttpStats | None = None) -> None:
    """Envuelve `http.request` para contar cada petición. Idempotente."""
    original = http.request
    if getattr(original, "_dalet_wrapped", False):
        return

    async def request(route, *args, **kwargs):
        sink = target or stats
        key = f"{getattr(route, 'method', '?')} {getattr(route, 'path', '?')}"
        try:
            result = await original(route, *args, **kwargs)
        except discord.HTTPException as e:
            status = getattr(e, "status", None)
            sink.record(key, str(status))
            if status in (401, 403, 429):
                logger.warning(f"Discord HTTP {status} en {key} (code={getattr(e, 'code', None)})")
            raise
        except Exception as e:
            sink.record(key, type(e).__name__)
            raise
        sink.record(key, "2xx")
        return result

    request._dalet_wrapped = True  # type: ignore[attr-defined]
    http.request = request


def install(bot) -> None:
    """Activa la instrumentación en el cliente HTTP del bot (llamar tras crear el bot)."""
    wrap_http_client(bot.http)
    _install_log_handler()
    _ensure_reporter()


def snapshot() -> dict:
    return stats.snapshot()
