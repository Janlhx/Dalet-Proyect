"""Spec-032: cómo se ven los logros de osu! (páginas de /achievements por categoría, adelanto en /progress y la
línea 'Logro: <nombre>' en las tarjetas de /recent, /top y /op).

Compartido por slash (/) y prefijo (d.) para que las dos versiones se vean idénticas.
"""

import logging

import discord

from services import osu_achievements as oa
from ui.atoms import DaletAtoms
from ui.locales import t

# Orden de las páginas (después del Resumen). "dalet" es la categoría interna de los Secretos.
CATEGORY_ORDER = ("progress", "plays", "dalet_use", "coach", "dalet")
CATEGORY_ALIASES = {
    "summary": "summary",
    "resumen": "summary",
    "progress": "progress",
    "progreso": "progress",
    "plays": "plays",
    "jugadas": "plays",
    "dalet": "dalet_use",
    "dalet-use": "dalet_use",
    "withdalet": "dalet_use",
    "condalet": "dalet_use",
    "usage": "dalet_use",
    "uso": "dalet_use",
    "coach": "coach",
    "secrets": "dalet",
    "secretos": "dalet",
    "secret": "dalet",
    "secreto": "dalet",
}
FIELD_LIMIT = 1024
DESC_LIMIT = 4096
VIEW_TIMEOUT = 120
MODES = ("osu", "taiko", "fruits", "mania")

logger = logging.getLogger("dalet.handlers.osu_achievements_view")


def clean_mode(mode: str | None) -> str:
    m = (mode or "osu").lower().strip()
    m = {"std": "osu", "standard": "osu", "ctb": "fruits", "catch": "fruits"}.get(m, m)
    return m if m in MODES else "osu"


async def achievements_response(
    bot,
    *,
    target_id: int,
    target_name: str,
    caller_id: int,
    server_id,
    mode: str,
    lang: str,
    mode_title: str,
    category: str | None = None,
):
    """Lógica compartida de /achievements y d.achievements.

    Devuelve (AchievementsView, None) o (None, texto). Todas las páginas se arman aquí, una sola vez:
    cambiar de página después no vuelve a tocar la BD.
    """
    linked = await bot.osu_repo.get_linked_username(target_id, server="bancho")
    svc = oa.get_achievement_service()
    owner = int(target_id) == int(caller_id)
    if not linked:
        # Sin osu! vinculado: igual se ven los logros "Con Dalet" (no necesitan cuenta).
        summary = await svc.summary(target_id, None, include_osu=False)
        pages = build_achievement_pages(
            target_name, mode_title, summary, lang, viewer_is_owner=owner, no_link_name=target_name
        )
        return AchievementsView(pages, caller_id, lang, start=category), None
    retro_ran = False
    # Retroactivo una sola vez, y solo cuando miras TUS logros (nunca al mirar los de otro).
    if owner and await svc.needs_backfill(target_id, mode):
        try:
            user = await bot.osu_service.get_user(linked, mode)
            if isinstance(user, dict) and user.get("id"):
                await svc.backfill(
                    bot.osu_service,
                    getattr(bot, "analytics_repo", None),
                    target_id,
                    server_id,
                    mode,
                    user["id"],
                    stats=user.get("statistics") or {},
                )
                retro_ran = True
        except Exception as e:
            logger.warning(f"[Spec-032] retroactivo falló para {target_id}: {e}")
    summary = await svc.summary(target_id, mode)
    pages = build_achievement_pages(linked, mode_title, summary, lang, viewer_is_owner=owner, retro_ran=retro_ran)
    return AchievementsView(pages, caller_id, lang, start=category), None


async def teaser_rows(member_id: int, mode: str) -> list[dict]:
    try:
        return await oa.get_achievement_service().repo.recent_for_user(member_id, mode, limit=3)
    except Exception:
        return []


def _date(s) -> str:
    return str(s or "")[:10]


