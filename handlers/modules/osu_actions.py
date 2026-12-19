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

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import discord

from handlers.dalet_osu_presenter import OsuPresenter
from handlers.modules.dalet_osuanalyzer import OsuAnalyzer
from handlers.modules.osu_achievements_view import add_teaser_field, teaser_rows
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
    private: bool = False  # el aviso solo lo ve quien lo pidió (slash: ephemeral)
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


async def firsts_card(bot, *, username: str, mode: str, server: str, lang: str) -> CardReply:
    """#1 globales del jugador (/firsts, d.op1s)."""
    osu = bot.osu_service
    user = await osu.get_user(username, mode, server=server)
    firsts = await osu.get_user_firsts(user["id"], mode, limit=10, server=server)
    if not firsts:
        return _notice("osu.firsts_none", lang, username=username, mode=OsuPresenter.mode_title(mode))

    await osu.enrich_scores_with_attributes(firsts[:10], mode=mode)
    if hasattr(osu, "enrich_scores_with_pp"):
        await osu.enrich_scores_with_pp(firsts[:10], mode=mode, max_maps=10)
    embed = OsuPresenter.build_firsts_card(user.get("username", username), firsts, user_data=user, mode=mode, lang=lang)
    return CardReply(embed=embed)


def _row_value(row, *keys, default=""):
    """Lee una columna de una fila de Turso/SQLite, venga como dict o como tupla/Row."""
    if isinstance(row, dict):
        for k in keys:
            if k in row and row[k] is not None:
                return row[k]
        return default
    for k in keys:
        try:
            v = row[k]
            if v is not None:
                return v
        except Exception:
            pass
    return default


async def rank_card(bot, *, guild: discord.Guild, mode: str, lang: str) -> CardReply:
    """Ranking del servidor entre jugadores vinculados (/rank, d.rank)."""
    member_ids = {str(m.id) for m in guild.members if not m.bot}
    all_rows = await bot.osu_repo.get_ranking(mode=mode, limit=500)

    server_rows = []
    for row in all_rows:
        uid = str(_row_value(row, "UserID", "userid", 0, default=""))
        if uid and uid in member_ids:
            server_rows.append(row)
            if len(server_rows) >= 15:
                break
    if not server_rows:
        return _notice("rank.empty", lang)

    medals = ["✦", "◈", "◇"]
    lines = []
    for i, row in enumerate(server_rows):
        medal = medals[i] if i < 3 else f"`#{i + 1}`"
        osu_name = _row_value(row, "OsuUsername", "osuusername", "UserName", "username", 1, default="??")
        pp = float(_row_value(row, "PP", "pp", 5, default=0) or 0)
        acc = float(_row_value(row, "Accuracy", "accuracy", 8, default=0) or 0)
        gr = _row_value(row, "GlobalRank", "globalrank", 6, default=None)
        gr_str = f" │ `#{int(gr):,}`" if gr else ""
        lines.append(f"{medal} **{osu_name}** — **{pp:,.0f}pp** │ `{acc:.2f}%`{gr_str}")

    mode_label = OsuPresenter.mode_title(mode)
    embed = discord.Embed(
        title=f"✦ {t('rank.title', lang)} — {mode_label}",
        description="\n\n".join(lines),
        color=DaletAtoms.COLOR_PRIMARY,
    )
    footer_txt = (
        f"{len(server_rows)} jugadores vinculados en este servidor"
        if lang.startswith("es")
        else f"{len(server_rows)} linked players in this server"
    )
    embed.set_footer(text=f"{footer_txt} {DaletAtoms.GLYPH_PIPE} osu! {mode_label}")
    return CardReply(embed=embed)


def clean_progress_mode(mode: str | None) -> str:
    mode_clean = (mode or "osu").lower().strip()
    mode_clean = {"std": "osu", "standard": "osu", "ctb": "fruits", "catch": "fruits"}.get(mode_clean, mode_clean)
    return mode_clean if mode_clean in ("osu", "taiko", "fruits", "mania") else "osu"


