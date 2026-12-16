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
    perms = _perms(message)
    if perms is None:
        return True
    if isinstance(message.channel, discord.Thread):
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
