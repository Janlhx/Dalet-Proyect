"""Comandos d. de tarjetas osu! (adaptadores de handlers/modules/osu_actions.py) (Spec-034 fase 2: OsuHandler partido en mixins)."""

import discord
from discord.ext import commands

from handlers.dalet_osu_presenter import OsuPresenter
from handlers.modules import osu_actions
from handlers.prefix.common import (
    MODE_FLAG_ALIASES,
    PROFILE_MODE_ALIASES,
    RECENT_MODE_ALIASES,
    SERVER_FLAG_ALIASES,
    TOP_MODE_ALIASES,
    logger,
    mode_from_alias,
)
from ui.atoms import DaletAtoms
from ui.locales import t


class OsuCardCommands:
    async def _send_card(self, ctx, reply: osu_actions.CardReply) -> None:
        """Envía lo que devolvió una acción compartida y corre sus pasos posteriores."""
        if reply.text:
            await ctx.send(reply.text)
            return
        if reply.file:
            msg = await ctx.send(embed=reply.embed, file=reply.file)
        else:
            msg = await ctx.send(embed=reply.embed)
        if reply.finish:
            await reply.finish(msg)

    async def _run_profile(self, ctx, args: str | None, default_mode: str = "osu"):
        username, mode, server = await self._parse_args(ctx, args, default_mode=default_mode)
        if not username:
            return

        server_lang = await self._resolve_lang(ctx)
        try:
            async with ctx.typing():
                reply = await osu_actions.profile_card(
                    self.bot,
                    username=username,
                    mode=mode,
                    server=server,
                    lang=server_lang,
                    discord_id=ctx.author.id,
                    server_id=ctx.guild.id if ctx.guild else None,
                )
            await self._send_card(ctx, reply)
        except Exception as e:
            logger.error(f"Error en op para {username} ({server}): {e}")
            srv_label = OsuPresenter.server_title(server)
            await ctx.send(f"{DaletAtoms.GLYPH_CROSS} no pude obtener el perfil de '{username}' en {srv_label}.")

    @commands.command(name="op", aliases=["osuProfile", "profile", "o", *PROFILE_MODE_ALIASES])
    async def osu_profile(self, ctx, *, args: str = None):
        """Muestra el perfil completo de osu! de un jugador (d.op mania, o los atajos d.opm/d.opt/d.opc)."""
        await self._run_profile(ctx, args, default_mode=mode_from_alias(ctx.invoked_with, PROFILE_MODE_ALIASES))

    async def _run_recent(self, ctx, args: str | None, default_mode: str = "osu", default_filter: str = "last"):
        username, mode, filter_by, mods_filter, server = await self._parse_osu_filter_args(
            ctx, args, default_filter=default_filter, default_mode=default_mode
        )
        if not username:
            return

        server_lang = await self._resolve_lang(ctx)
        try:
            async with ctx.typing():
                reply = await osu_actions.recent_card(
                    self.bot,
                    username=username,
                    mode=mode,
                    filter_by=filter_by,
                    mods=mods_filter,
                    server=server,
                    lang=server_lang,
                    discord_id=ctx.author.id,
                    server_id=ctx.guild.id if ctx.guild else None,
                    channel_id=ctx.channel.id,
                    default_filter=default_filter,
                )
            await self._send_card(ctx, reply)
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

    async def _run_top(self, ctx, args: str | None, default_mode: str = "osu", default_sort: str = "pp"):
        username, mode, sort_by, mods_filter, server = await self._parse_osu_filter_args(
            ctx, args, default_filter=default_sort, default_mode=default_mode
        )
        if not username:
            return

        server_lang = await self._resolve_lang(ctx)
        try:
            async with ctx.typing():
                reply = await osu_actions.top_card(
                    self.bot,
                    username=username,
                    mode=mode,
                    sort_by=sort_by,
                    mods=mods_filter,
                    server=server,
                    lang=server_lang,
                    discord_id=ctx.author.id,
                    server_id=ctx.guild.id if ctx.guild else None,
                    default_sort=default_sort,
                )
            await self._send_card(ctx, reply)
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
                reply = await osu_actions.usercompare_card(
                    self.bot, player1=u1_name, player2=u2_name, mode=mode, server=server, lang=server_lang
                )
            await self._send_card(ctx, reply)
        except Exception as e:
            logger.error(f"Error en compare: {e}")
            await ctx.send(f"{DaletAtoms.GLYPH_POINTER} error comparando perfiles.")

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
                reply = await osu_actions.rank_card(self.bot, guild=ctx.guild, mode=mode, lang=server_lang)
            await self._send_card(ctx, reply)
        except Exception as e:
            logger.error(f"Error en rank: {e}")
            await ctx.send(f"{DaletAtoms.GLYPH_CROSS} {t('rank.error', server_lang)}")

    @commands.command(name="progress", aliases=["prog"])
    async def osu_progress(self, ctx, member: discord.Member = None, mode: str = "osu"):
        """Muestra tu gráfico de progreso de PP a lo largo del tiempo."""
        member = member or ctx.author
        server_lang = await self._resolve_lang(ctx)
        try:
            async with ctx.typing():
                reply = await osu_actions.progress_card(self.bot, member=member, mode=mode, lang=server_lang)
            await self._send_card(ctx, reply)
        except Exception as e:
            logger.error(f"Error en progress: {e}")
            await ctx.send(f"{DaletAtoms.GLYPH_CROSS} error generando el gráfico de progreso.")

    @commands.command(name="op1s", aliases=["firsts", "1s"])
    async def osu_firsts(self, ctx, *, args: str = None):
        """Muestra los #1 globales del jugador en osu!."""
        username, mode, server = await self._parse_args(ctx, args)
        if not username:
            return

        server_lang = await self._resolve_lang(ctx)
        try:
            async with ctx.typing():
                reply = await osu_actions.firsts_card(
                    self.bot, username=username, mode=mode, server=server, lang=server_lang
                )
            await self._send_card(ctx, reply)
        except Exception as e:
            logger.error(f"Error en op1s: {e}")
            await ctx.send(f"{DaletAtoms.GLYPH_CROSS} error obteniendo los #1s de '{username}'.")

    @commands.command(name="skills", aliases=["skill", "osk", "oa", "oc", "osuAnalyze"])
    async def osu_skills(self, ctx, *, args: str = None):
        """Desglose de habilidades (Aim, Speed, Acc, Stamina, Reading) con veredicto consciente de nivel."""
        username, mode, _, mods_filter, server = await self._parse_osu_filter_args(ctx, args, default_filter="pp")
        if not username:
            return

        server_lang = await self._resolve_lang(ctx)

        try:
            async with ctx.typing():
                reply = await osu_actions.skills_card(
                    self.bot,
                    username=username,
                    mode=mode,
                    mods=mods_filter,
                    server=server,
                    lang=server_lang,
                    discord_id=ctx.author.id,
                )
            await self._send_card(ctx, reply)

        except Exception as e:
            logger.error(f"Error en d.skills para {username}: {e}", exc_info=True)
            await ctx.send(f"{DaletAtoms.GLYPH_POINTER} error calculando el desglose de habilidades.")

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