async def progress_card(bot, *, member: discord.abc.User, mode: str, lang: str) -> CardReply:
    """Gráfico de progreso de pp desde los snapshots diarios (/progress, d.progress)."""
    mode = clean_progress_mode(mode)
    analytics = bot.analytics_repo
    history = await analytics.get_osu_progress(member.id, mode=mode, limit=30)
    username = await bot.osu_repo.get_linked_username(member.id, server="bancho")

    # Con menos de 2 puntos no hay gráfico: intenta tomar un snapshot en vivo ahora mismo.
    if (not history or len(history) < 2) and username:
        try:
            live_user = await bot.osu_service.get_user(username, mode=mode)
            if live_user and isinstance(live_user, dict):
                st = live_user.get("statistics", {}) or {}
                await analytics.record_osu_snapshot(
                    member.id,
                    float(st.get("pp", 0.0) or 0.0),
                    st.get("global_rank"),
                    st.get("country_rank"),
                    float(st.get("hit_accuracy", 0.0) or 0.0),
                    mode,
                )
                history = await analytics.get_osu_progress(member.id, mode=mode, limit=30)
        except Exception as snap_err:
            logger.debug(f"[ProgressSnapshot] Error tomando snapshot en vivo: {snap_err}")

    if not history or len(history) < 2:
        snap_count = len(history) if history else 0
        return CardReply(text=f"{DaletAtoms.GLYPH_POINTER} {t('osu.progress_need_snapshots', lang)} (`{snap_count}/2`)")

    loop = asyncio.get_running_loop()
    chart_file = await loop.run_in_executor(
        None, OsuPresenter.generate_progress_chart, member.display_name, history, lang
    )

    display_name = username or member.display_name
    embed = discord.Embed(
        title=f"✦ {t('osu.progress_title', lang, username=display_name, mode=OsuPresenter.mode_title(mode))}",
        color=DaletAtoms.COLOR_PRIMARY,
    )
    first_pp = float(history[-1]["pp"] or 0.0)
    last_pp = float(history[0]["pp"] or 0.0)
    delta = last_pp - first_pp
    delta_str = f"+{delta:.1f}pp" if delta >= 0 else f"{delta:.1f}pp"
    embed.add_field(
        name=f"{DaletAtoms.GLYPH_POINTER} {t('osu.progress_summary', lang)}",
        value=(
            f"{DaletAtoms.GLYPH_POINTER} **{t('osu.progress_current_pp', lang)}**: `{last_pp:,.1f}pp`\n"
            f"{DaletAtoms.GLYPH_POINTER} **{t('osu.progress_change', lang)}**: `{delta_str}`\n"
            f"{DaletAtoms.GLYPH_POINTER} **{t('osu.progress_snapshots', lang)}**: `{len(history)}`"
        ),
        inline=False,
    )
    # Spec-032: adelanto de los 3 últimos logros
    add_teaser_field(embed, await teaser_rows(member.id, mode), lang)

    if chart_file:
        embed.set_image(url="attachment://progress.png")
    return CardReply(embed=embed, file=chart_file)


async def map_card(
    bot,
    *,
    query: str | None,
    preferred_id: int | None,
    mode_override: str | None,
    fallback_mode: str,
    mods: list[str],
    lang: str,
    channel_id: int | None,
) -> CardReply:
    """Info de un beatmap con tabla de pp (/map, d.m). El mapa viene escrito o detectado en el canal."""
    osu = bot.osu_service
    resolved = await osu.resolve_beatmap(
        query=query, preferred_id=preferred_id, mode_hint=mode_override or fallback_mode
    )
    if not resolved or not resolved.get("beatmap"):
        return CardReply(text=t("osu.map_not_found", lang), private=True)

    bm = resolved["beatmap"]
    eff_mode = mode_override or resolved.get("mode") or bm.get("mode") or "osu"
    bm_id = int(bm.get("id") or 0)
    pp_table = await osu.simulate_map_pp_table(bm_id, mode=eff_mode, mods=mods) if bm_id else {}
    if bm_id and channel_id and hasattr(osu, "remember_channel_map"):
        osu.remember_channel_map(channel_id, bm_id, eff_mode)

    embed = OsuPresenter.build_map_card(bm, pp_table=pp_table, mode=eff_mode, mods=mods, lang=lang)
    return CardReply(embed=embed)