def _clip(lines: list[str], limit: int = None) -> str:
    limit = limit or FIELD_LIMIT
    out, size = [], 0
    for line in lines:
        if size + len(line) + 1 > limit - 4:
            out.append("…")
            break
        out.append(line)
        size += len(line) + 1
    return "\n".join(out) or "—"


def parse_category(token: str | None) -> str | None:
    """'plays', 'jugadas', 'secretos'... -> clave de página. None si no es una categoría."""
    if not token:
        return None
    return CATEGORY_ALIASES.get(token.lower().strip().replace("_", "-"))


def achievement_args(args) -> tuple[str, str | None]:
    """d.ach [modo] [categoría] en cualquier orden: ('mania', 'plays'). Lo que no se reconoce se ignora."""
    mode, category = "osu", None
    for token in args or ():
        cat = parse_category(token)
        if cat:
            category = cat
        elif clean_mode(token) != "osu" or token.lower().strip() in ("osu", "std", "standard"):
            mode = token
    return mode, category


def _group(summary: dict) -> dict[str, list[dict]]:
    by_cat: dict[str, list[dict]] = {}
    for a in summary["visible"]:
        by_cat.setdefault(a.get("category") or "plays", []).append(a)
    return by_cat


def _item_line(a: dict, summary: dict, lang: str, viewer_is_owner: bool) -> str:
    code = a["code"]
    row = summary["unlocked"].get(code)
    if row:
        # Los logros del coach de otra persona: solo el nombre, sin los números de su replay.
        show_value = viewer_is_owner or a.get("source") != "replay"
        value = oa.format_value(code, row.get("value")) if show_value else ""
        parts = [f"{DaletAtoms.GLYPH_CHECK} **{oa.name(code, lang)}**"]
        if value:
            parts.append(f"`{value}`")
        parts.append(_date(row.get("unlocked_at")))
        pct = shown_rarity(a, summary)
        if pct is not None:
            key = "ach.rarity_usage" if a.get("source") == "usage" else "ach.rarity"
            parts.append(t(key, lang, pct=f"{pct:g}"))
        return " · ".join(parts)
    if a.get("hidden"):
        return f"{DaletAtoms.GLYPH_SUB} {t('ach.hidden', lang)}"
    return f"{DaletAtoms.GLYPH_SUB} {oa.name(code, lang)} {DaletAtoms.GLYPH_PIPE} {oa.description(code, lang)}"


def _source(a: dict) -> str:
    return "usage" if a.get("source") == "usage" else "api"


def shown_rarity(a: dict, summary: dict) -> float | None:
    """El % de un logro, o None si su población (vinculados / usuarios) es muy chica para que signifique algo.
    Sin `rarity_population` (resúmenes armados a mano) se muestra tal cual."""
    pct = (summary.get("rarity") or {}).get(a["code"])
    if pct is None:
        return None
    population = (summary.get("rarity_population") or {}).get(_source(a))
    if population is not None and population < oa.ACH_RARITY_MIN_POPULATION:
        return None
    return pct


def _rarest(summary: dict, by_code: dict) -> tuple[dict, float | None] | None:
    """(logro, %) con el % más bajo; los empates los gana el más difícil. Si ninguno tiene un % que valga
    la pena mostrar: (el más difícil que tienes, None). Los de "Con Dalet" solo cuentan si no tienes nada más."""
    owned = oa.without_usage([by_code[c] for c in summary["unlocked"] if c in by_code])
    if not owned:
        return None
    rated = [(a, shown_rarity(a, summary)) for a in owned]
    rated = [(a, p) for a, p in rated if p is not None]
    if not rated:
        return oa.pick_hardest(owned), None
    low = min(p for _, p in rated)
    return oa.pick_hardest([a for a, p in rated if p == low]), low


