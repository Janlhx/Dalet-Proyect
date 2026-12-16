"""
Protecciones compartidas para todo lo que escribe en Discord.

- Pausa global: cuando Cloudflare bloquea la IP (429 sin JSON), ningún módulo debe seguir enviando,
  porque cada intento fallido suma al límite de peticiones inválidas y alarga el bloqueo.
  `is_paused(bot)` lo consulta y `pause_for_ip_block(bot, e, source)` lo activa.
- Permisos: antes de escribir, comprobar que Dalet puede hacerlo en ese canal. Un 403 también
  cuenta como petición inválida para Cloudflare.
"""
from __future__ import annotations

import logging
import random
import time

import discord

logger = logging.getLogger("dalet.discord_guard")


# ---------------------------------------------------------------------------
# Pausa global por bloqueo de IP
# ---------------------------------------------------------------------------

def is_paused(bot) -> bool:
    """True mientras dura la pausa global tras un bloqueo de IP de Discord."""
    until = getattr(bot, "global_error_cooldown", 0)
    if not isinstance(until, (int, float)):
        return False
    return time.time() < until


async def pause_for_ip_block(bot, exception, source: str = "unknown", origin: str = "discord") -> float:
    """Activa la pausa global por un 429 que llegó como excepción.

    discord.py reintenta en silencio los 429 normales (JSON con cabecera Via);
    solo lanza la excepción cuando falta Via o el cuerpo no es JSON, es decir,
    cuando Cloudflare bloqueó la IP. Por eso todo 429 que llega aquí se trata
    como bloqueo duro: pausa larga y respeto del Retry-After. Devuelve los segundos de pausa.
    """
    previous = getattr(bot, "global_consecutive_429s", 0)
    consecutive = (previous if isinstance(previous, int) else 0) + 1
    bot.global_consecutive_429s = consecutive

    response = getattr(exception, "response", None)
    headers = getattr(response, "headers", None) or {}
    body = str(getattr(exception, "text", "") or "")
    try:
        retry_after = float(headers.get("Retry-After", 0) or 0)
    except (TypeError, ValueError, AttributeError):
        retry_after = 0.0
    try:
        cf_ray = headers.get("CF-Ray")
    except AttributeError:
        cf_ray = None

    text = f"{exception} {body}"
    is_cloudflare = "1015" in text or "Cloudflare" in text or "blocked from accessing" in text
    label = "Cloudflare" if is_cloudflare else "sin cuerpo JSON"

    backoff = min(900 * (2 ** (consecutive - 1)), 3600)
    wait_secs = max(backoff, retry_after) + random.uniform(0, 60)

    logger.error(
        f"Bloqueo de IP de Discord (429, {label}) en {source}. "
        f"Retry-After={retry_after:g} CF-Ray={cf_ray} "
        f"Pausa: {int(wait_secs)}s (consecutivos: {consecutive})"
    )

    # Nunca acortar una pausa ya activa
    until = time.time() + wait_secs
    current = getattr(bot, "global_error_cooldown", 0)
    if not isinstance(current, (int, float)):
        current = 0
    bot.global_error_cooldown = max(current, until)

    try:
        await bot.analytics_repo.log_error(
            "discord_429_ip_block",
            f"Source: {source}. Pausa: {int(wait_secs)}s. Retry-After: {retry_after:g}. "
            f"Consecutivos: {consecutive}",
            f"{origin}.{source}",
            None,
        )
    except Exception:
        pass

    return wait_secs


# ---------------------------------------------------------------------------
# Permisos del canal (no-op en DMs)
# ---------------------------------------------------------------------------

# Canales donde Discord respondió 403 (50013, Missing Permissions) al escribir: no se vuelve a
# intentar durante NO_SEND_BACKOFF_S aunque la caché de permisos diga que sí (overrides recién
# cambiados, timeout del bot, hilo bloqueado...). Cada 403 cuenta como petición inválida.
NO_SEND_BACKOFF_S = 600.0
MISSING_PERMISSIONS = 50013
_no_send_until: dict[int, float] = {}


def mark_no_send(channel_id, seconds: float = NO_SEND_BACKOFF_S, now: float | None = None) -> None:
    if channel_id is None:
        return
    now = time.time() if now is None else now
    if len(_no_send_until) > 5000:
        for cid in [c for c, until in _no_send_until.items() if until <= now]:
            del _no_send_until[cid]
    _no_send_until[int(channel_id)] = now + seconds


def is_send_blocked(channel_id, now: float | None = None) -> bool:
    if channel_id is None:
        return False
    until = _no_send_until.get(int(channel_id))
    if until is None:
        return False
    if (time.time() if now is None else now) >= until:
        _no_send_until.pop(int(channel_id), None)
        return False
    return True


def handle_send_forbidden(exception, channel, source: str = "send") -> bool:
    """Si la excepción es un 403 de Discord, lo registra como WARNING con el canal y devuelve True.

    Con el código 50013 (Missing Permissions) el canal queda sin envíos durante 10 min.
    """
    if getattr(exception, "status", None) != 403:
        return False
    channel_id = getattr(channel, "id", None)
    code = getattr(exception, "code", None)
    if code == MISSING_PERMISSIONS:
        mark_no_send(channel_id)
        logger.warning(
            f"403 sin permisos (50013) en {source}, canal {channel_id}: "
            f"no se escribe ahí durante {int(NO_SEND_BACKOFF_S // 60)} min."
        )
    else:
        logger.warning(f"403 de Discord (código {code}) en {source}, canal {channel_id}: {exception}")
    return True


def _perms(message):
    guild = getattr(message, "guild", None)
    if guild is None:
        return None
    me = getattr(guild, "me", None)
    if me is None:
        return None
    try:
        return message.channel.permissions_for(me)
    except Exception:
        return None


def can_send(message) -> bool:
    if is_send_blocked(getattr(getattr(message, "channel", None), "id", None)):
        return False
    perms = _perms(message)
    if perms is None:
        return True
    if isinstance(message.channel, discord.Thread):
        # Un hilo bloqueado solo admite mensajes de quien puede gestionar hilos
        if getattr(message.channel, "locked", False) and not getattr(perms, "manage_threads", False):
            return False
        return bool(getattr(perms, "send_messages_in_threads", False))
    return bool(getattr(perms, "send_messages", False))


def can_react(message) -> bool:
    perms = _perms(message)
    if perms is None:
        return True
    return bool(getattr(perms, "add_reactions", False)) and bool(getattr(perms, "read_message_history", False))


def can_reply_with_reference(message) -> bool:
    """Responder con referencia (message.reply) exige leer el historial del canal."""
    perms = _perms(message)
    if perms is None:
        return True
    return bool(getattr(perms, "read_message_history", False))