async def compare_card(
    bot,
    *,
    username: str,
    query: str | None,
    preferred_id: int | None,
    mode_override: str | None,
    detected_mode: str | None,
    mode_hint: str,
    mods: str | None,
    server: str,
    lang: str,
    channel_id: int | None,
) -> CardReply:
    """Tus jugadas (o las de otro) en un beatmap (/compare, d.c). OsuUserNotFoundError se propaga."""
    osu = bot.osu_service
    resolved = await osu.resolve_beatmap(query=query, preferred_id=preferred_id, mode_hint=mode_hint)
    if not resolved or not resolved.get("beatmap"):
        return CardReply(text=t("osu.map_not_found", lang), private=True)

    bm = resolved["beatmap"]
    bm_id = int(bm.get("id") or 0)
    # Modo: el que pediste > el del mapa detectado en el canal > el del beatmap > la pista inicial
    eff_mode = mode_override or detected_mode or bm.get("mode") or mode_hint

    user = await osu.get_user(username, eff_mode, server=server)
    all_scores = await osu.get_user_beatmap_scores(bm_id, user["id"], mode=eff_mode, server=server, beatmap_data=bm)
    filtered = [s for s in all_scores if OsuPresenter.matches_mods(s, mods)] if mods else all_scores
    shown = filtered[:6]
    if shown:
        await osu.enrich_scores_with_attributes(shown, mode=eff_mode)
        if hasattr(osu, "enrich_scores_with_pp"):
            await osu.enrich_scores_with_pp(shown, mode=eff_mode, max_maps=1)
    if bm_id and channel_id and hasattr(osu, "remember_channel_map"):
        osu.remember_channel_map(channel_id, bm_id, eff_mode)

    embed = OsuPresenter.build_map_compare_card(
        user, bm, shown, mode=eff_mode, mods_filter=mods, total_unfiltered=len(all_scores), lang=lang
    )
    return CardReply(embed=embed)


_DANGLING_ENDINGS = (
    " de", " que", " con", " en", " por", " para", " a", " del", " al",
    " of", " to", " the", " with", " and", " or", " but", " in", " on", " at",
)  # fmt: skip


def is_valid_verdict(txt: str | None) -> bool:
    """El veredicto de la IA vale si es una frase completa: 5+ palabras, puntuación final y sin cortar a medias."""
    if not txt or not isinstance(txt, str):
        return False
    text = txt.strip()
    if len(text.split()) < 5:
        return False
    if text[-1] not in (".", "!", "?", '"', "”", "*"):
        return False
    clean = text.rstrip('.!?*"” ').lower()
    return not any(clean.endswith(d) for d in _DANGLING_ENDINGS)


async def skills_card(
    bot,
    *,
    username: str,
    mode: str,
    mods: str | None,
    server: str,
    lang: str,
    discord_id: int,
) -> CardReply:
    """Desglose de habilidades con veredicto de Dalet (/skills, d.skills). La IA pasa por NLPService (presupuesto)."""
    osu = bot.osu_service
    user = await osu.get_user(username, mode, server=server)
    best = await osu.get_user_best_scores(user["id"], mode, limit=100, server=server)
    if not best:
        return _notice("osu.skills_none", lang, username=username, mode=mode)

    scores = best
    if mods and mods.strip():
        scores = OsuPresenter.filter_and_sort_top_scores(best, sort_by="pp", mods_filter=mods)
        if not scores:
            return _notice("osu.top_none_filtered", lang, username=username, mode=mode)

    await osu.enrich_scores_with_attributes(scores[:15], mode=mode)
    skills_data = OsuAnalyzer.calculate_skills(scores, mode=mode, lang=lang)
    display_name = user.get("username", username)
    verdict_ctx = OsuAnalyzer.build_skill_verdict_context(
        display_name, user, skills_data, mode=mode, lang=lang, server=server
    )

    verdict = None
    try:
        verdict = await bot.nlp_service.generate_reply(
            verdict_ctx["micro_prompt"],
            "Skill Verdict",
            display_name,
            max_tokens_override=350,
            system_prompt_override=verdict_ctx["system_override"],
            language=lang,
        )
    except Exception as nlp_err:
        logger.warning(f"No se pudo generar veredicto para skills ({username}): {nlp_err}")
    if not is_valid_verdict(verdict):
        verdict = verdict_ctx["fallback_text"]

    embed = OsuPresenter.build_skills_card(
        user, skills_data, roast_text=verdict, mode=mode, lang=lang, mods_filter=mods
    )

    async def finish(msg: discord.Message) -> None:
        await sync_snapshot(bot, discord_id, username, user, mode=mode, server=server)

    return CardReply(embed=embed, finish=finish)


