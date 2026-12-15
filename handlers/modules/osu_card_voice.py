"""Spec-029: lo que pasa DESPUÉS de enviar una tarjeta de /recent o /top (slash y prefijo).

1. Se guardan los hitos de osu! (solo si la cuenta es tuya y la privacidad lo permite).
2. Se pide la línea de Dalet (frase gratis o de IA barata) y se edita el mensaje para agregarla.

La tarjeta ya se envió antes de llamar a esto, así que nunca se vuelve más lenta.
Cualquier error aquí se ignora: la tarjeta ya está en el canal.
"""
import logging

from services.osu_milestones import get_milestone_service
from services.osu_voice import add_line_field, osu_voice

logger = logging.getLogger("dalet.handlers.osu_card_voice")


def _editable_embed(message, fallback):
    """El embed ya enviado (con la imagen adjunta resuelta por Discord) o el original."""
    try:
        if message is not None and message.embeds:
            return message.embeds[0]
    except Exception:
        pass
    return fallback


async def finish_recent_card(
    bot, message, embed, *, discord_id: int, server_id, queried_username: str, server: str,
    mode: str, play: dict, user_data: dict, lang: str,
):
    if message is None:
        return
    osu_user_id = (user_data or {}).get("id")
    top_info = osu_voice.top_info(osu_user_id, mode) if osu_user_id else None
    try:
        await get_milestone_service().observe_recent(
            getattr(bot, "osu_repo", None), discord_id, server_id, queried_username, server, mode,
            play, user_data, top_info,
        )
    except Exception as e:
        logger.debug(f"[Spec-029] hitos de /recent fallaron: {e}")
    try:
        total_pp = float(((user_data or {}).get("statistics") or {}).get("pp") or 0.0) or None
        line = await osu_voice.line_for_recent(
            getattr(bot, "nlp_service", None), play, mode, lang,
            (user_data or {}).get("username") or queried_username, osu_user_id=osu_user_id, total_pp=total_pp,
        )
        if line:
            await message.edit(embed=add_line_field(_editable_embed(message, embed), line))
    except Exception as e:
        logger.debug(f"[Spec-029] línea de /recent falló: {e}")


async def finish_top_card(
    bot, message, embed, *, discord_id: int, server_id, queried_username: str, server: str,
    mode: str, scores: list, shown: list, user_data: dict, lang: str, sort_by: str = "pp",
):
    """`scores` = top 100 sin filtrar (para hitos y el top cacheado); `shown` = lo que muestra la tarjeta."""
    if message is None:
        return
    osu_user_id = (user_data or {}).get("id")
    if osu_user_id and server == "bancho":
        osu_voice.remember_top(osu_user_id, mode, scores)
    try:
        await get_milestone_service().observe_top(
            getattr(bot, "osu_repo", None), discord_id, server_id, queried_username, server, mode,
            scores, user_data,
        )
    except Exception as e:
        logger.debug(f"[Spec-029] hitos de /top fallaron: {e}")
    try:
        line = await osu_voice.line_for_top(
            getattr(bot, "nlp_service", None), shown, mode, lang,
            (user_data or {}).get("username") or queried_username, osu_user_id=osu_user_id, sort_by=sort_by,
        )
        if line:
            await message.edit(embed=add_line_field(_editable_embed(message, embed), line))
    except Exception as e:
        logger.debug(f"[Spec-029] línea de /top falló: {e}")
