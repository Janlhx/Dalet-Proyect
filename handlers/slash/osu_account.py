"""Comandos slash de cuenta osu!: link, unlink, progreso, logros, coach y recomendaciones (Spec-034: OsuSlashMixin partido en mixins)."""

import discord
from discord import app_commands

from handlers.dalet_osu_presenter import OsuPresenter
from handlers.modules import osu_actions
from handlers.modules.osu_achievements_view import (
    achievements_response,
)
from handlers.modules.osu_achievements_view import clean_mode as clean_achievement_mode
from handlers.modules.osu_achievements_view import parse_category as parse_achievement_category
from handlers.modules.osu_coach_view import run_coach
from handlers.slash.common import OSU_SERVER_CHOICES, logger
from services.osu_service import OsuUserNotFoundError
from ui.atoms import DaletAtoms
from ui.locales import t


class OsuAccountSlashMixin:
    @app_commands.command(
        name="link", description="Links your Discord account to your osu! profile (Bancho, Akatsuki, or Gatari)."
    )
    @app_commands.describe(username="Your osu! username", server="osu! server (default: Bancho)")
    @app_commands.choices(server=OSU_SERVER_CHOICES)
    async def slash_link(self, interaction: discord.Interaction, username: str, server: str = "bancho"):
        await interaction.response.defer(ephemeral=True)
        srv_label = OsuPresenter.server_title(server)
        try:
            user_data = await self.bot.osu_service.get_user(username, server=server)
            if not user_data or "statistics" not in user_data:
                return await interaction.followup.send(
                    f"{DaletAtoms.GLYPH_CROSS} no encontré a `{username}` en **{srv_label}**.", ephemeral=True
                )
            stats = user_data.get("statistics", {}) or {}
            pp = float(stats.get("pp", 0.0) or 0.0)
            gr = stats.get("global_rank")
            cr = stats.get("country_rank")
            acc = float(stats.get("hit_accuracy", 0.0) or 0.0)
            mode = (user_data.get("playmode") or "osu").lower().strip()

            await self.bot.osu_repo.link_account(
                interaction.user.id,
                user_data["username"],
                user_data["id"],
                mode,
                pp,
                gr,
                cr,
                acc,
                server=server,
            )

            if server == "bancho":
                try:
                    await self.bot.analytics_repo.record_osu_snapshot(
                        interaction.user.id,
                        pp,
                        gr,
                        cr,
                        acc,
                        mode,
                    )
                except Exception:
                    pass

            await interaction.followup.send(
                f"{DaletAtoms.GLYPH_CHECK} vinculado con éxito a **{user_data['username']}** (`{srv_label}`).",
                ephemeral=True,
            )
        except OsuUserNotFoundError:
            await interaction.followup.send(
                f"{DaletAtoms.GLYPH_CROSS} no encontré a `{username}` en **{srv_label}**.", ephemeral=True
            )
        except Exception as e:
            logger.error(f"Error en /link ({server} / {username}): {e}", exc_info=True)
            await interaction.followup.send(
                f"{DaletAtoms.GLYPH_CROSS} error al vincular en **{srv_label}**.", ephemeral=True
            )

    @app_commands.command(name="unlink", description="Unlinks your osu! account from Dalet.")
    @app_commands.describe(server="Optional: unlink only a specific osu! server (leave empty to unlink all)")
    @app_commands.choices(server=OSU_SERVER_CHOICES)
    async def slash_unlink(self, interaction: discord.Interaction, server: str = None):
        await interaction.response.defer(ephemeral=True)
        try:
            await self.bot.osu_repo.unlink_account(interaction.user.id, server=server)
            await interaction.followup.send(f"{DaletAtoms.GLYPH_CHECK} vinculación con osu! eliminada.", ephemeral=True)
        except Exception as e:
            logger.error(f"Error en /unlink: {e}")
            await interaction.followup.send(f"{DaletAtoms.GLYPH_CROSS} error al desvincular.", ephemeral=True)

    @app_commands.command(name="progress", description="Displays your historical PP progress chart over time.")
    @app_commands.describe(
        user="Server member to view progress for (default: yourself)", mode="Game mode (osu, taiko, fruits, mania)"
    )
    async def slash_progress(self, interaction: discord.Interaction, user: discord.Member = None, mode: str = "osu"):
        await interaction.response.defer()
        server_lang = await self._resolve_lang(interaction)
        try:
            reply = await osu_actions.progress_card(
                self.bot, member=user or interaction.user, mode=mode, lang=server_lang
            )
            await self._send_card(interaction, reply)
        except Exception as e:
            logger.error(f"Error en /progress: {e}")
            await interaction.followup.send(
                f"{DaletAtoms.GLYPH_CROSS} error generando el gráfico de progreso.", ephemeral=True
            )

    @app_commands.command(name="achievements", description="Shows the osu! achievements Dalet has collected for you.")
    @app_commands.describe(
        user="Server member to view (default: yourself)",
        mode="Game mode (default: osu)",
        category="Page to open first (default: summary)",
    )
    @app_commands.choices(
        mode=[
            app_commands.Choice(name="osu!standard", value="osu"),
            app_commands.Choice(name="osu!taiko", value="taiko"),
            app_commands.Choice(name="osu!catch", value="fruits"),
            app_commands.Choice(name="osu!mania", value="mania"),
        ],
        category=[
            app_commands.Choice(name="Summary", value="summary"),
            app_commands.Choice(name="Progress", value="progress"),
            app_commands.Choice(name="Plays", value="plays"),
            app_commands.Choice(name="With Dalet", value="dalet_use"),
            app_commands.Choice(name="Secrets", value="dalet"),
        ],
    )
    async def slash_achievements(
        self,
        interaction: discord.Interaction,
        user: discord.Member = None,
        mode: str = "osu",
        category: str = "summary",
    ):
        """Spec-032: gemelo de d.achievements (alias d.logros, d.ach)."""
        await interaction.response.defer()
        target = user or interaction.user
        server_lang = await self._resolve_lang(interaction)
        mode_clean = clean_achievement_mode(mode)
        try:
            view, text = await achievements_response(
                self.bot,
                target_id=target.id,
                target_name=target.display_name,
                caller_id=interaction.user.id,
                server_id=interaction.guild_id,
                mode=mode_clean,
                lang=server_lang,
                mode_title=OsuPresenter.mode_title(mode_clean),
                category=parse_achievement_category(category),
            )
            if text:
                return await interaction.followup.send(text)
            if not view.needs_controls:
                return await interaction.followup.send(embed=view.embed)
            view.message = await interaction.followup.send(embed=view.embed, view=view, wait=True)
        except Exception as e:
            logger.error(f"Error en /achievements: {e}", exc_info=e)
            await interaction.followup.send(
                f"{DaletAtoms.GLYPH_CROSS} {t('errors.generic', server_lang)}", ephemeral=True
            )

    @app_commands.command(
        name="coach", description="Analyzes an osu! replay (.osr): timing, misses and what you did well."
    )
    @app_commands.describe(replay="Your .osr replay file (osu!standard)")
    async def slash_coach(self, interaction: discord.Interaction, replay: discord.Attachment):
        """Spec-032: gemelo de d.coach. Mide el replay; Dalet solo comenta lo medido."""
        server_lang = await self._resolve_lang(interaction)
        if not str(replay.filename).lower().endswith(".osr"):
            from services.cooldowns import osu_cooldowns

            osu_cooldowns.release(interaction.user.id, "osu_coach")
            return await interaction.response.send_message(
                f"{DaletAtoms.GLYPH_CROSS} {t('coach.not_osr', server_lang)}", ephemeral=True
            )
        await interaction.response.defer()
        embed, text, spent = await run_coach(
            self.bot,
            replay,
            user_id=interaction.user.id,
            server_id=interaction.guild_id,
            lang=server_lang,
        )
        if text:
            if not spent:
                from services.cooldowns import osu_cooldowns

                osu_cooldowns.release(interaction.user.id, "osu_coach")
            return await interaction.followup.send(text, ephemeral=True)
        await interaction.followup.send(embed=embed)

    @app_commands.command(
        name="recommend", description="Recommends modern osu! beatmaps tailored to your skills and mods."
    )
    @app_commands.describe(
        style="Map style (auto, aim, streams, speed, tech, farm, chill, warmup)",
        mods="Optional mods (e.g. HDDT, HR, NM)",
        username="osu! username (defaults to your linked account)",
        mode="Game mode (osu, taiko, fruits, mania)",
    )
    @app_commands.choices(
        style=[
            app_commands.Choice(name="Auto (by skills)", value="auto"),
            app_commands.Choice(name="Aim / Jumps", value="aim"),
            app_commands.Choice(name="Streams / Stamina", value="streams"),
            app_commands.Choice(name="Speed", value="speed"),
            app_commands.Choice(name="Tech / Reading", value="tech"),
            app_commands.Choice(name="Farm / PP", value="farm"),
            app_commands.Choice(name="Chill", value="chill"),
            app_commands.Choice(name="Warmup", value="warmup"),
        ]
    )
    async def slash_recommend(
        self,
        interaction: discord.Interaction,
        style: str = "auto",
        mods: str = None,
        username: str = None,
        mode: str = "osu",
    ):
        await interaction.response.defer()
        server_lang = await self._resolve_lang(interaction)
        target_user = username
        if not target_user:
            target_user = await self.bot.osu_repo.get_linked_username(interaction.user.id, server="bancho")
        clean_mods = self.bot.osu_service._clean_rosu_mods(mods) if mods else None
        try:
            rec_data = await self.bot.osu_service.recommend_beatmaps_smart(
                username=target_user,
                mode=mode,
                vibe=style,
                mods=clean_mods or None,
                limit=4,
                server="bancho",
            )
            embed = OsuPresenter.build_recommend_card(rec_data, lang=server_lang)
            await interaction.followup.send(embed=embed)
        except Exception as e:
            logger.error(f"Error en /recommend: {e}")
            await interaction.followup.send(
                f"{DaletAtoms.GLYPH_CROSS} error generando recomendaciones.", ephemeral=True
            )