def build_achievement_pages(
    display_name: str,
    mode_title: str,
    summary: dict,
    lang: str,
    viewer_is_owner: bool,
    retro_ran: bool = False,
    no_link_name: str | None = None,
) -> list[tuple[str, discord.Embed]]:
    """Página 1 'Resumen' + una página por categoría (en CATEGORY_ORDER, solo las que tienen logros visibles;
    el Coach no aparece mientras sus logros sigan ocultos). Devuelve [(clave, embed), ...]."""
    unlocked = summary["unlocked"]
    by_cat = _group(summary)
    cats = [c for c in CATEGORY_ORDER if by_cat.get(c)]
    if no_link_name:
        title = t("ach.title_usage", lang, username=display_name)
    else:
        title = t("ach.title", lang, username=display_name, mode=mode_title)

    # -- Resumen --
    lines = [f"**{t('ach.count', lang, count=summary['count'], total=summary['total'])}**", ""]
    for cat in cats:
        have = sum(1 for a in by_cat[cat] if a["code"] in unlocked)
        lines.append(
            f"{DaletAtoms.GLYPH_POINTER} {t(f'ach.cat.{cat}', lang)} {DaletAtoms.GLYPH_PIPE} `{have}/{len(by_cat[cat])}`"
        )
    lines.append("")
    latest = summary.get("latest")
    if latest:
        lines.append(
            f"{DaletAtoms.GLYPH_CHECK} {t('ach.latest', lang)}: **{oa.name(latest['code'], lang)}** · `{_date(latest['unlocked_at'])}`"
        )
        rare = _rarest(summary, {a["code"]: a for a in summary["visible"]})
        if rare:
            a, pct = rare
            if pct is None:
                lines.append(f"{DaletAtoms.GLYPH_STAR} {t('ach.hardest', lang)}: **{oa.name(a['code'], lang)}**")
            else:
                key = "ach.rarity_usage" if a.get("source") == "usage" else "ach.rarity"
                lines.append(
                    f"{DaletAtoms.GLYPH_STAR} {t('ach.rarest', lang)}: **{oa.name(a['code'], lang)}** · {t(key, lang, pct=f'{pct:g}')}"
                )
    else:
        lines.append(f"{DaletAtoms.GLYPH_SUB} {t('ach.none', lang)}")
    if retro_ran:
        lines.append(f"{DaletAtoms.GLYPH_SUB} {t('ach.retro_note', lang)}")
    if no_link_name:
        lines.append(f"{DaletAtoms.GLYPH_SUB} {t('ach.no_link_usage', lang, name=no_link_name)}")
    pages = [
        (
            "summary",
            discord.Embed(
                title=f"{DaletAtoms.GLYPH_VERDICT} {title}",
                description=_clip(lines, DESC_LIMIT),
                color=DaletAtoms.COLOR_PRIMARY,
            ),
        )
    ]

    # -- Una página por categoría --
    for cat in cats:
        items = by_cat[cat]
        have = sum(1 for a in items if a["code"] in unlocked)
        rows = [f"**{t(f'ach.cat.{cat}', lang)}** {DaletAtoms.GLYPH_PIPE} `{have}/{len(items)}`", ""]
        rows += [_item_line(a, summary, lang, viewer_is_owner) for a in items]
        pages.append(
            (
                cat,
                discord.Embed(
                    title=f"{DaletAtoms.GLYPH_VERDICT} {title}",
                    description=_clip(rows, DESC_LIMIT),
                    color=DaletAtoms.COLOR_PRIMARY,
                ),
            )
        )

    total = len(pages)
    for i, (_, embed) in enumerate(pages, start=1):
        embed.set_footer(text=f"{t('ach.page', lang, page=i, pages=total)} · {t('ach.footer', lang)}")
    return pages


def page_label(key: str, lang: str) -> str:
    return t("ach.summary", lang) if key == "summary" else t(f"ach.cat.{key}", lang)


