"""Comandos slash de osu! (adaptadores de handlers/modules/osu_actions.py) (Spec-034 fase 2: SlashCommands partido en mixins)."""

import discord
from discord import app_commands

from handlers.modules import osu_actions
from handlers.slash.common import OSU_SERVER_CHOICES, logger
from handlers.slash.osu_account import OsuAccountSlashMixin
from services.osu_service import OsuService, OsuUserNotFoundError
from ui.atoms import DaletAtoms
from ui.locales import t


class OsuSlashMixin(OsuAccountSlashMixin):
    async def _sync_slash_snapshot(
        self, discord_id: int, queried_username: str, user_data: dict, mode: str = "osu", server: str = "bancho"
    ):
        """Actualiza stats cacheadas y snapshot diario si consultó su propia cuenta (compartido con d.)."""
        await osu_actions.sync_snapshot(self.bot, discord_id, queried_username, user_data, mode=mode, server=server)

    async def _send_card(self, interaction: discord.Interaction, reply: osu_actions.CardReply) -> None:
        """Envía lo que devolvió una acción compartida y corre sus pasos posteriores."""
        if reply.text:
            await interaction.followup.send(reply.text, ephemeral=reply.private)
            return
        if reply.file:
            msg = await interaction.followup.send(embed=reply.embed, file=reply.file, wait=True)
        else:
            msg = await interaction.followup.send(embed=reply.embed, wait=True)
        if reply.finish:
            await reply.finish(msg)

    @app_commands.command(name="op", description="Displays full osu! profile, rank, and stats for a player.")
    @app_commands.describe(
        username="osu! username (or leave empty for your linked account)",
        mode="Game mode (default: osu)",
        server="osu! server (Bancho, Akatsuki, Akatsuki Relax, Gatari)",
    )
    @app_commands.choices(
        mode=[
            app_commands.Choice(name="osu!standard", value="osu"),
            app_commands.Choice(name="osu!taiko", value="taiko"),
            app_commands.Choice(name="osu!catch", value="fruits"),
            app_commands.Choice(name="osu!mania", value="mania"),
        ],
        server=OSU_SERVER_CHOICES,
    )
    async def slash_op(
        self, interaction: discord.Interaction, username: str = None, mode: str = "osu", server: str = "bancho"
    ):
        await interaction.response.defer()
        try:
            uname = username
            if not uname:
                uname = await self.bot.osu_repo.get_linked_username(interaction.user.id, server=server)
            if not uname:
                return await interaction.followup.send(
                    f"{DaletAtoms.GLYPH_CROSS} no tienes cuenta vinculada. usa `/link` primero.", ephemeral=True
                )
            reply = await osu_actions.profile_card(
                self.bot,
                username=uname,
                mode=mode,
                server=server,
                lang=await self._resolve_lang(interaction),
                discord_id=interaction.user.id,
                server_id=interaction.guild_id,
            )
            await self._send_card(interaction, reply)
        except Exception as e:
            logger.error(f"Error en /op: {e}")
            await interaction.followup.send(f"{DaletAtoms.GLYPH_CROSS} error obteniendo el perfil.", ephemeral=True)

    @app_commands.command(name="firsts", description="Displays global #1 scores for a player.")
    @app_commands.describe(
        username="osu! username (or leave empty for your linked account)",
        mode="Game mode (default: osu)",
        server="osu! server (default: Bancho)",
    )
    @app_commands.choices(
        mode=[
            app_commands.Choice(name="osu!standard", value="osu"),
            app_commands.Choice(name="osu!taiko", value="taiko"),
            app_commands.Choice(name="osu!catch", value="fruits"),
            app_commands.Choice(name="osu!mania", value="mania"),
        ],
        server=OSU_SERVER_CHOICES,
    )
    async def slash_firsts(
        self, interaction: discord.Interaction, username: str = None, mode: str = "osu", server: str = "bancho"
    ):
        await interaction.response.defer()
        try:
            uname = username
            if not uname:
                uname = await self.bot.osu_repo.get_linked_username(interaction.user.id, server=server)
            if not uname:
                return await interaction.followup.send(
                    f"{DaletAtoms.GLYPH_CROSS} no tienes cuenta vinculada.", ephemeral=True
                )
            reply = await osu_actions.firsts_card(
                self.bot, username=uname, mode=mode, server=server, lang=await self._resolve_lang(interaction)
            )
            await self._send_card(interaction, reply)
        except Exception as e:
            logger.error(f"Error en /firsts: {e}")
            await interaction.followup.send(f"{DaletAtoms.GLYPH_CROSS} error obteniendo #1s globales.", ephemeral=True)

    @app_commands.command(
        name="recent",
        description="Displays your most recent osu! play with optional session-best, pass-only, or mod filters.",
    )
    @app_commands.describe(
        username="osu! username (or leave empty for your linked account)",
        mode="Game mode",
        filter="Filter recent plays: last play, best play in last 24h, or last pass without fails",
        mods="Filter by mods (e.g. DT, HDDT, HR, NM)",
        server="osu! server (Bancho, Akatsuki, Akatsuki Relax, Gatari)",
    )
    @app_commands.choices(
        mode=[
            app_commands.Choice(name="osu!standard", value="osu"),
            app_commands.Choice(name="osu!taiko", value="taiko"),
            app_commands.Choice(name="osu!catch", value="fruits"),
            app_commands.Choice(name="osu!mania", value="mania"),
        ],
        filter=[
            app_commands.Choice(name="Last Play (Default)", value="last"),
            app_commands.Choice(name="Recent Best (Best in 24h)", value="best"),
            app_commands.Choice(name="Last Pass (Ignore Fails)", value="pass"),
        ],
        server=OSU_SERVER_CHOICES,
    )
    async def slash_recent(
        self,
        interaction: discord.Interaction,
        username: str = None,
        mode: str = "osu",
        filter: str = "last",
        mods: str = None,
        server: str = "bancho",
    ):
        await interaction.response.defer()
        uname = username
        if not uname:
            uname = await self.bot.osu_repo.get_linked_username(interaction.user.id, server=server)
        if not uname:
            return await interaction.followup.send(
                f"{DaletAtoms.GLYPH_POINTER} no tienes cuenta vinculada.", ephemeral=True
            )
        try:
            reply = await osu_actions.recent_card(
                self.bot,
                username=uname,
                mode=mode,
                filter_by=filter,
                mods=mods,
                server=server,
                lang=await self._resolve_lang(interaction),
                discord_id=interaction.user.id,
                server_id=interaction.guild_id,
                channel_id=interaction.channel_id,
            )
            await self._send_card(interaction, reply)
        except Exception as e:
            logger.error(f"Error en /recent: {e}")
            await interaction.followup.send(f"{DaletAtoms.GLYPH_POINTER} error obteniendo la jugada.", ephemeral=True)

    @app_commands.command(
        name="top",
        description="Displays your top 5 osu! scores sorted by PP, Recent Best, Accuracy, or filtered by mods.",
    )
    @app_commands.describe(
        username="osu! username (or leave empty for your linked account)",
        mode="Game mode",
        filter="Sort order: Highest PP (default), Recent Best (newest in top 100), or Highest Accuracy",
        mods="Filter top 100 plays by mods (e.g. DT, HDDT, HR, NM)",
        server="osu! server (Bancho, Akatsuki, Akatsuki Relax, Gatari)",
    )
    @app_commands.choices(
        mode=[
            app_commands.Choice(name="osu!standard", value="osu"),
            app_commands.Choice(name="osu!taiko", value="taiko"),
            app_commands.Choice(name="osu!catch", value="fruits"),
            app_commands.Choice(name="osu!mania", value="mania"),
        ],
        filter=[
            app_commands.Choice(name="Highest PP (Default)", value="pp"),
            app_commands.Choice(name="Recent Best (Newest in Top 100)", value="recent"),
            app_commands.Choice(name="Highest Accuracy", value="acc"),
        ],
        server=OSU_SERVER_CHOICES,
    )
    async def slash_top(
        self,
        interaction: discord.Interaction,
        username: str = None,
        mode: str = "osu",
        filter: str = "pp",
        mods: str = None,
        server: str = "bancho",
    ):
        await interaction.response.defer()
        uname = username
        if not uname:
            uname = await self.bot.osu_repo.get_linked_username(interaction.user.id, server=server)
        if not uname:
            return await interaction.followup.send(
                f"{DaletAtoms.GLYPH_POINTER} no tienes cuenta vinculada.", ephemeral=True
            )
        try:
            reply = await osu_actions.top_card(
                self.bot,
                username=uname,
                mode=mode,
                sort_by=filter,
                mods=mods,
                server=server,
                lang=await self._resolve_lang(interaction),
                discord_id=interaction.user.id,
                server_id=interaction.guild_id,
            )
            await self._send_card(interaction, reply)
        except Exception as e:
            logger.error(f"Error en /top: {e}")
            await interaction.followup.send(f"{DaletAtoms.GLYPH_POINTER} error obteniendo top plays.", ephemeral=True)

    @app_commands.command(
        name="map", description="Displays beatmap info, mod-adjusted difficulty stats, and PP table (95/98/99/100%)."
    )
    @app_commands.describe(
        query="Beatmap URL, ID, or search keywords (leave empty for last beatmap shown in channel)",
        mods="Optional mods to simulate (e.g. HDDT, HR, HDHR, DT)",
        mode="Optional game mode conversion",
    )
    @app_commands.choices(
        mode=[
            app_commands.Choice(name="Auto / Beatmap Default", value="auto"),
            app_commands.Choice(name="osu!standard", value="osu"),
            app_commands.Choice(name="osu!taiko", value="taiko"),
            app_commands.Choice(name="osu!catch", value="fruits"),
            app_commands.Choice(name="osu!mania", value="mania"),
        ]
    )
    async def slash_map(
        self,
        interaction: discord.Interaction,
        query: str = None,
        mods: str = None,
        mode: str = "auto",
    ):
        await interaction.response.defer()
        server_lang = await self._resolve_lang(interaction)

        q_clean, q_mods, q_mode = OsuService.parse_map_args(query)
        mods_list = list(dict.fromkeys((OsuService._clean_rosu_mods(mods) if mods else []) + q_mods))
        mode_override = None if mode == "auto" else mode
        mode_override = q_mode or mode_override

        preferred_id = None
        fallback_mode = "osu"
        resolved_query = q_clean or None
        if not resolved_query:
            det_bid, det_bsid, det_mode = (None, None, None)
            if hasattr(self.bot.osu_service, "detect_beatmap_from_discord"):
                det_bid, det_bsid, det_mode = await self.bot.osu_service.detect_beatmap_from_discord(
                    getattr(interaction, "channel", None)
                )
            elif interaction.channel_id and hasattr(self.bot.osu_service, "get_channel_map"):
                cached = self.bot.osu_service.get_channel_map(interaction.channel_id)
                if cached:
                    det_bid, det_mode = cached[0], cached[1]
            if not det_bid and not det_bsid:
                return await interaction.followup.send(t("osu.map_no_recent", server_lang), ephemeral=True)
            preferred_id = det_bid
            if not preferred_id and det_bsid:
                resolved_query = f"https://osu.ppy.sh/s/{det_bsid}"
            fallback_mode = det_mode or "osu"

        try:
            reply = await osu_actions.map_card(
                self.bot,
                query=resolved_query,
                preferred_id=preferred_id,
                mode_override=mode_override,
                fallback_mode=fallback_mode,
                mods=mods_list,
                lang=server_lang,
                channel_id=interaction.channel_id,
            )
            await self._send_card(interaction, reply)
        except Exception as e:
            logger.error(f"Error en /map: {e}", exc_info=True)
            await interaction.followup.send(f"{DaletAtoms.GLYPH_CROSS} error consultando el beatmap.", ephemeral=True)

    @app_commands.command(
        name="skills",
        description="5-dimension osu! skill radar (Aim, Speed, Acc, Stamina, Reading) with Dalet's verdict.",
    )
    @app_commands.describe(
        username="osu! username (or leave empty for your linked account)",
        mode="Game mode (default: osu)",
        mods="Optional mods filter (e.g. DT, HDDT, HR, NM)",
        server="osu! server (Bancho, Akatsuki, Akatsuki Relax, Gatari)",
    )
    @app_commands.choices(
        mode=[
            app_commands.Choice(name="osu!standard", value="osu"),
            app_commands.Choice(name="osu!taiko", value="taiko"),
            app_commands.Choice(name="osu!catch", value="fruits"),
            app_commands.Choice(name="osu!mania", value="mania"),
        ],
        server=OSU_SERVER_CHOICES,
    )
    async def slash_skills(
        self,
        interaction: discord.Interaction,
        username: str = None,
        mode: str = "osu",
        mods: str = None,
        server: str = "bancho",
    ):
        await interaction.response.defer()
        try:
            uname = username
            if not uname:
                uname = await self.bot.osu_repo.get_linked_username(interaction.user.id, server=server)
            if not uname:
                return await interaction.followup.send(
                    f"{DaletAtoms.GLYPH_POINTER} no tienes cuenta vinculada. usa `/link` primero o especifica un usuario.",
                    ephemeral=True,
                )

            reply = await osu_actions.skills_card(
                self.bot,
                username=uname,
                mode=mode,
                mods=mods,
                server=server,
                lang=await self._resolve_lang(interaction),
                discord_id=interaction.user.id,
            )
            await self._send_card(interaction, reply)
        except Exception as e:
            logger.error(f"Error en /skills: {e}")
            await interaction.followup.send(
                f"{DaletAtoms.GLYPH_POINTER} error calculando las habilidades.", ephemeral=True
            )

    @app_commands.command(name="rank", description="Server osu! leaderboard for linked members.")
    @app_commands.describe(mode="Game mode for leaderboard (default: osu!)")
    @app_commands.choices(
        mode=[
            app_commands.Choice(name="osu!standard", value="osu"),
            app_commands.Choice(name="osu!taiko", value="taiko"),
            app_commands.Choice(name="osu!catch", value="fruits"),
            app_commands.Choice(name="osu!mania", value="mania"),
        ]
    )
    async def slash_rank(self, interaction: discord.Interaction, mode: str = "osu"):
        await interaction.response.defer()
        server_lang = await self._resolve_lang(interaction)
        try:
            reply = await osu_actions.rank_card(self.bot, guild=interaction.guild, mode=mode, lang=server_lang)
            await self._send_card(interaction, reply)
        except Exception as e:
            logger.error(f"Error en /rank: {e}")
            await interaction.followup.send(f"{DaletAtoms.GLYPH_CROSS} {t('rank.error', server_lang)}", ephemeral=True)

    @app_commands.command(
        name="usercompare",
        description="Compares two osu! profiles head-to-head with stats, shared maps, and skill breakdown.",
    )
    @app_commands.describe(
        player1="First player (or leave player2 empty to compare against your linked account)",
        player2="Second player (optional, compares against yourself if omitted)",
        mode="Game mode (default: osu!)",
        server="osu! server (Bancho, Akatsuki, Akatsuki Relax, Gatari)",
    )
    @app_commands.choices(
        mode=[
            app_commands.Choice(name="osu! (Standard)", value="osu"),
            app_commands.Choice(name="osu!taiko", value="taiko"),
            app_commands.Choice(name="osu!catch", value="fruits"),
            app_commands.Choice(name="osu!mania", value="mania"),
        ],
        server=OSU_SERVER_CHOICES,
    )
    async def slash_usercompare(
        self,
        interaction: discord.Interaction,
        player1: str,
        player2: str = None,
        mode: app_commands.Choice[str] = None,
        server: str = "bancho",
    ):
        server_lang = await self._resolve_lang(interaction)

        mode_str = mode.value if mode else "osu"
        p1 = player1.strip()
        p2 = player2.strip() if player2 else None

        if p2:
            u1_name = p1
            u2_name = p2
        else:
            linked_name = await self.bot.osu_repo.get_linked_username(interaction.user.id, server=server)
            if not linked_name:
                return await interaction.response.send_message(
                    f"{DaletAtoms.GLYPH_POINTER} {t('osu.compare_need_link', server_lang)}", ephemeral=True
                )
            u1_name = linked_name
            u2_name = p1

        await interaction.response.defer()
        try:
            reply = await osu_actions.usercompare_card(
                self.bot, player1=u1_name, player2=u2_name, mode=mode_str, server=server, lang=server_lang
            )
            await self._send_card(interaction, reply)
        except Exception as e:
            logger.error(f"Error en /usercompare: {e}")
            await interaction.followup.send(f"{DaletAtoms.GLYPH_POINTER} error comparando perfiles.", ephemeral=True)

    @app_commands.command(
        name="compare",
        description="Shows your (or another player's) saved scores on the latest map in chat or a given beatmap.",
    )
    @app_commands.describe(
        username="osu! username (or leave empty for your linked account)",
        beatmap="Optional beatmap URL, ID, or search (defaults to latest beatmap shown in this channel)",
        mods="Optional mod filter (e.g. HDDT, HR, NM)",
        mode="Optional game mode",
        server="osu! server (Bancho, Akatsuki, Akatsuki Relax, Gatari)",
    )
    @app_commands.choices(
        mode=[
            app_commands.Choice(name="Auto / Beatmap Default", value="auto"),
            app_commands.Choice(name="osu!standard", value="osu"),
            app_commands.Choice(name="osu!taiko", value="taiko"),
            app_commands.Choice(name="osu!catch", value="fruits"),
            app_commands.Choice(name="osu!mania", value="mania"),
        ],
        server=OSU_SERVER_CHOICES,
    )
    async def slash_map_compare(
        self,
        interaction: discord.Interaction,
        username: str = None,
        beatmap: str = None,
        mods: str = None,
        mode: str = "auto",
        server: str = "bancho",
    ):
        await interaction.response.defer()
        server_lang = await self._resolve_lang(interaction)

        uname = username
        if not uname:
            uname = await self.bot.osu_repo.get_linked_username(interaction.user.id, server=server)
        if not uname:
            return await interaction.followup.send(
                f"{DaletAtoms.GLYPH_POINTER} no tienes cuenta vinculada.", ephemeral=True
            )

        det_bid, det_bsid, det_mode = (None, None, None)
        resolved_query = beatmap.strip() if (beatmap and beatmap.strip()) else None
        if not resolved_query:
            if hasattr(self.bot.osu_service, "detect_beatmap_from_discord"):
                det_bid, det_bsid, det_mode = await self.bot.osu_service.detect_beatmap_from_discord(
                    getattr(interaction, "channel", None)
                )
            elif interaction.channel_id and hasattr(self.bot.osu_service, "get_channel_map"):
                cached = self.bot.osu_service.get_channel_map(interaction.channel_id)
                if cached:
                    det_bid, det_mode = cached[0], cached[1]
            if not det_bid and not det_bsid:
                return await interaction.followup.send(t("osu.map_no_recent", server_lang), ephemeral=True)
            if not det_bid and det_bsid:
                resolved_query = f"https://osu.ppy.sh/s/{det_bsid}"

        mode_override = None if mode == "auto" else mode
        try:
            reply = await osu_actions.compare_card(
                self.bot,
                username=uname,
                query=resolved_query,
                preferred_id=det_bid,
                mode_override=mode_override,
                detected_mode=det_mode,
                mode_hint=mode_override or det_mode or "osu",
                mods=mods,
                server=server,
                lang=server_lang,
                channel_id=interaction.channel_id,
            )
            await self._send_card(interaction, reply)
        except OsuUserNotFoundError as e:
            await interaction.followup.send(f"{DaletAtoms.GLYPH_CROSS} {e}", ephemeral=True)
        except Exception as e:
            logger.error(f"Error en /compare: {e}", exc_info=True)
            await interaction.followup.send(
                f"{DaletAtoms.GLYPH_CROSS} error consultando tus jugadas en el beatmap.", ephemeral=True
            )
