"""Acciones de osu! compartidas por los comandos slash (/) y de prefijo (d.) — Spec-034 fase 1.

Antes cada comando repetía la misma cadena en dos archivos (buscar jugador, pedir scores, filtrar,
calcular pp, armar el embed, voz de Dalet) y las dos copias se iban separando con el tiempo.
Ahora el trabajo vive aquí una sola vez y los comandos son "adaptadores": leen sus argumentos,
llaman a la acción y envían el resultado por su canal (interaction.followup o ctx.send).

Una acción no sabe si la llamó un slash o un prefijo y no envía nada: devuelve un CardReply.
Los errores inesperados (red, jugador inexistente) se propagan para que cada adaptador responda
con su mensaje de error de siempre.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import discord

from handlers.dalet_osu_presenter import OsuPresenter
from handlers.modules.osu_card_voice import finish_profile_card, finish_recent_card, finish_top_card
from ui.atoms import DaletAtoms
from ui.locales import t

logger = logging.getLogger("dalet.handlers.osu_actions")

RECENT_FILTERS = ("last", "best", "pass")
TOP_SORTS = ("pp", "recent", "acc")
SNAPSHOT_COOLDOWN_S = 180

# discord_id -> última vez que se guardó un snapshot diario (compartido por / y d.)
_snapshot_cooldowns: dict[int, float] = {}


@dataclass
class CardReply:
    """Lo que el adaptador debe enviar.

    - `text`: aviso corto (sin plays, filtro vacío). Si está, no hay embed ni finish.
    - `embed` / `file`: la tarjeta.
    - `finish(msg)`: pasos que van después de enviar (snapshot, hitos y línea de Dalet, que editan el mensaje).
    """

    text: str | None = None
    embed: discord.Embed | None = None
    file: discord.File | None = None
    finish: Callable[[discord.Message], Awaitable[None]] | None = None


def _notice(key: str, lang: str, **kwargs) -> CardReply:
    return CardReply(text=f"{DaletAtoms.GLYPH_POINTER} {t(key, lang, **kwargs)}")


async def sync_snapshot(
    bot, discord_id: int, queried_username: str, user_data: dict, mode: str = "osu", server: str = "bancho"
) -> None:
    """Si el usuario consultó su propia cuenta de Bancho, actualiza sus stats cacheadas y el snapshot diario.

    Alimenta /rank y /progress. El snapshot tiene un cooldown de 3 min por usuario para no gastar escrituras.
    """
    if server != "bancho":
        return
    try:
        linked = await bot.osu_repo.get_linked_username(discord_id, server="bancho")
        if not linked or linked.lower() != queried_username.lower():
            return

        stats = user_data.get("statistics", {}) or {}
        pp = float(stats.get("pp", 0.0) or 0.0)
        global_rank = stats.get("global_rank")
        country_rank = stats.get("country_rank")
        accuracy = float(stats.get("hit_accuracy", 0.0) or 0.0)
        queried_mode = (mode or user_data.get("playmode", "osu") or "osu").lower().strip()

        await bot.osu_repo.update_cached_stats(
            discord_id, user_data["username"], pp, global_rank, country_rank, accuracy, mode=queried_mode
        )

        now = time.time()
        if now - _snapshot_cooldowns.get(discord_id, 0) >= SNAPSHOT_COOLDOWN_S:
            await bot.analytics_repo.record_osu_snapshot(
                discord_id, pp, global_rank, country_rank, accuracy, queried_mode
            )
            _snapshot_cooldowns[discord_id] = now
    except Exception as e:
        logger.debug(f"[OsuSnapshot] Error no crítico: {e}")


async def profile_card(
    bot,
    *,
    username: str,
    mode: str,
    server: str,
    lang: str,
    discord_id: int,
    server_id: int | None,
) -> CardReply:
    """Perfil de osu! (/op y d.op)."""
    user = await bot.osu_service.get_user(username, mode, server=server)
    embed = OsuPresenter.build_profile_card(user, mode, lang=lang)

    async def finish(msg: discord.Message) -> None:
        await sync_snapshot(bot, discord_id, username, user, mode=mode, server=server)
        # Spec-032: logros de perfil (pp total, rank) si es tu cuenta vinculada
        await finish_profile_card(
            bot,
            msg,
            embed,
            discord_id=discord_id,
            server_id=server_id,
            queried_username=username,
            server=server,
            mode=mode,
            user_data=user,
            lang=lang,
        )

    return CardReply(embed=embed, finish=finish)


async def recent_card(
    bot,
    *,
    username: str,
    mode: str,
    filter_by: str,
    mods: str | None,
    server: str,
    lang: str,
    discord_id: int,
    server_id: int | None,
    channel_id: int | None,
    default_filter: str = "last",
) -> CardReply:
    """Última jugada con filtros last/best/pass y mods (/recent, d.rs, d.rp)."""
    osu = bot.osu_service
    if filter_by not in RECENT_FILTERS:
        filter_by = default_filter

    user = await osu.get_user(username, mode, server=server)
    fetch_limit = 50 if (filter_by != "last" or mods) else 1
    include_fails = 0 if filter_by == "pass" else 1
    recent = await osu.get_user_recent_scores(
        user["id"], mode, limit=fetch_limit, include_fails=include_fails, server=server
    )
    if not recent:
        return _notice("osu.no_recent", lang, username=username, mode=mode)

    filtered = OsuPresenter.filter_recent_scores(recent, filter_by=filter_by, mods_filter=mods)
    if not filtered:
        return _notice("osu.no_recent_filtered", lang, username=username, mode=mode)

    play = filtered[0]
    await osu.enrich_scores_with_attributes([play], mode=mode)
    if hasattr(osu, "enrich_scores_with_pp"):
        await osu.enrich_scores_with_pp([play], mode=mode, max_maps=1)

    # Recuerda el mapa del canal para que d.c / d.m sin argumentos sepan de qué mapa hablas.
    beatmap = play.get("beatmap") or {}
    if beatmap.get("id") and channel_id and hasattr(osu, "remember_channel_map"):
        osu.remember_channel_map(channel_id, int(beatmap["id"]), mode)

    embed = OsuPresenter.build_recent_card(
        user.get("username", username),
        mode,
        play,
        user_data=user,
        lang=lang,
        filter_by=filter_by,
        mods_filter=mods,
    )

    async def finish(msg: discord.Message) -> None:
        # Spec-029: hitos + línea de Dalet (edita el mensaje ya enviado)
        await finish_recent_card(
            bot,
            msg,
            embed,
            discord_id=discord_id,
            server_id=server_id,
            queried_username=username,
            server=server,
            mode=mode,
            play=play,
            user_data=user,
            lang=lang,
        )

    return CardReply(embed=embed, finish=finish)


async def top_card(
    bot,
    *,
    username: str,
    mode: str,
    sort_by: str,
    mods: str | None,
    server: str,
    lang: str,
    discord_id: int,
    server_id: int | None,
    default_sort: str = "pp",
) -> CardReply:
    """Top plays ordenadas por pp/recent/acc con filtro de mods y gráfico de pp (/top, d.top, d.rb)."""
    osu = bot.osu_service
    if sort_by == "best":
        sort_by = "pp"
    elif sort_by not in TOP_SORTS:
        sort_by = default_sort

    user = await osu.get_user(username, mode, server=server)
    best = await osu.get_user_best_scores(user["id"], mode, limit=100, server=server)
    if not best:
        return _notice("osu.top_none_user", lang, username=username, mode=mode)

    shown = OsuPresenter.filter_and_sort_top_scores(best, sort_by=sort_by, mods_filter=mods)
    if not shown:
        return _notice("osu.top_none_filtered", lang, username=username, mode=mode)

    await osu.enrich_scores_with_attributes(shown[:5], mode=mode)
    if hasattr(osu, "enrich_scores_with_pp"):
        await osu.enrich_scores_with_pp(shown[:5], mode=mode, max_maps=5)

    embed = OsuPresenter.build_top_card(user, shown, mode=mode, lang=lang, sort_by=sort_by, mods_filter=mods)
    chart_file = OsuPresenter.generate_pp_chart(user.get("username", username), shown, lang=lang)
    if chart_file:
        embed.set_image(url="attachment://pp_distribution.png")

    async def finish(msg: discord.Message) -> None:
        # Spec-029: hitos + línea de Dalet (edita el mensaje ya enviado)
        await finish_top_card(
            bot,
            msg,
            embed,
            discord_id=discord_id,
            server_id=server_id,
            queried_username=username,
            server=server,
            mode=mode,
            scores=best,
            shown=shown,
            user_data=user,
            lang=lang,
            sort_by=sort_by,
        )

    return CardReply(embed=embed, file=chart_file, finish=finish)