class AchievementsView(discord.ui.View):
    """Navegación de /achievements: menú de categorías + Anterior/Siguiente. Solo quien lo abrió la usa."""

    def __init__(
        self,
        pages: list[tuple[str, discord.Embed]],
        owner_id: int,
        lang: str,
        start: str | None = None,
        timeout: float = VIEW_TIMEOUT,
    ):
        super().__init__(timeout=timeout)
        self.pages = pages
        self.owner_id = int(owner_id)
        self.lang = lang
        self.message = None
        keys = [k for k, _ in pages]
        self.index = keys.index(start) if start in keys else 0
        self.select = discord.ui.Select(
            placeholder=t("ach.pick", lang),
            min_values=1,
            max_values=1,
            row=0,
            options=[discord.SelectOption(label=page_label(k, lang), value=k) for k in keys],
        )
        self.select.callback = self._on_select
        self.prev_button = discord.ui.Button(label=t("ach.prev", lang), style=discord.ButtonStyle.secondary, row=1)
        self.prev_button.callback = self._on_prev
        self.next_button = discord.ui.Button(label=t("ach.next", lang), style=discord.ButtonStyle.secondary, row=1)
        self.next_button.callback = self._on_next
        for item in (self.select, self.prev_button, self.next_button):
            self.add_item(item)
        self._sync()

    @property
    def embed(self) -> discord.Embed:
        return self.pages[self.index][1]

    @property
    def needs_controls(self) -> bool:
        return len(self.pages) > 1

    def _sync(self) -> None:
        current = self.pages[self.index][0]
        for opt in self.select.options:
            opt.default = opt.value == current
        self.prev_button.disabled = self.index == 0
        self.next_button.disabled = self.index >= len(self.pages) - 1

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.owner_id:
            return True
        try:
            await interaction.response.send_message(t("ach.only_invoker", self.lang), ephemeral=True)
        except Exception:
            pass
        return False

    async def go_to(self, interaction: discord.Interaction, index: int) -> None:
        self.index = max(0, min(index, len(self.pages) - 1))
        self._sync()
        await interaction.response.edit_message(embed=self.embed, view=self)

    async def _on_select(self, interaction: discord.Interaction) -> None:
        keys = [k for k, _ in self.pages]
        value = (self.select.values or ["summary"])[0]
        await self.go_to(interaction, keys.index(value) if value in keys else 0)

    async def _on_prev(self, interaction: discord.Interaction) -> None:
        await self.go_to(interaction, self.index - 1)

    async def _on_next(self, interaction: discord.Interaction) -> None:
        await self.go_to(interaction, self.index + 1)

    async def on_timeout(self) -> None:
        for item in self.children:
            item.disabled = True
        if self.message is not None:
            try:
                await self.message.edit(view=self)
            except Exception:
                pass


def add_teaser_field(embed: discord.Embed, rows: list[dict], lang: str) -> discord.Embed:
    """Adelanto en /progress: los 3 logros más recientes y dónde ver el resto."""
    if not rows:
        return embed
    lines = [
        f"{DaletAtoms.GLYPH_CHECK} **{oa.name(r['code'], lang)}** · {_date(r.get('unlocked_at'))}" for r in rows[:3]
    ]
    lines.append(f"{DaletAtoms.GLYPH_SUB} {t('ach.teaser_more', lang)}")
    embed.add_field(name=f"{DaletAtoms.GLYPH_STAR} {t('ach.teaser_title', lang)}", value="\n".join(lines), inline=False)
    return embed


def add_unlocked_field(embed: discord.Embed, codes: list[str], lang: str) -> discord.Embed:
    """Una línea 'Logro: <nombre>' en la tarjeta. Nada de mensajes aparte ni pings."""
    line = oa.unlocked_line(codes, lang)
    if line:
        embed.add_field(name="​", value=f"{DaletAtoms.GLYPH_STAR} {line}"[:FIELD_LIMIT], inline=False)
    return embed
