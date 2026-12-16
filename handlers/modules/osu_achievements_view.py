"""Spec-032: cómo se ven los logros de osu! (tarjeta de /achievements, adelanto en /progress y la
línea 'Logro: <nombre>' en las tarjetas de /recent, /top y /op).

Compartido por slash (/) y prefijo (d.) para que las dos versiones se vean idénticas.
"""
import logging

import discord

from services import osu_achievements as oa
from ui.atoms import DaletAtoms
from ui.locales import t

CATEGORY_ORDER = ("progress", "plays", "coach", "dalet_use", "dalet")
FIELD_LIMIT = 1024
MODES = ("osu", "taiko", "fruits", "mania")

logger = logging.getLogger("dalet.handlers.osu_achievements_view")


def clean_mode(mode: str | None) -> str:
    m = (mode or "osu").lower().strip()
    m = {"std": "osu", "standard": "osu", "ctb": "fruits", "catch": "fruits"}.get(m, m)
    return m if m in MODES else "osu"


async def achievements_response(bot, *, target_id: int, target_name: str, caller_id: int, server_id,
                                mode: str, lang: str, mode_title: str):
    """Lógica compartida de /achievements y d.achievements. Devuelve (embed, None) o (None, texto)."""
    linked = await bot.osu_repo.get_linked_username(target_id, server="bancho")
    svc = oa.get_achievement_service()
    if not linked:
        # Sin osu! vinculado: igual se ven los logros "Con Dalet" (no necesitan cuenta).
        summary = await svc.summary(target_id, None, include_osu=False)
        embed = build_achievements_embed(target_name, mode_title, summary, lang, viewer_is_owner=int(target_id) == int(caller_id),
                                         no_link_name=target_name)
        return embed, None
    owner = int(target_id) == int(caller_id)
    retro_ran = False
    # Retroactivo una sola vez, y solo cuando miras TUS logros (nunca al mirar los de otro).
    if owner and await svc.needs_backfill(target_id, mode):
        try:
            user = await bot.osu_service.get_user(linked, mode)
            if isinstance(user, dict) and user.get("id"):
                await svc.backfill(
                    bot.osu_service, getattr(bot, "analytics_repo", None), target_id, server_id, mode,
                    user["id"], stats=user.get("statistics") or {},
                )
                retro_ran = True
        except Exception as e:
            logger.warning(f"[Spec-032] retroactivo falló para {target_id}: {e}")
    summary = await svc.summary(target_id, mode)
    embed = build_achievements_embed(linked, mode_title, summary, lang, viewer_is_owner=owner, retro_ran=retro_ran)
    return embed, None


async def teaser_rows(member_id: int, mode: str) -> list[dict]:
    try:
        return await oa.get_achievement_service().repo.recent_for_user(member_id, mode, limit=3)
    except Exception:
        return []


def _date(s) -> str:
    return str(s or "")[:10]


def _clip(lines: list[str]) -> str:
    out, size = [], 0
    for line in lines:
        if size + len(line) + 1 > FIELD_LIMIT - 4:
            out.append("…")
            break
        out.append(line)
        size += len(line) + 1
    return "\n".join(out) or "—"


def build_achievements_embed(display_name: str, mode_title: str, summary: dict, lang: str, viewer_is_owner: bool,
                             retro_ran: bool = False, no_link_name: str | None = None) -> discord.Embed:
    unlocked = summary["unlocked"]
    rarity = summary.get("rarity") or {}
    lines = [f"**{t('ach.count', lang, count=summary['count'], total=summary['total'])}**"]
    latest = summary.get("latest")
    if latest:
        lines.append(
            f"{DaletAtoms.GLYPH_POINTER} {t('ach.latest', lang)}: **{oa.name(latest['code'], lang)}** · `{_date(latest['unlocked_at'])}`"
        )
    else:
        lines.append(f"{DaletAtoms.GLYPH_SUB} {t('ach.none', lang)}")
    if retro_ran:
        lines.append(f"{DaletAtoms.GLYPH_SUB} {t('ach.retro_note', lang)}")
    if no_link_name:
        lines.append(f"{DaletAtoms.GLYPH_SUB} {t('ach.no_link_usage', lang, name=no_link_name)}")
        title = t("ach.title_usage", lang, username=display_name)
    else:
        title = t("ach.title", lang, username=display_name, mode=mode_title)
    embed = discord.Embed(
        title=f"{DaletAtoms.GLYPH_VERDICT} {title}",
        description="\n".join(lines),
        color=DaletAtoms.COLOR_PRIMARY,
    )
    by_cat: dict[str, list[dict]] = {}
    for a in summary["visible"]:
        by_cat.setdefault(a.get("category") or "plays", []).append(a)
    for cat in CATEGORY_ORDER:
        items = by_cat.get(cat)
        if not items:
            continue
        rows = []
        for a in items:
            code = a["code"]
            row = unlocked.get(code)
            if row:
                # Los logros del coach de otra persona: solo el nombre, sin los números de su replay.
                show_value = viewer_is_owner or a.get("source") != "replay"
                value = oa.format_value(code, row.get("value")) if show_value else ""
                parts = [f"{DaletAtoms.GLYPH_CHECK} **{oa.name(code, lang)}**"]
                if value:
                    parts.append(f"`{value}`")
                parts.append(_date(row.get("unlocked_at")))
                pct = rarity.get(code)
                if pct is not None:
                    key = "ach.rarity_usage" if a.get("source") == "usage" else "ach.rarity"
                    parts.append(t(key, lang, pct=f"{pct:g}"))
                rows.append(" · ".join(parts))
            elif a.get("hidden"):
                rows.append(f"{DaletAtoms.GLYPH_SUB} {t('ach.hidden', lang)}")
            else:
                rows.append(f"{DaletAtoms.GLYPH_SUB} {oa.name(code, lang)} {DaletAtoms.GLYPH_PIPE} {oa.description(code, lang)}")
        embed.add_field(name=f"{DaletAtoms.GLYPH_POINTER} {t(f'ach.cat.{cat}', lang)}", value=_clip(rows), inline=False)
    embed.set_footer(text=t("ach.footer", lang))
    return embed


def add_teaser_field(embed: discord.Embed, rows: list[dict], lang: str) -> discord.Embed:
    """Adelanto en /progress: los 3 logros más recientes y dónde ver el resto."""
    if not rows:
        return embed
    lines = [f"{DaletAtoms.GLYPH_CHECK} **{oa.name(r['code'], lang)}** · {_date(r.get('unlocked_at'))}" for r in rows[:3]]
    lines.append(f"{DaletAtoms.GLYPH_SUB} {t('ach.teaser_more', lang)}")
    embed.add_field(name=f"{DaletAtoms.GLYPH_STAR} {t('ach.teaser_title', lang)}", value="\n".join(lines), inline=False)
    return embed


def add_unlocked_field(embed: discord.Embed, codes: list[str], lang: str) -> discord.Embed:
    """Una línea 'Logro: <nombre>' en la tarjeta. Nada de mensajes aparte ni pings."""
    line = oa.unlocked_line(codes, lang)
    if line:
        embed.add_field(name="​", value=f"{DaletAtoms.GLYPH_STAR} {line}"[:FIELD_LIMIT], inline=False)
    return embed
