import asyncio
import logging
import time
import typing

import discord
from discord.ext import commands

from handlers.dalet_osu_presenter import OsuPresenter
from handlers.modules.dalet_osuanalyzer import OsuAnalyzer
from handlers.modules.osu_achievements_view import (
    achievement_args,
    achievements_response,
    add_teaser_field,
    teaser_rows,
)
from handlers.modules.osu_achievements_view import clean_mode as clean_achievement_mode
from handlers.modules.osu_card_voice import finish_profile_card, finish_recent_card, finish_top_card
from handlers.modules.osu_coach_view import pick_replay, run_coach
from services.osu_service import OsuService, OsuUserNotFoundError
from ui.atoms import DaletAtoms
from ui.locales import t

logger = logging.getLogger("dalet.handlers.osu")

# Spec-029: un comando por acción. Los atajos por modo (d.rsm, d.topt, d.opc...) son alias
# del comando principal; el alias que escribiste decide el modo por defecto.
RECENT_MODE_ALIASES = {
    "rsm": "mania",
    "rsmania": "mania",
    "recentmania": "mania",
    "rm": "mania",
    "rst": "taiko",
    "rstaiko": "taiko",
    "recenttaiko": "taiko",
    "rt": "taiko",
    "rsc": "fruits",
    "rsctb": "fruits",
    "recentctb": "fruits",
    "rc": "fruits",
}
TOP_MODE_ALIASES = {
    "topm": "mania",
    "topmania": "mania",
    "otopm": "mania",
    "topt": "taiko",
    "toptaiko": "taiko",
    "otopt": "taiko",
    "topc": "fruits",
    "topctb": "fruits",
    "otopc": "fruits",
}
PROFILE_MODE_ALIASES = {
    "opm": "mania",
    "opmania": "mania",
    "mania": "mania",
    "opt": "taiko",
    "optaiko": "taiko",
    "taiko": "taiko",
    "opc": "fruits",
    "opctb": "fruits",
    "ctb": "fruits",
    "catch": "fruits",
}


def mode_from_alias(invoked_with: str | None, table: dict, default: str = "osu") -> str:
    return table.get((invoked_with or "").lower(), default)


# Modos de juego válidos
VALID_MODES = {"osu", "taiko", "fruits", "mania"}

MODE_FLAG_ALIASES = {
    "osu": "osu",
    "std": "osu",
    "standard": "osu",
    "o": "osu",
    "taiko": "taiko",
    "tko": "taiko",
    "t": "taiko",
    "fruits": "fruits",
    "ctb": "fruits",
    "catch": "fruits",
    "c": "fruits",
    "mania": "mania",
    "mna": "mania",
    "m": "mania",
}

SERVER_FLAG_ALIASES = {
    "bancho": "bancho",
    "official": "bancho",
    "akatsuki": "akatsuki",
    "aka": "akatsuki",
    "vn": "akatsuki",
    "rx": "akatsuki_rx",
    "relax": "akatsuki_rx",
    "akatsuki_rx": "akatsuki_rx",
    "akarx": "akatsuki_rx",
    "aka-rx": "akatsuki_rx",
    "ap": "akatsuki_ap",
    "autopilot": "akatsuki_ap",
    "akatsuki_ap": "akatsuki_ap",
    "akaap": "akatsuki_ap",
    "aka-ap": "akatsuki_ap",
    "gatari": "gatari",
    "gat": "gatari",
}

SERVER_PRIMARY_FLAG = {
    "bancho": "",
    "akatsuki": " -aka",
    "akatsuki_rx": " -rx",
    "akatsuki_ap": " -ap",
    "gatari": " -gatari",
}

FILTER_FLAG_ALIASES = {
    "best": "best",
    "-b": "best",
    "-best": "best",
    "recent": "recent",
    "-r": "recent",
    "-recent": "recent",
    "rb": "recent",
    "pass": "pass",
    "passes": "pass",
    "-p": "pass",
    "-pass": "pass",
    "acc": "acc",
    "accuracy": "acc",
    "-a": "acc",
    "-acc": "acc",
    "pp": "pp",
    "-pp": "pp",
    "last": "last",
}


