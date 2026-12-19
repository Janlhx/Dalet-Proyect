"""Comandos slash de administración del servidor (Spec-034 fase 2: SlashCommands partido en mixins)."""

import discord
from discord import app_commands

from handlers.slash.common import logger
from ui.atoms import DaletAtoms
from ui.locales import t
from ui.molecules import DaletMolecules


class AdminSlashMixin:
    @app_commands.command(name="lock", description="[ADMIN] Blocks Dalet interactions and commands in this channel.")
    @app_commands.checks.has_permissions(administrator=True)
    async def slash_lock(self, interaction: discord.Interaction):
        server_lang = "en"
        if interaction.guild_id:
            server_lang = await self.bot.admin_repo.get_server_language(interaction.guild_id)
        try:
            await self.bot.admin_repo.set_channel_lock(
                interaction.channel_id, interaction.channel.name, interaction.guild_id, interaction.guild.name, True
            )
            await interaction.response.send_message(
                t("admin.lock_success", server_lang, channel=interaction.channel.mention), ephemeral=True
            )
        except Exception as e:
            logger.error(f"Error en /lock: {e}")
            await interaction.response.send_message(t("admin.lock_error", server_lang), ephemeral=True)

    @app_commands.command(
        name="unlock", description="[ADMIN] Unblocks Dalet interactions and commands in this channel."
    )
    @app_commands.checks.has_permissions(administrator=True)
    async def slash_unlock(self, interaction: discord.Interaction):
        server_lang = "en"
        if interaction.guild_id:
            server_lang = await self.bot.admin_repo.get_server_language(interaction.guild_id)
        try:
            await self.bot.admin_repo.set_channel_lock(
                interaction.channel_id, interaction.channel.name, interaction.guild_id, interaction.guild.name, False
            )
            await interaction.response.send_message(
                t("admin.unlock_success", server_lang, channel=interaction.channel.mention), ephemeral=True
            )
        except Exception as e:
            logger.error(f"Error en /unlock: {e}")
            await interaction.response.send_message(t("admin.unlock_error", server_lang), ephemeral=True)

    @app_commands.command(
        name="proactive", description="[ADMIN] Enables or disables proactive AI chat in this channel."
    )
    @app_commands.describe(enabled="True to enable, False to disable")
    @app_commands.checks.has_permissions(administrator=True)
    async def slash_proactive(self, interaction: discord.Interaction, enabled: bool):
        server_lang = "en"
        if interaction.guild_id:
            server_lang = await self.bot.admin_repo.get_server_language(interaction.guild_id)
        try:
            await self.bot.user_repo.set_channel_proactive(
                interaction.channel_id, interaction.channel.name, interaction.guild_id, enabled
            )
            status_str = t("admin.enabled", server_lang) if enabled else t("admin.disabled", server_lang)
            await interaction.response.send_message(
                t("admin.proactive_status", server_lang, status=status_str, channel=interaction.channel.mention),
                ephemeral=True,
            )
        except Exception as e:
            logger.error(f"Error en /proactive: {e}")
            await interaction.response.send_message(f"{DaletAtoms.GLYPH_CROSS} Error", ephemeral=True)

    @app_commands.command(
        name="reactive", description="[ADMIN] When Dalet answers in this server: all, mention only, or off."
    )
    @app_commands.describe(mode="all: @, replies and her name | mention: only @Dalet or replies | off: never")
    @app_commands.choices(
        mode=[
            app_commands.Choice(name="all", value="all"),
            app_commands.Choice(name="mention", value="mention"),
            app_commands.Choice(name="off", value="off"),
        ]
    )
    @app_commands.checks.has_permissions(administrator=True)
    async def slash_reactive(self, interaction: discord.Interaction, mode: app_commands.Choice[str]):
        server_lang = "en"
        if interaction.guild_id:
            server_lang = await self.bot.admin_repo.get_server_language(interaction.guild_id)
        try:
            await self.bot.user_repo.set_server_reply_mode(interaction.guild_id, interaction.guild.name, mode.value)
            await interaction.response.send_message(
                t("admin.reply_mode_set", server_lang, mode=t(f"admin.reply_mode_{mode.value}", server_lang)),
                ephemeral=True,
            )
        except Exception as e:
            logger.error(f"Error en /reactive: {e}", exc_info=e)
            await interaction.response.send_message(f"{DaletAtoms.GLYPH_CROSS} Error", ephemeral=True)

    @app_commands.command(
        name="channelstatus", description="Displays security lock and AI status for the current channel."
    )
    async def slash_channelstatus(self, interaction: discord.Interaction):
        lang = await self._resolve_lang(interaction)
        if not interaction.guild:
            return await interaction.response.send_message(f"{DaletAtoms.GLYPH_CROSS} Server only.", ephemeral=True)
        try:
            is_locked = await self.bot.admin_repo.is_channel_locked(interaction.channel_id)
            is_proactive = await self.bot.user_repo.is_channel_proactive(interaction.channel_id)
            reply_mode = await self.bot.user_repo.get_server_reply_mode(interaction.guild_id)

            embed = discord.Embed(
                title=t("admin.cs_title", lang, channel=interaction.channel.name),
                color=DaletAtoms.COLOR_ERROR if is_locked else DaletAtoms.COLOR_SUCCESS,
            )
            embed.add_field(
                name=t("admin.cs_commands", lang),
                value=t("admin.cs_blocked", lang) if is_locked else t("admin.cs_active", lang),
                inline=False,
            )
            embed.add_field(
                name=t("admin.cs_proactive", lang),
                value=t("admin.cs_on", lang) if is_proactive else t("admin.cs_off", lang),
                inline=True,
            )
            embed.add_field(
                name=t("admin.cs_reactive", lang), value=t(f"admin.reply_mode_{reply_mode}", lang), inline=True
            )
            DaletMolecules.add_standard_footer(embed, context_text="Dalet")
            await interaction.response.send_message(embed=embed, ephemeral=True)
        except Exception as e:
            logger.error(f"Error en /channelstatus: {e}")
            await interaction.response.send_message(f"{DaletAtoms.GLYPH_CROSS} Error", ephemeral=True)

    @app_commands.command(name="setwelcome", description="[ADMIN] Sets the welcome message channel for this server.")
    @app_commands.describe(channel="Channel where Dalet will send welcome messages")
    @app_commands.checks.has_permissions(administrator=True)
    async def slash_setwelcome(self, interaction: discord.Interaction, channel: discord.TextChannel):
        server_lang = "en"
        if interaction.guild_id:
            server_lang = await self.bot.admin_repo.get_server_language(interaction.guild_id)
        try:
            await self.bot.admin_repo.set_welcome_channel(interaction.guild_id, channel.id)
            await interaction.response.send_message(
                t("admin.setwelcome_success", server_lang, channel=channel.mention), ephemeral=True
            )
        except Exception as e:
            logger.error(f"Error en /setwelcome: {e}")
            await interaction.response.send_message(t("admin.setwelcome_error", server_lang), ephemeral=True)

    @app_commands.command(
        name="removewelcome", description="[ADMIN] Removes the welcome channel and disables welcome greetings."
    )
    @app_commands.checks.has_permissions(administrator=True)
    async def slash_removewelcome(self, interaction: discord.Interaction):
        server_lang = "en"
        if interaction.guild_id:
            server_lang = await self.bot.admin_repo.get_server_language(interaction.guild_id)
        try:
            await self.bot.admin_repo.set_welcome_channel(interaction.guild_id, None)
            await interaction.response.send_message(t("admin.removewelcome_success", server_lang), ephemeral=True)
        except Exception as e:
            logger.error(f"Error en /removewelcome: {e}")
            await interaction.response.send_message(t("admin.removewelcome_error", server_lang), ephemeral=True)

    @app_commands.command(name="setname", description="[ADMIN] Sets a custom nickname for Dalet in this server.")
    @app_commands.describe(name="Custom nickname (max 32 characters)")
    @app_commands.checks.has_permissions(administrator=True)
    async def slash_setname(self, interaction: discord.Interaction, name: str):
        server_lang = "en"
        if interaction.guild_id:
            server_lang = await self.bot.admin_repo.get_server_language(interaction.guild_id)
        if len(name) > 32:
            return await interaction.response.send_message(t("admin.name_too_long", server_lang), ephemeral=True)
        try:
            await self.bot.admin_repo.set_server_custom_name(interaction.guild_id, name)
            await interaction.response.send_message(t("admin.setname_success", server_lang, name=name), ephemeral=True)
        except Exception as e:
            logger.error(f"Error en /setname: {e}")
            await interaction.response.send_message(t("admin.setname_error", server_lang), ephemeral=True)

    @app_commands.command(
        name="language", description="Configures your personal language preference or the server default language."
    )
    @app_commands.describe(
        language="Choose language: English, Español, or Auto (follow server default)",
        scope="Apply to your personal profile (default) or the entire server (Admin only)",
    )
    @app_commands.choices(
        language=[
            app_commands.Choice(name="Español", value="es"),
            app_commands.Choice(name="English", value="en"),
            app_commands.Choice(name="Auto (Follow Server Default)", value="auto"),
        ],
        scope=[
            app_commands.Choice(name="Personal (Only for me)", value="user"),
            app_commands.Choice(name="Server Default (Admin only)", value="server"),
        ],
    )
    async def slash_language(
        self,
        interaction: discord.Interaction,
        language: str = None,
        scope: str = "user",
    ):
        if not language:
            user_pref = await self.bot.admin_repo.get_user_language(interaction.user.id)
            srv_pref = (
                await self.bot.admin_repo.get_server_language(interaction.guild_id) if interaction.guild_id else "en"
            )
            u_str = user_pref.upper() if user_pref else f"AUTO ({srv_pref.upper()})"
            return await interaction.response.send_message(
                f"{DaletAtoms.GLYPH_POINTER} Personal language: **{u_str}** │ Server default: **{srv_pref.upper()}**.\n"
                f"{DaletAtoms.GLYPH_SUB} Use `/language [language] [scope]` or `d.lang es|en|auto` to change it.",
                ephemeral=True,
            )

        if scope == "server":
            if not interaction.guild_id or not interaction.user.guild_permissions.administrator:
                return await interaction.response.send_message(
                    f"{DaletAtoms.GLYPH_CROSS} You need Administrator permissions to change the server default language.",
                    ephemeral=True,
                )
            srv_code = "en" if language == "auto" else language
            await self.bot.admin_repo.set_server_language(
                interaction.guild_id, srv_code, interaction.guild.name if interaction.guild else None
            )
            if srv_code == "es":
                return await interaction.response.send_message(
                    f"{DaletAtoms.EMOJI_DALET} Idioma del servidor actualizado a **Español**. Dalet responderá y mostrará estadísticas en español por defecto.",
                    ephemeral=False,
                )
            return await interaction.response.send_message(
                f"{DaletAtoms.EMOJI_DALET} Server language updated to **English**. Dalet will now chat and format statistics in English by default.",
                ephemeral=False,
            )

        # Scope = user (cualquier usuario puede elegir su idioma personal)
        await self.bot.admin_repo.set_user_language(
            interaction.user.id,
            None if language == "auto" else language,
            str(interaction.user),
        )
        new_eff = await self._resolve_lang(interaction)
        if language == "auto":
            msg = (
                f"{DaletAtoms.GLYPH_CHECK} Tu idioma personal ahora sigue el del servidor (**{new_eff.upper()}**)."
                if new_eff.startswith("es")
                else f"{DaletAtoms.GLYPH_CHECK} Your personal language now follows the server default (**{new_eff.upper()}**)."
            )
        elif language == "es":
            msg = f"{DaletAtoms.GLYPH_CHECK} Tu idioma personal ha sido actualizado a **Español**."
        else:
            msg = f"{DaletAtoms.GLYPH_CHECK} Your personal language has been set to **English**."
        await interaction.response.send_message(msg, ephemeral=True)
