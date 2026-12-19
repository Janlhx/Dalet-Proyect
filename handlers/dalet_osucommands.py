from discord.ext import commands

from handlers.dalet_osu_presenter import OsuPresenter
from handlers.modules import osu_actions
from handlers.prefix.common import (  # noqa: F401  (re-export: imports existentes siguen funcionando)
    FILTER_FLAG_ALIASES,
    MODE_FLAG_ALIASES,
    PROFILE_MODE_ALIASES,
    RECENT_MODE_ALIASES,
    SERVER_FLAG_ALIASES,
    SERVER_PRIMARY_FLAG,
    TOP_MODE_ALIASES,
    VALID_MODES,
    logger,
    mode_from_alias,
)
from handlers.prefix.osu_account import OsuAccountCommands
from handlers.prefix.osu_cards import OsuCardCommands
from handlers.prefix.osu_maps import OsuMapCommands
from ui.atoms import DaletAtoms


class OsuHandler(OsuAccountCommands, OsuCardCommands, OsuMapCommands, commands.Cog, name="osu!"):
    """Comandos de osu! — perfil, jugadas, análisis, multi-servidor y ranking."""

    def __init__(self, bot):
        self.bot = bot
        self.osu = bot.osu_service
        self.repo = bot.osu_repo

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
        """Actualiza stats cacheadas y snapshot diario si consultó su propia cuenta (compartido con /)."""
        await osu_actions.sync_snapshot(self.bot, discord_id, queried_username, user_data, mode=mode, server=server)

    # ------------------------------------------------------------------
    # d.lang / d.language — Preferencia de idioma personal o de servidor
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # d.link / d.unlink (Multi-servidor)
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # d.op — Perfil (con atajos Bathbot/owo: d.opm, d.opt, d.opc)
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # d.orecent / d.or / d.rs / d.rp — Jugadas recientes con filtros y atajos de modo
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # d.otop / d.top / d.rb — Top plays con filtros y atajos de modo
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # d.usercompare / d.vs — Comparar dos jugadores
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # d.rank — Ranking del servidor
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # d.progress — Gráfico de progreso de PP
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # d.achievements — Spec-032: logros de osu! (gemelo de /achievements)
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # d.coach — Spec-032: coach de replays (gemelo de /coach)
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # d.op1s — #1s del usuario
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # d.skills / d.skill — Desglose de habilidades osu! (Skill Breakdown)
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # d.m / d.map & d.c / d.compare — Ficha de beatmap + Compare por mapas (incluye Reply / otros bots)
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # d.rec / d.recommend — Recomendador moderno basado en skills
    # ------------------------------------------------------------------


async def setup(bot):
    await bot.add_cog(OsuHandler(bot))