class OsuHandler(commands.Cog, name="osu!"):
    """Comandos de osu! — perfil, jugadas, análisis, multi-servidor y ranking."""

    def __init__(self, bot):
        self.bot = bot
        self.osu = bot.osu_service
        self.repo = bot.osu_repo
        self._snap_cooldowns: dict[int, float] = {}

    async def cog_check(self, ctx) -> bool:
        """Spec-016: cooldown por usuario compartido con los slash commands de osu!."""
        from services.cooldowns import PREFIX_COMMAND_BUCKETS, osu_cooldowns

        bucket = PREFIX_COMMAND_BUCKETS.get(ctx.command.name if ctx.command else "")
        if not bucket:
            return True
        remaining = osu_cooldowns.hit(ctx.author.id, bucket)
        if remaining <= 0:
            return True
        if not osu_cooldowns.should_notify(ctx.author.id, bucket):
            return False  # ya se avisó en esta ventana: no hacer spam de avisos
        try:
            from ui.locales import t

            lang = await self._resolve_lang(ctx)
            await ctx.reply(
                t("osu.cooldown", lang, seconds=max(1, int(remaining + 0.99))),
                mention_author=False,
                delete_after=8,
            )
        except Exception:
            pass
        return False

    # ------------------------------------------------------------------
    # Helpers internos
    # ------------------------------------------------------------------

    async def _resolve_lang(self, ctx) -> str:
        """Resuelve el idioma efectivo en O(1) con cascada Usuario > Servidor > Default."""
        guild_id = ctx.guild.id if getattr(ctx, "guild", None) else None
        try:
            return await self.bot.admin_repo.resolve_language(ctx.author.id, guild_id, default="en")
        except Exception:
            return "en"

    async def _parse_args(self, ctx, args: str | None, default_mode: str = "osu"):
        """Parsea argumentos: extraer username, modo y servidor."""
        username, mode, _, _, server = await self._parse_osu_filter_args(
            ctx, args, default_filter="last", default_mode=default_mode
        )
        return username, mode, server

    @staticmethod
    def _merge_server_flag(current_server: str, candidate_server: str) -> str:
        """Evita que '-aka' degrade '-rx'/'-ap' a vanilla si se escriben en distinto orden (-rx -aka)."""
        if candidate_server == "akatsuki" and current_server in ("akatsuki_rx", "akatsuki_ap"):
            return current_server
        return candidate_server

    @staticmethod
    def _clean_username_tokens(tokens: list[str]) -> str:
        joined = " ".join(tokens).strip()
        if len(joined) >= 2 and joined[0] == joined[-1] and joined[0] in ('"', "'", "`"):
            joined = joined[1:-1].strip()
        return joined

    async def _parse_osu_filter_args(
        self,
        ctx,
        args: str | None,
        default_filter: str = "last",
        default_mode: str = "osu",
    ):
        """
        Parsea argumentos flexibles al estilo de bots de osu! (Bathbot/owo):
        - Modo: -osu/-std/-o, -taiko/-t, -mania/-m, -fruits/-ctb/-c
        - Servidor: -bancho, -akatsuki/-aka, -rx/-relax, -ap/-autopilot, -gatari/-gat
        - Filtro: best/-b, recent/-r/rb, pass/-p, acc/-a, pp
        - Mods: +dt, +hddt, +hr, +nm, etc.
        - Username: resto de argumentos (o cuenta vinculada del autor en ese servidor)
        """
        mode = default_mode or "osu"
        server = "bancho"
        filter_by = default_filter
        mods_filter = None
        user_tokens = []

        if args:
            parts = args.split()
            for part in parts:
                low = part.lower().strip()
                stripped = low.lstrip("-")
                if low.startswith("-") and stripped in SERVER_FLAG_ALIASES:
                    server = self._merge_server_flag(server, SERVER_FLAG_ALIASES[stripped])
                elif low.startswith("-") and stripped in MODE_FLAG_ALIASES:
                    mode = MODE_FLAG_ALIASES[stripped]
                elif low in FILTER_FLAG_ALIASES:
                    filter_by = FILTER_FLAG_ALIASES[low]
                elif low.startswith("+") and len(low) >= 3:
                    mods_filter = low[1:].upper()
                else:
                    user_tokens.append(part)

        username = self._clean_username_tokens(user_tokens) if user_tokens else None
        if not username:
            username = await self.repo.get_linked_username(ctx.author.id, server=server)
            if not username:
                lang = await self._resolve_lang(ctx)
                srv_title = OsuPresenter.server_title(server)
                srv_flag = SERVER_PRIMARY_FLAG.get(server, "")
                hint = ""
                try:
                    if hasattr(self.repo, "get_linked_accounts"):
                        other = await self.repo.get_linked_accounts(ctx.author.id)
                        if isinstance(other, dict) and other:
                            labels = ", ".join(OsuPresenter.server_title(k) for k in other.keys())
                            hint = (
                                f"\n{DaletAtoms.GLYPH_SUB} Vinculados: {labels}"
                                if lang.startswith("es")
                                else f"\n{DaletAtoms.GLYPH_SUB} Linked: {labels}"
                            )
                except Exception:
                    pass
                if lang.startswith("es"):
                    await ctx.send(
                        f"{DaletAtoms.GLYPH_POINTER} no tienes cuenta vinculada para **{srv_title}**. usa `d.link <usuario>{srv_flag}` primero.{hint}"
                    )
                else:
                    await ctx.send(
                        f"{DaletAtoms.GLYPH_POINTER} you don't have a linked account for **{srv_title}**. use `d.link <username>{srv_flag}` first.{hint}"
                    )
                return None, None, None, None, None
        return username, mode, filter_by, mods_filter, server

    async def _maybe_snapshot(
        self, discord_id: int, queried_username: str, user_data: dict, mode: str = "osu", server: str = "bancho"
    ):
        """Actualiza estadísticas cacheadas y snapshot diario si el usuario consultó su propia cuenta en Bancho."""
        if server != "bancho":
            return
        try:
            linked = await self.repo.get_linked_username(discord_id, server="bancho")
            if not linked or linked.lower() != queried_username.lower():
                return

            stats = user_data.get("statistics", {}) or {}
            pp = float(stats.get("pp", 0.0) or 0.0)
            global_rank = stats.get("global_rank")
            country_rank = stats.get("country_rank")
            accuracy = float(stats.get("hit_accuracy", 0.0) or 0.0)
            queried_mode = (mode or user_data.get("playmode", "osu") or "osu").lower().strip()

            await self.repo.update_cached_stats(
                discord_id, user_data["username"], pp, global_rank, country_rank, accuracy, mode=queried_mode
            )

            now = time.time()
            if now - self._snap_cooldowns.get(discord_id, 0) >= 180:
                await self.bot.analytics_repo.record_osu_snapshot(
                    discord_id, pp, global_rank, country_rank, accuracy, queried_mode
                )
                self._snap_cooldowns[discord_id] = now

        except Exception as e:
            logger.debug(f"[OsuSnapshot] Error no crítico: {e}")

    # ------------------------------------------------------------------
    # d.lang / d.language — Preferencia de idioma personal o de servidor
    # ------------------------------------------------------------------

    @commands.command(name="lang", aliases=["language", "idioma"])
    async def set_language_cmd(self, ctx, *, args: str = None):
        """Configura tu idioma personal (es/en/auto) o el del servidor (d.lang server es)."""
        lang = await self._resolve_lang(ctx)
        is_es = lang.startswith("es")
        if not args:
            msg = (
                f"{DaletAtoms.GLYPH_POINTER} Idioma actual: **{lang.upper()}**. Usa `d.lang es`, `d.lang en` o `d.lang auto`."
                if is_es
                else f"{DaletAtoms.GLYPH_POINTER} Current language: **{lang.upper()}**. Use `d.lang es`, `d.lang en`, or `d.lang auto`."
            )
            return await ctx.send(msg)

        tokens = [t_part.lower().strip() for t_part in args.split() if t_part.strip()]
        scope = "user"
        target_lang = tokens[0]
        if len(tokens) >= 2 and tokens[0] in ("server", "srv", "guild", "sv"):
            scope = "server"
            target_lang = tokens[1]

        lang_map = {
            "es": "es",
            "esp": "es",
            "spanish": "es",
            "español": "es",
            "espanol": "es",
            "en": "en",
            "eng": "en",
            "english": "en",
            "ingles": "en",
            "inglés": "en",
            "auto": "auto",
            "reset": "auto",
            "default": "auto",
            "none": "auto",
        }
        norm_lang = lang_map.get(target_lang)
        if not norm_lang:
            return await ctx.send(
                f"{DaletAtoms.GLYPH_CROSS} Usa `d.lang es`, `d.lang en` o `d.lang auto`."
                if is_es
                else f"{DaletAtoms.GLYPH_CROSS} Use `d.lang es`, `d.lang en`, or `d.lang auto`."
            )

        if scope == "server":
            if not ctx.guild or not ctx.author.guild_permissions.administrator:
                return await ctx.send(
                    f"{DaletAtoms.GLYPH_CROSS} Necesitas permisos de Administrador para cambiar el idioma del servidor."
                    if is_es
                    else f"{DaletAtoms.GLYPH_CROSS} You need Administrator permissions to change the server language."
                )
            srv_code = "en" if norm_lang == "auto" else norm_lang
            await self.bot.admin_repo.set_server_language(ctx.guild.id, srv_code, ctx.guild.name)
            return await ctx.send(f"{DaletAtoms.GLYPH_CHECK} {t('lang.updated', srv_code)}")

        await self.bot.admin_repo.set_user_language(
            ctx.author.id, None if norm_lang == "auto" else norm_lang, str(ctx.author)
        )
        eff = await self._resolve_lang(ctx)
        if norm_lang == "auto":
            confirm = (
                f"{DaletAtoms.GLYPH_CHECK} Tu idioma personal ahora sigue el del servidor (**{eff.upper()}**)."
                if eff.startswith("es")
                else f"{DaletAtoms.GLYPH_CHECK} Your personal language now follows the server default (**{eff.upper()}**)."
            )
        else:
            confirm = (
                f"{DaletAtoms.GLYPH_CHECK} Tu idioma personal se ha actualizado a **Español**."
                if norm_lang == "es"
                else f"{DaletAtoms.GLYPH_CHECK} Your personal language has been set to **English**."
            )
        await ctx.send(confirm)

    # ------------------------------------------------------------------
    # d.link / d.unlink (Multi-servidor)
    # ------------------------------------------------------------------

    @commands.command(name="link")
    async def link(self, ctx, *, args: str = None):
        """Vincula tu cuenta de Discord con tu perfil de osu! (soporta -aka, -rx, -ap, -gatari, -modo)."""
        lang = await self._resolve_lang(ctx)
        is_es = lang.startswith("es")
        if not args or not args.strip():
            linked_summary = ""
            try:
                if hasattr(self.repo, "get_linked_accounts"):
                    accounts = await self.repo.get_linked_accounts(ctx.author.id)
                    if isinstance(accounts, dict) and accounts:
                        rows_txt = "\n".join(
                            f"{DaletAtoms.GLYPH_SUB} **{OsuPresenter.server_title(srv)}**: `{uname}`"
                            for srv, uname in accounts.items()
                        )
                        hdr = "Cuentas vinculadas actualmente:" if is_es else "Currently linked accounts:"
                        linked_summary = f"\n\n{hdr}\n{rows_txt}"
            except Exception:
                pass
            msg = (
                f"{DaletAtoms.GLYPH_POINTER} Uso: `d.link <usuario> [-aka|-rx|-ap|-gatari] [-std|-mania|-taiko|-ctb]`{linked_summary}"
                if is_es
                else f"{DaletAtoms.GLYPH_POINTER} Usage: `d.link <username> [-aka|-rx|-ap|-gatari] [-std|-mania|-taiko|-ctb]`{linked_summary}"
            )
            return await ctx.send(msg)

        server = "bancho"
        mode = None
        user_tokens = []
        for part in args.split():
            low = part.lower().strip()
            stripped = low.lstrip("-")
            if low.startswith("-") and stripped in SERVER_FLAG_ALIASES:
                server = self._merge_server_flag(server, SERVER_FLAG_ALIASES[stripped])
            elif low.startswith("-") and stripped in MODE_FLAG_ALIASES:
                mode = MODE_FLAG_ALIASES[stripped]
            else:
                user_tokens.append(part)

        osu_username = self._clean_username_tokens(user_tokens)
        if not osu_username:
            return await ctx.send(
                f"{DaletAtoms.GLYPH_CROSS} Especifica tu nombre de usuario de osu! (ej: `d.link tu_nombre -gatari`)."
                if is_es
                else f"{DaletAtoms.GLYPH_CROSS} Specify your osu! username (e.g. `d.link your_name -gatari`)."
            )
        if osu_username.startswith("<@") and osu_username.endswith(">"):
            return await ctx.send(
                f"{DaletAtoms.GLYPH_CROSS} Escribe tu nombre de usuario de osu!, no una mención de Discord."
                if is_es
                else f"{DaletAtoms.GLYPH_CROSS} Enter your osu! username, not a Discord mention."
            )

        srv_label = OsuPresenter.server_title(server)
        try:
            async with ctx.typing():
                user_data = await self.osu.get_user(osu_username, mode=mode or "osu", server=server)

            if not user_data or "statistics" not in user_data:
                return await ctx.send(
                    f"{DaletAtoms.GLYPH_CROSS} no encontré a `{osu_username}` en **{srv_label}**."
                    if is_es
                    else f"{DaletAtoms.GLYPH_CROSS} couldn't find `{osu_username}` on **{srv_label}**."
                )

            stats = user_data.get("statistics", {}) or {}
            pp = float(stats.get("pp", 0.0) or 0.0)
            gr = stats.get("global_rank")
            cr = stats.get("country_rank")
            acc = float(stats.get("hit_accuracy", 0.0) or 0.0)
            resolved_mode = (mode or user_data.get("playmode") or "osu").lower().strip()

            await self.repo.link_account(
                ctx.author.id,
                user_data["username"],
                user_data["id"],
                resolved_mode,
                pp,
                gr,
                cr,
                acc,
                server=server,
            )

            if server == "bancho":
                try:
                    await self.bot.analytics_repo.record_osu_snapshot(ctx.author.id, pp, gr, cr, acc, resolved_mode)
                except Exception:
                    pass

            mode_label = OsuPresenter.mode_title(resolved_mode)
            msg = (
                f"{DaletAtoms.GLYPH_CHECK} cuenta vinculada con éxito a **{user_data['username']}** (`{srv_label}` · `{mode_label}`)."
                if is_es
                else f"{DaletAtoms.GLYPH_CHECK} account linked to **{user_data['username']}** (`{srv_label}` · `{mode_label}`)."
            )
            await ctx.send(msg)

        except OsuUserNotFoundError:
            await ctx.send(
                f"{DaletAtoms.GLYPH_CROSS} no encontré a `{osu_username}` en **{srv_label}**."
                if is_es
                else f"{DaletAtoms.GLYPH_CROSS} couldn't find `{osu_username}` on **{srv_label}**."
            )
        except Exception as e:
            logger.error(f"Error en d.link ({server} / {osu_username}): {e}", exc_info=True)
            await ctx.send(
                f"{DaletAtoms.GLYPH_CROSS} error al vincular la cuenta en **{srv_label}**."
                if is_es
                else f"{DaletAtoms.GLYPH_CROSS} failed to link account on **{srv_label}**."
            )

    @commands.command(name="unlink")
    async def unlink(self, ctx, *, args: str = None):
        """Desvincula tu cuenta de osu! (general o de un servidor específico con -aka/-rx/-gatari)."""
        lang = await self._resolve_lang(ctx)
        is_es = lang.startswith("es")
        server = None
        if args:
            for part in args.split():
                low = part.lower().strip()
                stripped = low.lstrip("-")
                if stripped in SERVER_FLAG_ALIASES:
                    cand = SERVER_FLAG_ALIASES[stripped]
                    server = self._merge_server_flag(server or "bancho", cand)
                elif stripped == "all":
                    server = None

        try:
            await self.repo.unlink_account(ctx.author.id, server=server)
            if server:
                srv_label = OsuPresenter.server_title(server)
                msg = (
                    f"{DaletAtoms.GLYPH_CHECK} vinculación con **{srv_label}** eliminada."
                    if is_es
                    else f"{DaletAtoms.GLYPH_CHECK} unlinked your **{srv_label}** account."
                )
            else:
                msg = (
                    f"{DaletAtoms.GLYPH_CHECK} vinculación con osu! eliminada."
                    if is_es
                    else f"{DaletAtoms.GLYPH_CHECK} osu! account unlinked."
                )
            await ctx.send(msg)
        except Exception as e:
            logger.error(f"Error en unlink: {e}")
            await ctx.send(f"{DaletAtoms.GLYPH_CROSS} error al desvincular.")

    # ------------------------------------------------------------------
    # d.op — Perfil (con atajos Bathbot/owo: d.opm, d.opt, d.opc)
    # ------------------------------------------------------------------

    async def _run_profile(self, ctx, args: str | None, default_mode: str = "osu"):
        username, mode, server = await self._parse_args(ctx, args, default_mode=default_mode)
        if not username:
            return

        server_lang = await self._resolve_lang(ctx)
        try:
            async with ctx.typing():
                user = await self.osu.get_user(username, mode, server=server)

            embed = OsuPresenter.build_profile_card(user, mode, lang=server_lang)
            msg = await ctx.send(embed=embed)
            await self._maybe_snapshot(ctx.author.id, username, user, mode=mode, server=server)
            # Spec-032: logros de perfil (pp total, rank) si es tu cuenta vinculada
            await finish_profile_card(
                self.bot,
                msg,
                embed,
                discord_id=ctx.author.id,
                server_id=ctx.guild.id if ctx.guild else None,
                queried_username=username,
                server=server,
                mode=mode,
                user_data=user,
                lang=server_lang,
            )

        except Exception as e:
            logger.error(f"Error en op para {username} ({server}): {e}")
            srv_label = OsuPresenter.server_title(server)
            await ctx.send(f"{DaletAtoms.GLYPH_CROSS} no pude obtener el perfil de '{username}' en {srv_label}.")

    @commands.command(name="op", aliases=["osuProfile", "profile", "o", *PROFILE_MODE_ALIASES])
    async def osu_profile(self, ctx, *, args: str = None):
        """Muestra el perfil completo de osu! de un jugador (d.op mania, o los atajos d.opm/d.opt/d.opc)."""
        await self._run_profile(ctx, args, default_mode=mode_from_alias(ctx.invoked_with, PROFILE_MODE_ALIASES))

    # ------------------------------------------------------------------
    # d.orecent / d.or / d.rs / d.rp — Jugadas recientes con filtros y atajos de modo
    # ------------------------------------------------------------------

    async def _run_recent(self, ctx, args: str | None, default_mode: str = "osu", default_filter: str = "last"):
        username, mode, filter_by, mods_filter, server = await self._parse_osu_filter_args(
            ctx, args, default_filter=default_filter, default_mode=default_mode
        )
        if not username:
            return
        if filter_by not in ("last", "best", "pass"):
            filter_by = default_filter

        server_lang = await self._resolve_lang(ctx)
        try:
            fetch_limit = 50 if (filter_by != "last" or mods_filter) else 1
            include_fails = 0 if filter_by == "pass" else 1
            async with ctx.typing():
                user = await self.osu.get_user(username, mode, server=server)
                recent = await self.osu.get_user_recent_scores(
                    user["id"], mode, limit=fetch_limit, include_fails=include_fails, server=server
                )

            if not recent:
                return await ctx.send(
                    f"{DaletAtoms.GLYPH_POINTER} {t('osu.no_recent', server_lang, username=username, mode=mode)}"
                )

            filtered = OsuPresenter.filter_recent_scores(recent, filter_by=filter_by, mods_filter=mods_filter)
            if not filtered:
                return await ctx.send(
                    f"{DaletAtoms.GLYPH_POINTER} {t('osu.no_recent_filtered', server_lang, username=username, mode=mode)}"
                )

            target_list = filtered[:1]
            await self.osu.enrich_scores_with_attributes(target_list, mode=mode)
            if hasattr(self.osu, "enrich_scores_with_pp"):
                await self.osu.enrich_scores_with_pp(target_list, mode=mode, max_maps=1)

            bm0 = (target_list[0].get("beatmap") or {}) if target_list else {}
            if bm0.get("id") and hasattr(self.osu, "remember_channel_map"):
                self.osu.remember_channel_map(ctx.channel.id, int(bm0["id"]), mode)

            embed = OsuPresenter.build_recent_card(
                user.get("username", username),
                mode,
                target_list[0],
                user_data=user,
                lang=server_lang,
                filter_by=filter_by,
                mods_filter=mods_filter,
            )
            msg = await ctx.send(embed=embed)
            # Spec-029: hitos + línea de Dalet (edita el mensaje ya enviado)
            await finish_recent_card(
                self.bot,
                msg,
                embed,
                discord_id=ctx.author.id,
                server_id=ctx.guild.id if ctx.guild else None,
                queried_username=username,
                server=server,
                mode=mode,
                play=target_list[0],
                user_data=user,
                lang=server_lang,
            )

        except Exception as e:
            logger.error(f"Error en orecent ({server}): {e}")
            await ctx.send(f"{DaletAtoms.GLYPH_POINTER} error obteniendo jugada reciente de '{username}'.")

    @commands.command(name="orecent", aliases=["or", "rs", "recent", "r", *RECENT_MODE_ALIASES])
    async def osu_recent(self, ctx, *, args: str = None):
        """Muestra tu última jugada de osu! (soporta filtros: best, pass, +mods, -modo, -aka/-rx/-gatari)."""
        mode = mode_from_alias(ctx.invoked_with, RECENT_MODE_ALIASES)
        await self._run_recent(ctx, args, default_mode=mode, default_filter="last")

    @commands.command(name="recentpass", aliases=["rp"])
    async def osu_recent_pass(self, ctx, *, args: str = None):
        """Atajo directo para mostrar el último pass reciente sin fallos (d.rp)."""
        await self._run_recent(ctx, args, default_mode="osu", default_filter="pass")

    # ------------------------------------------------------------------
    # d.otop / d.top / d.rb — Top plays con filtros y atajos de modo
    # ------------------------------------------------------------------

    async def _run_top(self, ctx, args: str | None, default_mode: str = "osu", default_sort: str = "pp"):
        username, mode, sort_by, mods_filter, server = await self._parse_osu_filter_args(
            ctx, args, default_filter=default_sort, default_mode=default_mode
        )
        if not username:
            return
        if sort_by == "best":
            sort_by = "pp"
        elif sort_by not in ("pp", "recent", "acc"):
            sort_by = default_sort

        server_lang = await self._resolve_lang(ctx)
        try:
            async with ctx.typing():
                user = await self.osu.get_user(username, mode, server=server)
                best = await self.osu.get_user_best_scores(user["id"], mode, limit=100, server=server)

            if not best:
                return await ctx.send(f"{DaletAtoms.GLYPH_POINTER} **{username}** no tiene plays en {mode}.")

            filtered_best = OsuPresenter.filter_and_sort_top_scores(best, sort_by=sort_by, mods_filter=mods_filter)
            if not filtered_best:
                return await ctx.send(
                    f"{DaletAtoms.GLYPH_POINTER} {t('osu.top_none_filtered', server_lang, username=username, mode=mode)}"
                )

            await self.osu.enrich_scores_with_attributes(filtered_best[:5], mode=mode)
            if hasattr(self.osu, "enrich_scores_with_pp"):
                await self.osu.enrich_scores_with_pp(filtered_best[:5], mode=mode, max_maps=5)

            embed = OsuPresenter.build_top_card(
                user,
                filtered_best,
                mode=mode,
                lang=server_lang,
                sort_by=sort_by,
                mods_filter=mods_filter,
            )

            chart_file = OsuPresenter.generate_pp_chart(username, filtered_best, lang=server_lang)
            if chart_file:
                embed.set_image(url="attachment://pp_distribution.png")
                msg = await ctx.send(embed=embed, file=chart_file)
            else:
                msg = await ctx.send(embed=embed)
            # Spec-029: hitos + línea de Dalet (edita el mensaje ya enviado)
            await finish_top_card(
                self.bot,
                msg,
                embed,
                discord_id=ctx.author.id,
                server_id=ctx.guild.id if ctx.guild else None,
                queried_username=username,
                server=server,
                mode=mode,
                scores=best,
                shown=filtered_best,
                user_data=user,
                lang=server_lang,
                sort_by=sort_by,
            )

        except Exception as e:
            logger.error(f"Error en otop ({server}): {e}")
            await ctx.send(f"{DaletAtoms.GLYPH_POINTER} error obteniendo top plays de '{username}'.")

    @commands.command(name="otop", aliases=["top", "osutop", "topplays", *TOP_MODE_ALIASES])
    async def osu_top(self, ctx, *, args: str = None):
        """Muestra tus mejores plays (soporta filtros: recent/rb/-r, acc/-a, +mods, -modo, -aka/-rx/-gatari)."""
        mode = mode_from_alias(ctx.invoked_with, TOP_MODE_ALIASES)
        await self._run_top(ctx, args, default_mode=mode, default_sort="pp")

    @commands.command(name="recentbest", aliases=["rb"])
    async def osu_recent_best(self, ctx, *, args: str = None):
        """Atajo directo para mostrar los mejores plays recientes del Top 100 (d.rb)."""
        await self._run_top(ctx, args, default_mode="osu", default_sort="recent")

    # ------------------------------------------------------------------
    # d.usercompare / d.vs — Comparar dos jugadores
    # ------------------------------------------------------------------

    @commands.command(name="usercompare", aliases=["vs", "ucompare", "uc", "ocmp"])
    async def osu_usercompare(self, ctx, *args):
        """Compara perfiles de osu! frente a frente. Uso: d.usercompare [user1] <user2> [-modo] [-aka|-rx|-gatari]"""
        mode = "osu"
        server = "bancho"
        players = []
        for part in args:
            low = part.lower().strip()
            stripped = low.lstrip("-")
            if low.startswith("-") and stripped in SERVER_FLAG_ALIASES:
                server = self._merge_server_flag(server, SERVER_FLAG_ALIASES[stripped])
            elif low.startswith("-") and stripped in MODE_FLAG_ALIASES:
                mode = MODE_FLAG_ALIASES[stripped]
            else:
                players.append(part)

        server_lang = await self._resolve_lang(ctx)

        if len(players) >= 2:
            u1_name = players[0]
            u2_name = players[1]
        elif len(players) == 1:
            linked_name = await self.repo.get_linked_username(ctx.author.id, server=server)
            if not linked_name:
                return await ctx.send(f"{DaletAtoms.GLYPH_POINTER} {t('osu.compare_need_link', server_lang)}")
            u1_name = linked_name
            u2_name = players[0]
        else:
            return await ctx.send(
                f"{DaletAtoms.GLYPH_POINTER} Uso: `d.usercompare [usuario1] <usuario2> [-modo] [-aka|-rx|-gatari]` (o `d.vs`)"
            )

        try:
            async with ctx.typing():
                u1_data, u2_data = await asyncio.gather(
                    self.osu.get_user(u1_name, mode, server=server),
                    self.osu.get_user(u2_name, mode, server=server),
                )

                b1, b2 = await asyncio.gather(
                    self.osu.get_user_best_scores(u1_data["id"], mode=mode, limit=100, server=server),
                    self.osu.get_user_best_scores(u2_data["id"], mode=mode, limit=100, server=server),
                    return_exceptions=True,
                )
                b1_list = b1 if isinstance(b1, list) else []
                b2_list = b2 if isinstance(b2, list) else []

                await asyncio.gather(
                    self.osu.enrich_scores_with_attributes(b1_list[:12], mode=mode),
                    self.osu.enrich_scores_with_attributes(b2_list[:12], mode=mode),
                    return_exceptions=True,
                )

                skills1 = OsuAnalyzer.calculate_skills(b1_list, mode=mode, lang=server_lang)
                skills2 = OsuAnalyzer.calculate_skills(b2_list, mode=mode, lang=server_lang)
                common_maps = OsuAnalyzer.find_common_top_maps(b1_list, b2_list, limit=3)

                verdict_text = None
                try:
                    pp1 = float((u1_data.get("statistics") or {}).get("pp") or 0.0)
                    pp2 = float((u2_data.get("statistics") or {}).get("pp") or 0.0)
                    dom1 = skills1.get("dominant_skill", "Aim")
                    dom2 = skills2.get("dominant_skill", "Aim")
                    cw1 = common_maps.get("wins1", 0)
                    cw2 = common_maps.get("wins2", 0)
                    tot_c = common_maps.get("total_common", 0)
                    is_es = server_lang.startswith("es")
                    if is_es:
                        cmp_prompt = (
                            f"ROL: Eres Dalet, analista mordaz de osu! ({mode}).\n"
                            f"TAREA: Escribe un veredicto de duelo (MÁX 2 ORACIONES CORTAS, 25-35 palabras) entre {u1_data.get('username', u1_name)} ({pp1:.0f}pp, fuerte en {dom1}) "
                            f"y {u2_data.get('username', u2_name)} ({pp2:.0f}pp, fuerte en {dom2}). "
                            f"Mapas en común en su Top: {tot_c} ({cw1} a {cw2}). Di quién domina y por qué con sarcasmo ingenioso sin ser cruel."
                        )
                        sys_ov = "Eres Dalet. Da un veredicto técnico y sarcástico de 1-2 oraciones sobre este duelo de osu!."
                    else:
                        cmp_prompt = (
                            f"ROLE: You are Dalet, sharp osu! analyst ({mode}).\n"
                            f"TASK: Write a 1-2 sentence duel verdict (25-35 words) comparing {u1_data.get('username', u1_name)} ({pp1:.0f}pp, best at {dom1}) "
                            f"vs {u2_data.get('username', u2_name)} ({pp2:.0f}pp, best at {dom2}). "
                            f"Shared Top Maps: {tot_c} ({cw1}-{cw2}). Declare who takes the crown with witty dry humor."
                        )
                        sys_ov = "You are Dalet. Give a sharp 1-2 sentence technical verdict on this osu! duel."
                    verdict_text = await self.bot.nlp_service.generate_reply(
                        cmp_prompt,
                        "Compare Verdict",
                        u1_name,
                        max_tokens_override=280,
                        system_prompt_override=sys_ov,
                        language=server_lang,
                    )
                except Exception:
                    verdict_text = None

                embed = OsuPresenter.build_compare_card(
                    u1_data,
                    u2_data,
                    skills1=skills1,
                    skills2=skills2,
                    mode=mode,
                    lang=server_lang,
                    common_maps_data=common_maps,
                    verdict_text=verdict_text,
                )
            await ctx.send(embed=embed)
        except Exception as e:
            logger.error(f"Error en compare: {e}")
            await ctx.send(f"{DaletAtoms.GLYPH_POINTER} error comparando perfiles.")

    # ------------------------------------------------------------------
    # d.rank — Ranking del servidor
    # ------------------------------------------------------------------

    @commands.command(name="rank", aliases=["osurank", "lb"])
    async def osu_server_rank(self, ctx, *, args: str = None):
        """Muestra el ranking osu! entre los jugadores vinculados en este servidor."""
        mode = "osu"
        if args:
            for part in args.split():
                low = part.lower().strip()
                if low.startswith("-") and low[1:] in MODE_FLAG_ALIASES:
                    mode = MODE_FLAG_ALIASES[low[1:]]
                elif low in MODE_FLAG_ALIASES:
                    mode = MODE_FLAG_ALIASES[low]

        server_lang = await self._resolve_lang(ctx)

        if not ctx.guild:
            return await ctx.send(f"{DaletAtoms.GLYPH_POINTER} Este comando solo funciona dentro de un servidor.")

        try:
            async with ctx.typing():
                guild_member_ids = {str(m.id) for m in ctx.guild.members if not m.bot}
                all_rows = await self.repo.get_ranking(mode=mode, limit=500)

                def _get_val(r, *keys, default=""):
                    if isinstance(r, dict):
                        for k in keys:
                            if k in r and r[k] is not None:
                                return r[k]
                        return default
                    for k in keys:
                        try:
                            v = r[k]
                            if v is not None:
                                return v
                        except Exception:
                            pass
                    return default

                server_rows = []
                for row in all_rows:
                    uid = str(_get_val(row, "UserID", "userid", 0, default=""))
                    if uid and uid in guild_member_ids:
                        server_rows.append(row)
                        if len(server_rows) >= 15:
                            break

            if not server_rows:
                return await ctx.send(f"{DaletAtoms.GLYPH_POINTER} {t('rank.empty', server_lang)}")

            mode_label = OsuPresenter.mode_title(mode)
            title_txt = (
                f"✦ Ranking osu! del Servidor — {mode_label}"
                if server_lang.startswith("es")
                else f"✦ Server osu! Leaderboard — {mode_label}"
            )
            embed = discord.Embed(title=title_txt, color=DaletAtoms.COLOR_PRIMARY)

            lines = []
            medals = ["✦", "◈", "◇"]
            for i, row in enumerate(server_rows):
                medal = medals[i] if i < 3 else f"`#{i + 1}`"
                osu_name = _get_val(row, "OsuUsername", "osuusername", "UserName", "username", 1, default="??")
                pp = float(_get_val(row, "PP", "pp", 5, default=0) or 0)
                acc = float(_get_val(row, "Accuracy", "accuracy", 8, default=0) or 0)
                gr = _get_val(row, "GlobalRank", "globalrank", 6, default=None)
                gr_str = f" │ `#{int(gr):,}`" if gr else ""
                lines.append(f"{medal} **{osu_name}** — **{pp:,.0f}pp** │ `{acc:.2f}%`{gr_str}")

            embed.description = "\n\n".join(lines)
            footer_txt = (
                f"{len(server_rows)} jugadores vinculados en este servidor"
                if server_lang.startswith("es")
                else f"{len(server_rows)} linked players in this server"
            )
            DaletMolecules_footer = f"{footer_txt} {DaletAtoms.GLYPH_PIPE} osu! {mode_label}"
            embed.set_footer(text=DaletMolecules_footer)
            await ctx.send(embed=embed)

        except Exception as e:
            logger.error(f"Error en rank: {e}")
            await ctx.send(f"{DaletAtoms.GLYPH_CROSS} {t('rank.error', server_lang)}")

    # ------------------------------------------------------------------
    # d.progress — Gráfico de progreso de PP
    # ------------------------------------------------------------------

    @commands.command(name="progress", aliases=["prog"])
    async def osu_progress(self, ctx, member: discord.Member = None, mode: str = "osu"):
        """Muestra tu gráfico de progreso de PP a lo largo del tiempo."""
        member = member or ctx.author
        server_lang = await self._resolve_lang(ctx)
        mode_clean = (mode or "osu").lower().strip()
        mode_clean = {"std": "osu", "standard": "osu", "ctb": "fruits", "catch": "fruits"}.get(mode_clean, mode_clean)
        if mode_clean not in ("osu", "taiko", "fruits", "mania"):
            mode_clean = "osu"

        try:
            async with ctx.typing():
                history = await self.bot.analytics_repo.get_osu_progress(member.id, mode=mode_clean, limit=30)
                username = await self.repo.get_linked_username(member.id, server="bancho")
                if (not history or len(history) < 2) and username:
                    try:
                        live_user = await self.osu_service.get_user(username, mode=mode_clean)
                        if live_user and isinstance(live_user, dict):
                            st = live_user.get("statistics", {}) or {}
                            await self.bot.analytics_repo.record_osu_snapshot(
                                member.id,
                                float(st.get("pp", 0.0) or 0.0),
                                st.get("global_rank"),
                                st.get("country_rank"),
                                float(st.get("hit_accuracy", 0.0) or 0.0),
                                mode_clean,
                            )
                            history = await self.bot.analytics_repo.get_osu_progress(
                                member.id, mode=mode_clean, limit=30
                            )
                    except Exception as snap_err:
                        logger.debug(f"[ProgressSnapshot] Error tomando snapshot en vivo: {snap_err}")

            if not history or len(history) < 2:
                snap_count = len(history) if history else 0
                return await ctx.send(
                    f"{DaletAtoms.GLYPH_POINTER} {t('osu.progress_need_snapshots', server_lang)} (`{snap_count}/2`)"
                )

            loop = asyncio.get_running_loop()
            chart_file = await loop.run_in_executor(
                None, OsuPresenter.generate_progress_chart, member.display_name, history, server_lang
            )

            display_name = username or member.display_name
            embed = discord.Embed(
                title=f"✦ {t('osu.progress_title', server_lang, username=display_name, mode=OsuPresenter.mode_title(mode_clean))}",
                color=DaletAtoms.COLOR_PRIMARY,
            )

            first_pp = float(history[-1]["pp"] or 0.0)
            last_pp = float(history[0]["pp"] or 0.0)
            delta = last_pp - first_pp
            delta_str = f"+{delta:.1f}pp" if delta >= 0 else f"{delta:.1f}pp"

            embed.add_field(
                name=f"{DaletAtoms.GLYPH_POINTER} {t('osu.progress_summary', server_lang)}",
                value=(
                    f"{DaletAtoms.GLYPH_POINTER} **{t('osu.progress_current_pp', server_lang)}**: `{last_pp:,.1f}pp`\n"
                    f"{DaletAtoms.GLYPH_POINTER} **{t('osu.progress_change', server_lang)}**: `{delta_str}`\n"
                    f"{DaletAtoms.GLYPH_POINTER} **{t('osu.progress_snapshots', server_lang)}**: `{len(history)}`"
                ),
                inline=False,
            )

            # Spec-032: adelanto de los 3 últimos logros
            add_teaser_field(embed, await teaser_rows(member.id, mode_clean), server_lang)

            if chart_file:
                embed.set_image(url="attachment://progress.png")
                await ctx.send(embed=embed, file=chart_file)
            else:
                await ctx.send(embed=embed)

        except Exception as e:
            logger.error(f"Error en progress: {e}")
            await ctx.send(f"{DaletAtoms.GLYPH_CROSS} error generando el gráfico de progreso.")

    # ------------------------------------------------------------------
    # d.achievements — Spec-032: logros de osu! (gemelo de /achievements)
    # ------------------------------------------------------------------

    @commands.command(name="achievements", aliases=["logros", "ach"])
    async def osu_achievements(self, ctx, member: typing.Optional[discord.Member] = None, *args: str):
        """Muestra los logros de osu! que Dalet ha juntado, por páginas (d.ach @alguien mania plays)."""
        member = member or ctx.author
        server_lang = await self._resolve_lang(ctx)
        mode, category = achievement_args(args)
        mode_clean = clean_achievement_mode(mode)
        try:
            async with ctx.typing():
                view, text = await achievements_response(
                    self.bot,
                    target_id=member.id,
                    target_name=member.display_name,
                    caller_id=ctx.author.id,
                    server_id=ctx.guild.id if ctx.guild else None,
                    mode=mode_clean,
                    lang=server_lang,
                    mode_title=OsuPresenter.mode_title(mode_clean),
                    category=category,
                )
            if text:
                return await ctx.send(text)
            if not view.needs_controls:
                return await ctx.send(embed=view.embed)
            view.message = await ctx.send(embed=view.embed, view=view)
        except Exception as e:
            logger.error(f"Error en d.achievements: {e}", exc_info=e)
            await ctx.send(f"{DaletAtoms.GLYPH_CROSS} {t('errors.generic', server_lang)}")

    # ------------------------------------------------------------------
    # d.coach — Spec-032: coach de replays (gemelo de /coach)
    # ------------------------------------------------------------------

    @commands.command(name="coach")
    async def osu_coach(self, ctx):
        """Analiza un replay .osr adjunto (o el del mensaje al que respondes)."""
        server_lang = await self._resolve_lang(ctx)
        attachment = pick_replay(ctx.message.attachments)
        ref = ctx.message.reference
        if attachment is None and ref is not None:
            msg = ref.resolved if isinstance(ref.resolved, discord.Message) else None
            if msg is None and ref.message_id:
                try:
                    msg = await ctx.channel.fetch_message(ref.message_id)
                except Exception:
                    msg = None
            attachment = pick_replay(msg.attachments) if msg is not None else None
        if attachment is None:
            from services.cooldowns import osu_cooldowns

            osu_cooldowns.release(ctx.author.id, "osu_coach")
            any_file = ctx.message.attachments[0] if ctx.message.attachments else None
            key = "coach.not_osr" if any_file is not None else "coach.no_file"
            return await ctx.reply(t(key, server_lang), mention_author=False)
        status = await ctx.reply(
            f"{DaletAtoms.GLYPH_POINTER} {t('coach.analyzing', server_lang)}", mention_author=False
        )
        async with ctx.typing():
            embed, text, spent = await run_coach(
                self.bot,
                attachment,
                user_id=ctx.author.id,
                server_id=ctx.guild.id if ctx.guild else None,
                lang=server_lang,
            )
        if text:
            if not spent:
                from services.cooldowns import osu_cooldowns

                osu_cooldowns.release(ctx.author.id, "osu_coach")
            return await status.edit(content=text)
        await status.edit(content=None, embed=embed)

    # ------------------------------------------------------------------
    # d.op1s — #1s del usuario
    # ------------------------------------------------------------------

    @commands.command(name="op1s", aliases=["firsts", "1s"])
    async def osu_firsts(self, ctx, *, args: str = None):
        """Muestra los #1 globales del jugador en osu!."""
        username, mode, server = await self._parse_args(ctx, args)
        if not username:
            return

        server_lang = await self._resolve_lang(ctx)

        try:
            async with ctx.typing():
                user = await self.osu.get_user(username, mode, server=server)
                firsts = await self.osu.get_user_firsts(user["id"], mode, limit=10, server=server)

            if not firsts:
                return await ctx.send(
                    f"{DaletAtoms.GLYPH_POINTER} {t('osu.firsts_none', server_lang, username=username, mode=OsuPresenter.mode_title(mode))}"
                )

            await self.osu.enrich_scores_with_attributes(firsts[:10], mode=mode)
            if hasattr(self.osu, "enrich_scores_with_pp"):
                await self.osu.enrich_scores_with_pp(firsts[:10], mode=mode, max_maps=10)
            embed = OsuPresenter.build_firsts_card(
                user.get("username", username), firsts, user_data=user, mode=mode, lang=server_lang
            )
            await ctx.send(embed=embed)

        except Exception as e:
            logger.error(f"Error en op1s: {e}")
            await ctx.send(f"{DaletAtoms.GLYPH_CROSS} error obteniendo los #1s de '{username}'.")

    # ------------------------------------------------------------------
    # d.skills / d.skill — Desglose de habilidades osu! (Skill Breakdown)
    # ------------------------------------------------------------------

    @commands.command(name="skills", aliases=["skill", "osk", "oa", "oc", "osuAnalyze"])
    async def osu_skills(self, ctx, *, args: str = None):
        """Desglose de habilidades (Aim, Speed, Acc, Stamina, Reading) con veredicto consciente de nivel."""
        username, mode, _, mods_filter, server = await self._parse_osu_filter_args(ctx, args, default_filter="pp")
        if not username:
            return

        server_lang = await self._resolve_lang(ctx)

        try:
            async with ctx.typing():
                user = await self.osu.get_user(username, mode, server=server)
                best = await self.osu.get_user_best_scores(user["id"], mode, limit=100, server=server)

            if not best:
                return await ctx.send(
                    f"{DaletAtoms.GLYPH_POINTER} **{username}** no tiene mejores jugadas registradas en {mode}."
                )

            target_scores = best
            if mods_filter:
                target_scores = OsuPresenter.filter_and_sort_top_scores(best, sort_by="pp", mods_filter=mods_filter)
                if not target_scores:
                    return await ctx.send(
                        f"{DaletAtoms.GLYPH_POINTER} {t('osu.top_none_filtered', server_lang, username=username, mode=mode)}"
                    )

            await self.osu.enrich_scores_with_attributes(target_scores[:15], mode=mode)

            # 1. Calcular habilidades ponderadas según el modo
            skills_data = OsuAnalyzer.calculate_skills(target_scores, mode=mode, lang=server_lang)

            # 2. Construir prompt y fallback consciente de arquetipo y rango (APEX_TITAN, ALL_ROUNDER, SPECIALIST, RISING_GRINDER)
            verdict_ctx = OsuAnalyzer.build_skill_verdict_context(
                user.get("username", username),
                user,
                skills_data,
                mode=mode,
                lang=server_lang,
                server=server,
            )

            def _is_valid_roast(txt: str) -> bool:
                if not txt or not isinstance(txt, str):
                    return False
                t_str = txt.strip()
                words = t_str.split()
                if len(words) < 5:
                    return False
                if t_str[-1] not in ('.', '!', '?', '"', '”', '*'):
                    return False
                dangling = (
                    ' de',
                    ' que',
                    ' con',
                    ' en',
                    ' por',
                    ' para',
                    ' a',
                    ' del',
                    ' al',
                    ' of',
                    ' to',
                    ' the',
                    ' with',
                    ' and',
                    ' or',
                    ' but',
                    ' in',
                    ' on',
                    ' at',
                )
                clean_no_punct = t_str.rstrip('.!?*"” ').lower()
                for d in dangling:
                    if clean_no_punct.endswith(d):
                        return False
                return True

            roast_text = None
            try:
                roast_text = await self.bot.nlp_service.generate_reply(
                    verdict_ctx["micro_prompt"],
                    "Skill Verdict",
                    user.get("username", username),
                    max_tokens_override=350,
                    system_prompt_override=verdict_ctx["system_override"],
                    language=server_lang,
                )
            except Exception as nlp_err:
                logger.warning(f"No se pudo generar veredicto para skills ({username}): {nlp_err}")

            if not _is_valid_roast(roast_text):
                roast_text = verdict_ctx["fallback_text"]

            embed = OsuPresenter.build_skills_card(
                user, skills_data, roast_text=roast_text, mode=mode, lang=server_lang, mods_filter=mods_filter
            )
            await ctx.send(embed=embed)
            await self._maybe_snapshot(ctx.author.id, username, user, mode=mode, server=server)

        except Exception as e:
            logger.error(f"Error en d.skills para {username}: {e}", exc_info=True)
            await ctx.send(f"{DaletAtoms.GLYPH_POINTER} error calculando el desglose de habilidades.")

    # ------------------------------------------------------------------
    # d.m / d.map & d.c / d.compare — Ficha de beatmap + Compare por mapas (incluye Reply / otros bots)
    # ------------------------------------------------------------------

    @staticmethod
    async def _get_reply_message(ctx):
        """Obtiene el mensaje al que se respondió (Reply) para extraer embeds de otros bots."""
        ref = getattr(getattr(ctx, "message", None), "reference", None)
        if not ref:
            return None
        resolved = getattr(ref, "resolved", None)
        if resolved is not None and not isinstance(resolved, discord.DeletedReferencedMessage):
            return resolved
        msg_id = getattr(ref, "message_id", None)
        if msg_id and getattr(ctx, "channel", None):
            try:
                return await ctx.channel.fetch_message(msg_id)
            except Exception:
                return None
        return None

    async def _detect_context_map_ref(self, ctx) -> tuple[int | None, int | None, str | None]:
        """Detecta mapa en Reply -> Últimos 25 mensajes (Bathbot/owo/Dalet) -> Memoria de canal."""
        ref_msg = await self._get_reply_message(ctx)
        if hasattr(self.osu, "detect_beatmap_from_discord"):
            return await self.osu.detect_beatmap_from_discord(
                getattr(ctx, "channel", None),
                ref_message=ref_msg,
                skip_message_id=getattr(getattr(ctx, "message", None), "id", None),
            )
        cached = self.osu.get_channel_map(ctx.channel.id) if hasattr(self.osu, "get_channel_map") else None
        if cached:
            return cached[0], None, cached[1]
        return None, None, None

    @staticmethod
    def _split_map_ref_and_user_args(raw_args: str | None) -> tuple[str | None, str | None]:
        """Separa URL/ID de beatmap explícito de los argumentos de usuario/mods/servidor para d.c."""
        if not raw_args:
            return None, None
        map_tokens: list[str] = []
        rest_tokens: list[str] = []
        for part in raw_args.split():
            bid, bsid, _ = OsuService.parse_beatmap_reference(part)
            # En d.c solo tratar un token como beatmap explícito si es URL de osu! o ID >= 4 dígitos
            if bid and (not part.isdigit() or len(part) >= 4):
                map_tokens.append(part)
            elif bsid:
                map_tokens.append(part)
            else:
                rest_tokens.append(part)
        map_query = map_tokens[0] if map_tokens else None
        remaining = " ".join(rest_tokens).strip() or None
        return map_query, remaining

    @commands.command(name="m", aliases=["map", "beatmap", "bm"])
    async def osu_map(self, ctx, *, args: str = None):
        """Muestra info detallada de un beatmap y tabla de PP (+mods, -modo, Reply a otro bot, link/ID o búsqueda)."""
        server_lang = await self._resolve_lang(ctx)
        query_text, mods_list, mode_override = OsuService.parse_map_args(args)

        preferred_id = None
        fallback_mode = "osu"
        resolved_query = query_text or None
        if not resolved_query:
            det_bid, det_bsid, det_mode = await self._detect_context_map_ref(ctx)
            if not det_bid and not det_bsid:
                return await ctx.send(t("osu.map_no_recent", server_lang))
            preferred_id = det_bid
            if not preferred_id and det_bsid:
                resolved_query = f"https://osu.ppy.sh/s/{det_bsid}"
            fallback_mode = det_mode or "osu"

        mode_hint = mode_override or fallback_mode

        try:
            async with ctx.typing():
                resolved = await self.osu.resolve_beatmap(
                    query=resolved_query,
                    preferred_id=preferred_id,
                    mode_hint=mode_hint,
                )
                if not resolved or not resolved.get("beatmap"):
                    return await ctx.send(t("osu.map_not_found", server_lang))

                bm = resolved["beatmap"]
                eff_mode = mode_override or resolved.get("mode") or bm.get("mode") or "osu"
                bm_id = int(bm.get("id") or 0)
                pp_table = await self.osu.simulate_map_pp_table(bm_id, mode=eff_mode, mods=mods_list) if bm_id else {}

                if bm_id and hasattr(self.osu, "remember_channel_map"):
                    self.osu.remember_channel_map(ctx.channel.id, bm_id, eff_mode)

            embed = OsuPresenter.build_map_card(
                bm,
                pp_table=pp_table,
                mode=eff_mode,
                mods=mods_list,
                lang=server_lang,
            )
            await ctx.send(embed=embed)

        except Exception as e:
            logger.error(f"Error en d.m ({args}): {e}", exc_info=True)
            await ctx.send(f"{DaletAtoms.GLYPH_CROSS} error consultando el beatmap.")

    @commands.command(name="c", aliases=["compare", "mapcompare", "compareplay", "sc", "scores"])
    async def osu_map_compare(self, ctx, *, args: str = None):
        """Compara tus jugadas (o las de otro jugador) en el último mapa del canal/Reply o un link de beatmap (d.c)."""
        server_lang = await self._resolve_lang(ctx)
        map_query, user_filter_args = self._split_map_ref_and_user_args(args)

        det_bid, det_bsid, det_mode = (None, None, None)
        if not map_query:
            det_bid, det_bsid, det_mode = await self._detect_context_map_ref(ctx)
            if not det_bid and not det_bsid:
                return await ctx.send(t("osu.map_no_recent", server_lang))

        default_mode = det_mode or "osu"
        username, mode, _, mods_filter, server = await self._parse_osu_filter_args(
            ctx, user_filter_args, default_filter="last", default_mode=default_mode
        )
        if not username:
            return

        resolved_query = map_query
        if not resolved_query and not det_bid and det_bsid:
            resolved_query = f"https://osu.ppy.sh/s/{det_bsid}"

        try:
            async with ctx.typing():
                resolved = await self.osu.resolve_beatmap(
                    query=resolved_query,
                    preferred_id=det_bid,
                    mode_hint=mode,
                )
                if not resolved or not resolved.get("beatmap"):
                    return await ctx.send(t("osu.map_not_found", server_lang))

                bm = resolved["beatmap"]
                bm_id = int(bm.get("id") or 0)
                has_explicit_mode = any(
                    tok.lower().startswith("-") and tok.lower().lstrip("-") in MODE_FLAG_ALIASES
                    for tok in (user_filter_args or "").split()
                )
                eff_mode = mode if has_explicit_mode else (det_mode or bm.get("mode") or mode)

                user = await self.osu.get_user(username, eff_mode, server=server)
                all_scores = await self.osu.get_user_beatmap_scores(
                    bm_id, user["id"], mode=eff_mode, server=server, beatmap_data=bm
                )
                total_unfiltered = len(all_scores)
                filtered_scores = (
                    [s for s in all_scores if OsuPresenter.matches_mods(s, mods_filter)] if mods_filter else all_scores
                )
                target_scores = filtered_scores[:6]
                if target_scores:
                    await self.osu.enrich_scores_with_attributes(target_scores, mode=eff_mode)
                    if hasattr(self.osu, "enrich_scores_with_pp"):
                        await self.osu.enrich_scores_with_pp(target_scores, mode=eff_mode, max_maps=1)

                if bm_id and hasattr(self.osu, "remember_channel_map"):
                    self.osu.remember_channel_map(ctx.channel.id, bm_id, eff_mode)

            embed = OsuPresenter.build_map_compare_card(
                user,
                bm,
                target_scores,
                mode=eff_mode,
                mods_filter=mods_filter,
                total_unfiltered=total_unfiltered,
                lang=server_lang,
            )
            await ctx.send(embed=embed)

        except OsuUserNotFoundError as e:
            await ctx.send(f"{DaletAtoms.GLYPH_CROSS} {e}")
        except Exception as e:
            logger.error(f"Error en d.c ({args}): {e}", exc_info=True)
            await ctx.send(f"{DaletAtoms.GLYPH_CROSS} error consultando tus jugadas en el beatmap.")

    # ------------------------------------------------------------------
    # d.rec / d.recommend — Recomendador moderno basado en skills
    # ------------------------------------------------------------------

    @commands.command(name="rec", aliases=["recommend"])
    async def osu_recommend(self, ctx, *, args: str = ""):
        """Recomienda mapas modernos de osu! adaptados a tus skills reales (+mods, estilo, SR)."""
        server_lang = await self._resolve_lang(ctx)
        known_vibes = {
            "auto",
            "aim",
            "jumps",
            "jump",
            "streams",
            "stamina",
            "stream",
            "speed",
            "tech",
            "technical",
            "farm",
            "chill",
            "warmup",
        }
        mode_map = {
            "osu": "osu",
            "std": "osu",
            "o": "osu",
            "taiko": "taiko",
            "t": "taiko",
            "fruits": "fruits",
            "ctb": "fruits",
            "catch": "fruits",
            "mania": "mania",
            "m": "mania",
        }

        vibe = "auto"
        mode = "osu"
        mods_list: list[str] = []
        star_min = None
        star_max = None
        user_tokens: list[str] = []

        for tok in (args or "").split():
            low = tok.lower().strip()
            if low.startswith("-") and low.lstrip("-") in mode_map:
                mode = mode_map[low.lstrip("-")]
            elif low.startswith("+") and len(low) >= 3:
                mods_list.extend(self.osu._clean_rosu_mods(low))
            elif low in known_vibes:
                vibe = low
            elif "-" in low and any(c.isdigit() for c in low):
                parts = low.replace("★", "").replace("*", "").split("-", 1)
                try:
                    star_min, star_max = float(parts[0]), float(parts[1])
                except ValueError:
                    user_tokens.append(tok)
            else:
                user_tokens.append(tok)

        target_user = " ".join(user_tokens).strip() if user_tokens else None
        if not target_user:
            target_user = await self.repo.get_linked_username(ctx.author.id, server="bancho")

        try:
            async with ctx.typing():
                rec_data = await self.osu.recommend_beatmaps_smart(
                    username=target_user,
                    mode=mode,
                    vibe=vibe,
                    mods=mods_list or None,
                    star_min=star_min,
                    star_max=star_max,
                    limit=4,
                    server="bancho",
                )
            embed = OsuPresenter.build_recommend_card(rec_data, lang=server_lang)
            await ctx.send(embed=embed)
        except Exception as e:
            logger.error(f"Error en d.rec ({args}): {e}", exc_info=True)
            await ctx.send(f"{DaletAtoms.GLYPH_CROSS} error buscando recomendaciones de mapas.")


async def setup(bot):
    await bot.add_cog(OsuHandler(bot))
