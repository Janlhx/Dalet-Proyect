"""Spec-029: lo que pasa DESPUÉS de enviar una tarjeta de /recent o /top (slash y prefijo).

1. Se guardan los hitos de osu! (solo si la cuenta es tuya y la privacidad lo permite).
2. Spec-032: se revisan los logros con los mismos datos; si hay uno nuevo, la tarjeta gana una línea
   "Logro: <nombre>".
3. Se pide la línea de Dalet (frase gratis o de IA barata) y se edita el mensaje UNA vez con todo.

La tarjeta ya se envió antes de llamar a esto, así que nunca se vuelve más lenta.
Cualquier error aquí se ignora: la tarjeta ya está en el canal.
"""

import logging

from handlers.modules.osu_achievements_view import add_unlocked_field
from services.osu_achievements import get_achievement_service
from services.osu_milestones import get_milestone_service
from services.osu_voice import add_line_field, osu_voice
from ui.embed_edit import edit_kwargs

logger = logging.getLogger("dalet.handlers.osu_card_voice")


def _editable_embed(message, fallback):
    """El embed ya enviado (con la imagen adjunta resuelta por Discord) o el original."""
    try:
        if message is not None and message.embeds:
            return message.embeds[0]
    except Exception:
        pass
    return fallback


async def _apply(message, embed, codes: list, line: str | None, lang: str):
    """Edita el mensaje una sola vez: primero la línea del logro, después la de Dalet."""
    if not codes and not line:
        return
    try:
        current = _editable_embed(message, embed)
        # La imagen que mandamos (attachment://...) manda sobre la URL del CDN que devuelve Discord.
        sent_image = getattr(getattr(embed, "image", None), "url", None) or ""
        seen_image = getattr(getattr(current, "image", None), "url", None)
        if current is not embed and str(sent_image).startswith("attachment://"):
            current.set_image(url=sent_image)
        logger.info(
            f"[card-edit] imagen vista={seen_image!r} enviada={sent_image!r} "
            f"adjuntos={[getattr(a, 'filename', '?') for a in getattr(message, 'attachments', []) or []]}"
        )
        if codes:
            add_unlocked_field(current, codes, lang)
        if line:
            add_line_field(current, line)
        await message.edit(**edit_kwargs(message, current))
    except Exception as e:
        logger.debug(f"[Spec-032] no se pudo editar la tarjeta: {e}")


def _track_line(message, server_id, discord_id, line: str, play: dict | None, mode: str) -> None:
    """Spec-030: si varias personas se ríen de su línea en la tarjeta, puede volverse broma interna."""
    try:
        from services.osu_voice import play_facts
        from services.persona.moments import get_moment_service

        context = "osu! card"
        if play:
            f = play_facts(play, mode)
            status = "passed" if f["passed"] else f"failed at {f['completion']:.1f}%"
            context = f"osu! play: {f['title']} [{f['version']}] {f['mods']}, {status}, {f['acc']:.2f}% acc"
        get_moment_service().tracker.register(
            message.id,
            server_id,
            message.channel.id,
            line,
            discord_id,
            context=context,
        )
    except Exception as e:
        logger.debug(f"[Spec-030] no se pudo seguir la línea de osu!: {e}")


async def finish_recent_card(
    bot,
    message,
    embed,
    *,
    discord_id: int,
    server_id,
    queried_username: str,
    server: str,
    mode: str,
    play: dict,
    user_data: dict,
    lang: str,
):
    if message is None:
        return
    osu_user_id = (user_data or {}).get("id")
    top_info = osu_voice.top_info(osu_user_id, mode) if osu_user_id else None
    try:
        await get_milestone_service().observe_recent(
            getattr(bot, "osu_repo", None),
            discord_id,
            server_id,
            queried_username,
            server,
            mode,
            play,
            user_data,
            top_info,
        )
    except Exception as e:
        logger.debug(f"[Spec-029] hitos de /recent fallaron: {e}")
    codes = []
    try:
        codes = await get_achievement_service().observe_play(
            getattr(bot, "osu_repo", None),
            discord_id,
            server_id,
            queried_username,
            server,
            mode,
            play,
            user_data,
        )
    except Exception as e:
        logger.debug(f"[Spec-032] logros de /recent fallaron: {e}")
    line = None
    try:
        total_pp = float(((user_data or {}).get("statistics") or {}).get("pp") or 0.0) or None
        line = await osu_voice.line_for_recent(
            getattr(bot, "nlp_service", None),
            play,
            mode,
            lang,
            (user_data or {}).get("username") or queried_username,
            osu_user_id=osu_user_id,
            total_pp=total_pp,
        )
    except Exception as e:
        logger.debug(f"[Spec-029] línea de /recent falló: {e}")
    await _apply(message, embed, codes, line, lang)
    if line:
        _track_line(message, server_id, discord_id, line, play, mode)


async def finish_top_card(
    bot,
    message,
    embed,
    *,
    discord_id: int,
    server_id,
    queried_username: str,
    server: str,
    mode: str,
    scores: list,
    shown: list,
    user_data: dict,
    lang: str,
    sort_by: str = "pp",
):
    """`scores` = top 100 sin filtrar (para hitos y el top cacheado); `shown` = lo que muestra la tarjeta."""
    if message is None:
        return
    osu_user_id = (user_data or {}).get("id")
    if osu_user_id and server == "bancho":
        osu_voice.remember_top(osu_user_id, mode, scores)
    try:
        await get_milestone_service().observe_top(
            getattr(bot, "osu_repo", None),
            discord_id,
            server_id,
            queried_username,
            server,
            mode,
            scores,
            user_data,
        )
    except Exception as e:
        logger.debug(f"[Spec-029] hitos de /top fallaron: {e}")
    codes = []
    try:
        codes = await get_achievement_service().observe_top(
            getattr(bot, "osu_repo", None),
            discord_id,
            server_id,
            queried_username,
            server,
            mode,
            scores,
            user_data,
        )
    except Exception as e:
        logger.debug(f"[Spec-032] logros de /top fallaron: {e}")
    line = None
    try:
        line = await osu_voice.line_for_top(
            getattr(bot, "nlp_service", None),
            shown,
            mode,
            lang,
            (user_data or {}).get("username") or queried_username,
            osu_user_id=osu_user_id,
            sort_by=sort_by,
        )
    except Exception as e:
        logger.debug(f"[Spec-029] línea de /top falló: {e}")
    await _apply(message, embed, codes, line, lang)
    if line:
        _track_line(message, server_id, discord_id, line, None, mode)


async def finish_profile_card(
    bot,
    message,
    embed,
    *,
    discord_id: int,
    server_id,
    queried_username: str,
    server: str,
    mode: str,
    user_data: dict,
    lang: str,
):
    """Spec-032: /op solo revisa logros de perfil (pp total y rank global). Sin línea de Dalet."""
    if message is None:
        return
    codes = []
    try:
        codes = await get_achievement_service().observe_stats(
            getattr(bot, "osu_repo", None),
            discord_id,
            server_id,
            queried_username,
            server,
            mode,
            user_data,
        )
    except Exception as e:
        logger.debug(f"[Spec-032] logros de /op fallaron: {e}")
    await _apply(message, embed, codes, None, lang)