async def usercompare_card(bot, *, player1: str, player2: str, mode: str, server: str, lang: str) -> CardReply:
    """Duelo de perfiles con skills, mapas en común y veredicto de Dalet (/usercompare, d.vs)."""
    osu = bot.osu_service
    u1_name, u2_name = player1, player2
    u1, u2 = await asyncio.gather(
        osu.get_user(u1_name, mode, server=server),
        osu.get_user(u2_name, mode, server=server),
    )

    b1, b2 = await asyncio.gather(
        osu.get_user_best_scores(u1["id"], mode=mode, limit=100, server=server),
        osu.get_user_best_scores(u2["id"], mode=mode, limit=100, server=server),
        return_exceptions=True,
    )
    b1_list = b1 if isinstance(b1, list) else []
    b2_list = b2 if isinstance(b2, list) else []

    await asyncio.gather(
        osu.enrich_scores_with_attributes(b1_list[:12], mode=mode),
        osu.enrich_scores_with_attributes(b2_list[:12], mode=mode),
        return_exceptions=True,
    )

    skills1 = OsuAnalyzer.calculate_skills(b1_list, mode=mode, lang=lang)
    skills2 = OsuAnalyzer.calculate_skills(b2_list, mode=mode, lang=lang)
    common_maps = OsuAnalyzer.find_common_top_maps(b1_list, b2_list, limit=3)

    verdict_text = None
    try:
        pp1 = float((u1.get("statistics") or {}).get("pp") or 0.0)
        pp2 = float((u2.get("statistics") or {}).get("pp") or 0.0)
        dom1 = skills1.get("dominant_skill", "Aim")
        dom2 = skills2.get("dominant_skill", "Aim")
        cw1 = common_maps.get("wins1", 0)
        cw2 = common_maps.get("wins2", 0)
        tot_c = common_maps.get("total_common", 0)
        is_es = lang.startswith("es")
        if is_es:
            cmp_prompt = (
                f"ROL: Eres Dalet, analista mordaz de osu! ({mode}).\n"
                f"TAREA: Escribe un veredicto de duelo (MÁX 2 ORACIONES CORTAS, 25-35 palabras) entre {u1.get('username', u1_name)} ({pp1:.0f}pp, fuerte en {dom1}) "
                f"y {u2.get('username', u2_name)} ({pp2:.0f}pp, fuerte en {dom2}). "
                f"Mapas en común en su Top: {tot_c} ({cw1} a {cw2}). Di quién domina y por qué con sarcasmo ingenioso sin ser cruel."
            )
            sys_ov = "Eres Dalet. Da un veredicto técnico y sarcástico de 1-2 oraciones sobre este duelo de osu!."
        else:
            cmp_prompt = (
                f"ROLE: You are Dalet, sharp osu! analyst ({mode}).\n"
                f"TASK: Write a 1-2 sentence duel verdict (25-35 words) comparing {u1.get('username', u1_name)} ({pp1:.0f}pp, best at {dom1}) "
                f"vs {u2.get('username', u2_name)} ({pp2:.0f}pp, best at {dom2}). "
                f"Shared Top Maps: {tot_c} ({cw1}-{cw2}). Declare who takes the crown with witty dry humor."
            )
            sys_ov = "You are Dalet. Give a sharp 1-2 sentence technical verdict on this osu! duel."
        verdict_text = await bot.nlp_service.generate_reply(
            cmp_prompt,
            "Compare Verdict",
            u1_name,
            max_tokens_override=280,
            system_prompt_override=sys_ov,
            language=lang,
        )
    except Exception:
        verdict_text = None

    embed = OsuPresenter.build_compare_card(
        u1,
        u2,
        skills1=skills1,
        skills2=skills2,
        mode=mode,
        lang=lang,
        common_maps_data=common_maps,
        verdict_text=verdict_text,
    )
    return CardReply(embed=embed)
