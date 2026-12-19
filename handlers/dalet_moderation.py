import logging
from datetime import timedelta
from typing import Literal

import discord
from discord import app_commands
from discord.ext import commands

from services.moderation_service import ModerationResult, ModerationService
from ui.atoms import DaletAtoms
from ui.molecules import DaletMolecules

logger = logging.getLogger("dalet.handlers.moderation")

_SEVERITY_LABELS = {
    "adult": "Contenido adulto/NSFW",
    "illegal": "Contenido ilegal (CP/CSAM)",
    "flood": "Spam / Flood de mensajes",
}
_SEVERITY_COLORS = {
    "adult": DaletAtoms.COLOR_WARNING,
    "illegal": DaletAtoms.COLOR_ERROR,
    "flood": DaletAtoms.COLOR_PURPLE,
}
_ACTION_LABELS = {"notify": "Notificar", "timeout": "Timeout"}
_EXEMPT_MODULE_NAMES = {
    "all": f"{DaletAtoms.EMOJI_DALET} Todo el canal",
    "flood": f"{DaletAtoms.GLYPH_SUB} Anti-Flood",
    "links": f"{DaletAtoms.GLYPH_SUB} Enlaces Adultos",
    "scams": f"{DaletAtoms.GLYPH_SUB} Phishing & Scams",
}


def _effective_action(config: dict, severity: str, is_cross_channel_spam: bool) -> str:
    """
    Decide la acción final (Spec-026: el ban se retiró).

    Configuraciones antiguas con action="ban" o auto_ban_on_illegal=True
    se tratan como timeout; nunca se devuelve "ban".
    """
    stored = config.get("action") or "notify"
    if stored == "ban":
        stored = "timeout"
    if severity == "flood":
        return "timeout"
    if severity == "illegal" and config.get("auto_ban_on_illegal", False):
        return "timeout"
    if is_cross_channel_spam and stored == "notify":
        return "timeout"
    return stored if stored in ("notify", "timeout") else "notify"


class ModerationCog(commands.Cog, name="Moderación"):
    """
    Auto-moderación ligera: anti-flood con timeout y filtros regex de enlaces/scams.
    Opt-in por servidor. Congelada desde Spec-026: solo bug fixes, sin funciones nuevas.
    """

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._mod_service: ModerationService | None = None

    async def cog_load(self):
        self._mod_service = ModerationService()

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or message.webhook_id or not message.guild:
            return

        # Bypass para Administradores y Moderadores con permisos en el servidor
        if isinstance(message.author, discord.Member):
            perms = message.author.guild_permissions
            if perms.administrator or perms.manage_guild or perms.manage_messages:
                return

        config = await self.bot.admin_repo.get_moderation_config(message.guild.id)
        if not config or not config["enabled"]:
            return

        # Chequeo de canales y módulos exentos (ej: spam, mudae, waifu-posting)
        # Soporta canales directos y threads (hilos) creados dentro de canales exentos
        ignored_map = config.get("ignored_channels_map", {})
        ch_id = message.channel.id
        parent_id = getattr(message.channel, "parent_id", None)
        exempt_mods = set(ignored_map.get(ch_id, set()))
        if parent_id and parent_id in ignored_map:
            exempt_mods |= set(ignored_map.get(parent_id, set()))

        if "all" in exempt_mods:
            return

        # 1. Chequeo de Anti-Flood en memoria (Ráfagas rápidas, links duplicados o misma foto repetida)
        if self._mod_service and config.get("anti_flood", True) and "flood" not in exempt_mods:
            att_sig = f"{message.attachments[0].filename}_{message.attachments[0].size}" if message.attachments else ""
            is_flood, flood_reason = self._mod_service.check_flood(
                message.author.id, message.channel.id, message.content or "", attachment_sig=att_sig
            )
            if is_flood:
                flood_result = ModerationResult(
                    flagged=True,
                    severity="flood",
                    confidence=1.0,
                    reason=flood_reason,
                    method="anti_flood",
                )
                await self._handle_violation(message, flood_result, config, is_cross_channel_spam=False)
                return

        # 2. Filtros regex de texto (CSAM siempre activo; enlaces adultos y scams opcionales)
        filter_links = config.get("filter_links", True) and "links" not in exempt_mods
        filter_scams = config.get("filter_scams", True) and "scams" not in exempt_mods

        result = await self._mod_service.scan_message(
            content=message.content or "",
            filter_links=filter_links,
            filter_scams=filter_scams,
        )

        if not result.flagged:
            return

        is_spam = False
        try:
            is_spam = self._mod_service.track_flag(message.author.id, message.channel.id)
        except Exception as e:
            logger.warning(f"Error evaluando cross-channel spam: {e}")

        await self._handle_violation(message, result, config, is_spam)

    async def _handle_violation(
        self,
        message: discord.Message,
        result: ModerationResult,
        config: dict,
        is_cross_channel_spam: bool,
    ):
        guild = message.guild
        author = message.author

        try:
            await message.delete()
            logger.info(
                f"[MOD] Mensaje {message.id} de {author} eliminado por infracción ({result.severity}: {result.reason})"
            )
        except discord.Forbidden:
            logger.warning(
                f"[MOD] Sin permisos (Manage Messages) para borrar mensaje {message.id} en #{message.channel.name}"
            )
        except discord.NotFound:
            pass

        action = _effective_action(config, result.severity, is_cross_channel_spam)

        action_taken = await self._apply_action(author, guild, action, config["timeout_minutes"], result.severity)

        await self._log_to_channel(message, result, config, action_taken, is_cross_channel_spam)

        await self.bot.admin_repo.log_mod_action(
            server_id=guild.id,
            channel_id=message.channel.id,
            user_id=author.id,
            user_name=str(author),
            severity=result.severity,
            method=result.method,
            reason=result.reason,
            action_taken=action_taken,
        )

    async def _apply_action(
        self,
        member: discord.Member,
        guild: discord.Guild,
        action: str,
        timeout_minutes: int,
        severity: str,
    ) -> str:
        # Asegurar que tengamos el objeto Member con roles y permisos en el servidor
        if not isinstance(member, discord.Member):
            member = guild.get_member(member.id)
            if not member:
                return "user_not_in_guild"

        if action == "timeout":
            if not guild.me or not (
                guild.me.guild_permissions.moderate_members or guild.me.guild_permissions.administrator
            ):
                return "timeout_fallido (Dalet no tiene el permiso 'Time out members' / 'Moderar miembros')"
            if member == guild.owner:
                return "timeout_fallido (es owner)"
            if getattr(member, "guild_permissions", None) and member.guild_permissions.administrator:
                return "timeout_fallido (es administrador)"
            if guild.me and member.top_role >= guild.me.top_role:
                return f"timeout_fallido (rol '{member.top_role.name}' >= '{guild.me.top_role.name}')"
            try:
                await member.timeout(
                    timedelta(minutes=timeout_minutes),
                    reason=f"Auto-mod: {severity}",
                )
                return f"timeout_{timeout_minutes}m"
            except discord.Forbidden as e:
                logger.warning(f"Sin permisos para timeout a {member} en {guild}: {e} (código {e.code})")
                return f"timeout_fallido (código {e.code}: {e.text})"

        return "deleted"

    async def _log_to_channel(
        self,
        message: discord.Message,
        result: ModerationResult,
        config: dict,
        action_taken: str,
        is_spam: bool,
    ):
        log_channel_id = config.get("log_channel_id")
        if not log_channel_id:
            return

        channel = message.guild.get_channel(log_channel_id)
        if not channel:
            return

        # Pausa global por bloqueo de IP: la acción de moderación ya se aplicó, solo se omite el aviso
        from services.discord_guard import is_paused

        if is_paused(self.bot):
            logger.info(f"Aviso de moderación omitido (pausa por bloqueo de IP): {action_taken} a {message.author.id}")
            return

        color = _SEVERITY_COLORS.get(result.severity, DaletAtoms.COLOR_WARNING)
        embed = discord.Embed(
            title=f"{DaletAtoms.EMOJI_DALET} Auto-mod — {_SEVERITY_LABELS.get(result.severity, result.severity)}",
            color=color,
        )
        embed.add_field(name="Usuario", value=f"{message.author.mention} (`{message.author}`)", inline=True)
        embed.add_field(name="Canal", value=message.channel.mention, inline=True)
        embed.add_field(name="Método", value=result.method, inline=True)
        embed.add_field(name="Razón", value=result.reason or "—", inline=True)
        embed.add_field(name="Confianza", value=f"{result.confidence:.0%}", inline=True)
        embed.add_field(name="Acción", value=action_taken, inline=True)

        if is_spam:
            embed.add_field(
                name=f"{DaletAtoms.GLYPH_UP} Spam cross-canal", value="Detectado en múltiples canales", inline=False
            )

        if message.content:
            preview = message.content[:200]
            embed.add_field(name="Contenido (preview)", value=f"||{preview}||", inline=False)

        DaletMolecules.add_standard_footer(embed, context_text="Auto-mod")

        mention_prefix = ""
        if result.severity == "illegal":
            mention_prefix = f"{DaletAtoms.GLYPH_UP} **ALERTA CRÍTICA (@here)** — Se detectó y eliminó posible contenido ilegal. Revisión urgente requerida:"
        elif result.severity == "flood":
            mention_prefix = f"{DaletAtoms.GLYPH_UP} **ALERTA DE FLOOD (@here)** — Ráfaga rápida o spam de mensajes repetidos detectado:"
        elif is_spam:
            mention_prefix = f"{DaletAtoms.GLYPH_UP} **ALERTA DE SPAM (@here)** — Usuario detectado enviando spam en múltiples canales:"

        try:
            await channel.send(content=mention_prefix or None, embed=embed)
        except discord.Forbidden:
            logger.warning(f"Sin permisos para enviar al canal de logs de mod ({log_channel_id})")
        except discord.HTTPException as e:
            if e.status == 429:
                from services.discord_guard import pause_for_ip_block

                await pause_for_ip_block(self.bot, e, "mod_log", origin="dalet_moderation")
            else:
                logger.warning(f"No se pudo enviar el aviso de moderación: {e}")

    # ------------------------------------------------------------------
    # Slash commands de configuración modular
    # ------------------------------------------------------------------

    mod_group = app_commands.Group(name="mod", description="Configuración granular de auto-moderación de Dalet.")

    @mod_group.command(name="setup", description="Configuración completa o activación inicial de moderación.")
    @app_commands.describe(
        log_channel="Canal donde se enviarán las alertas (opcional, default: canal actual).",
        action="Acción por defecto al detectar contenido adulto (NSFW).",
        timeout_minutes="Duración del timeout en modo 'timeout' (1-10080 min, default: 10).",
    )
    @app_commands.checks.has_permissions(administrator=True)
    async def mod_setup(
        self,
        interaction: discord.Interaction,
        log_channel: discord.TextChannel | None = None,
        action: Literal["notify", "timeout"] = "notify",
        timeout_minutes: int = 10,
    ):
        await interaction.response.defer(ephemeral=True)
        target_channel = log_channel or interaction.channel

        await self.bot.admin_repo.update_moderation_config(
            server_id=interaction.guild_id,
            enabled=True,
            log_channel_id=target_channel.id,
            action=action,
            auto_ban_on_illegal=False,
            timeout_minutes=max(1, min(timeout_minutes, 10080)),
        )

        embed = discord.Embed(
            title=f"{DaletAtoms.EMOJI_DALET} Moderación activada y configurada",
            color=DaletAtoms.COLOR_SUCCESS,
        )
        embed.add_field(name="Canal de alertas", value=target_channel.mention, inline=True)
        embed.add_field(name="Acción NSFW", value=_ACTION_LABELS[action], inline=True)
        embed.add_field(name="Timeout", value=f"{timeout_minutes} min", inline=True)
        DaletMolecules.add_standard_footer(embed, context_text="Admin • Usa /mod toggle para módulos específicos")
        await interaction.followup.send(embed=embed, ephemeral=True)

    @mod_group.command(name="channel", description="Cambia solo el canal de alertas/logs de moderación.")
    @app_commands.describe(log_channel="Nuevo canal donde se enviarán los reportes.")
    @app_commands.checks.has_permissions(administrator=True)
    async def mod_channel(self, interaction: discord.Interaction, log_channel: discord.TextChannel):
        await interaction.response.defer(ephemeral=True)
        await self.bot.admin_repo.update_moderation_config(
            server_id=interaction.guild_id,
            log_channel_id=log_channel.id,
            enabled=True,
        )
        await interaction.followup.send(
            f"{DaletAtoms.GLYPH_CHECK} Canal de alertas de moderación actualizado a {log_channel.mention}.",
            ephemeral=True,
        )

    @mod_group.command(name="action", description="Cambia la acción para contenido NSFW (notify o timeout).")
    @app_commands.describe(action="Acción a aplicar al detectar contenido adulto.")
    @app_commands.checks.has_permissions(administrator=True)
    async def mod_action(self, interaction: discord.Interaction, action: Literal["notify", "timeout"]):
        await interaction.response.defer(ephemeral=True)
        await self.bot.admin_repo.update_moderation_config(
            server_id=interaction.guild_id,
            action=action,
        )
        await interaction.followup.send(
            f"{DaletAtoms.GLYPH_CHECK} Acción por defecto para NSFW cambiada a: **{_ACTION_LABELS[action]}**.",
            ephemeral=True,
        )

    @mod_group.command(name="timeout", description="Cambia la duración del timeout/aislamiento en minutos.")
    @app_commands.describe(minutes="Minutos de duración del timeout (1 a 10080).")
    @app_commands.checks.has_permissions(administrator=True)
    async def mod_timeout(self, interaction: discord.Interaction, minutes: int):
        await interaction.response.defer(ephemeral=True)
        minutes = max(1, min(minutes, 10080))
        await self.bot.admin_repo.update_moderation_config(
            server_id=interaction.guild_id,
            timeout_minutes=minutes,
        )
        await interaction.followup.send(
            f"{DaletAtoms.GLYPH_CHECK} Duración de timeout actualizada a: **{minutes} minutos**.", ephemeral=True
        )

    @mod_group.command(name="toggle", description="Activa o desactiva módulos de moderación individualmente.")
    @app_commands.describe(
        module="Módulo a alternar: flood (anti-spam), links (sitios adultos), scams (phishing/nitro).",
        enabled="Opcional: forzar True para activar o False para desactivar.",
    )
    @app_commands.checks.has_permissions(administrator=True)
    async def mod_toggle(
        self,
        interaction: discord.Interaction,
        module: Literal["flood", "links", "scams"],
        enabled: bool | None = None,
    ):
        await interaction.response.defer(ephemeral=True)
        cfg = await self.bot.admin_repo.get_moderation_config(interaction.guild_id)
        if not cfg:
            cfg = {
                "anti_flood": True,
                "filter_links": True,
                "filter_scams": True,
            }

        mod_map = {
            "flood": ("anti_flood", "Anti-Flood / Spam"),
            "links": ("filter_links", "Filtro de Enlaces Adultos"),
            "scams": ("filter_scams", "Anti-Phishing & Scams"),
        }
        col_name, display_name = mod_map[module]
        new_val = (not cfg.get(col_name, True)) if enabled is None else enabled

        await self.bot.admin_repo.update_moderation_config(server_id=interaction.guild_id, **{col_name: new_val})

        state_str = f"{DaletAtoms.GLYPH_CHECK} **Activado**" if new_val else f"{DaletAtoms.GLYPH_CROSS} **Desactivado**"
        embed = discord.Embed(
            title=f"{DaletAtoms.GLYPH_POINTER} Módulo {display_name}",
            description=f"El módulo {display_name} ahora está {state_str}.",
            color=DaletAtoms.COLOR_SUCCESS if new_val else DaletAtoms.COLOR_WARNING,
        )
        DaletMolecules.add_standard_footer(embed, context_text="Admin │ /mod status para ver todos los módulos")
        await interaction.followup.send(embed=embed, ephemeral=True)

    @mod_group.command(name="ignore", description="Gestiona canales y módulos específicos exentos de moderación.")
    @app_commands.describe(
        action="add (excluir módulo o canal), remove (re-incluir / vigilar), list (ver exenciones)",
        channel="Canal o hilo a ignorar o re-incluir (opcional si es list, default: canal actual)",
        module="Módulo a eximir: all (todo el canal), flood (anti-spam), links (adultos), scams (phishing)",
    )
    @app_commands.checks.has_permissions(administrator=True)
    async def mod_ignore(
        self,
        interaction: discord.Interaction,
        action: Literal["add", "remove", "list"],
        channel: discord.abc.GuildChannel | discord.Thread | None = None,
        module: Literal["all", "flood", "links", "scams"] = "all",
    ):
        await interaction.response.defer(ephemeral=True)
        server_id = interaction.guild_id

        if action == "list":
            cfg = await self.bot.admin_repo.get_moderation_config(server_id)
            ignored_map = cfg.get("ignored_channels_map", {}) if cfg else {}
            if not ignored_map:
                return await interaction.followup.send(
                    f"{DaletAtoms.GLYPH_SUB} No hay canales exentos de moderación.", ephemeral=True
                )

            lines = []
            for cid, mods in ignored_map.items():
                ch = interaction.guild.get_channel(cid) or interaction.guild.get_thread(cid)
                ch_str = ch.mention if ch else f"`#{cid}`"
                badges = ", ".join(_EXEMPT_MODULE_NAMES.get(m, m) for m in sorted(mods) if m in _EXEMPT_MODULE_NAMES)
                lines.append(f"{DaletAtoms.GLYPH_SUB} {ch_str}: {badges}")

            embed = discord.Embed(
                title=f"{DaletAtoms.EMOJI_DALET} Canales y Módulos Exentos de Moderación",
                description="Los siguientes canales tienen reglas exentas configuradas:\n\n" + "\n".join(lines),
                color=DaletAtoms.COLOR_INFO,
            )
            DaletMolecules.add_standard_footer(embed, context_text="Admin │ Usa /mod ignore add o remove")
            return await interaction.followup.send(embed=embed, ephemeral=True)

        target_ch = channel or interaction.channel
        if not hasattr(target_ch, "id"):
            return await interaction.followup.send(
                f"{DaletAtoms.GLYPH_CROSS} Debes especificar un canal o hilo válido.", ephemeral=True
            )

        if action == "add":
            updated_map = await self.bot.admin_repo.add_ignored_channel_module(server_id, target_ch.id, module)
            current_mods = updated_map.get(target_ch.id, {module})
            mod_badges = ", ".join(
                _EXEMPT_MODULE_NAMES.get(m, m) for m in sorted(current_mods) if m in _EXEMPT_MODULE_NAMES
            )
            module_desc = _EXEMPT_MODULE_NAMES.get(module, module)
            embed = discord.Embed(
                title=f"{DaletAtoms.GLYPH_CHECK} Exención Añadida en Canal",
                description=(
                    f"Se ha añadido la exención de **{module_desc}** en {target_ch.mention}.\n\n"
                    f"**Exenciones activas en este canal:** {mod_badges}\n"
                    f"*(Dalet no aplicará esas reglas en {target_ch.mention})*"
                ),
                color=DaletAtoms.COLOR_SUCCESS,
            )
            DaletMolecules.add_standard_footer(embed, context_text="Admin │ Usa /mod ignore list para ver todas")
            return await interaction.followup.send(embed=embed, ephemeral=True)

        elif action == "remove":
            updated_map = await self.bot.admin_repo.remove_ignored_channel_module(server_id, target_ch.id, module)
            remaining_mods = updated_map.get(target_ch.id, set())
            module_desc = _EXEMPT_MODULE_NAMES.get(module, module)

            if remaining_mods:
                rem_badges = ", ".join(
                    _EXEMPT_MODULE_NAMES.get(m, m) for m in sorted(remaining_mods) if m in _EXEMPT_MODULE_NAMES
                )
                desc = (
                    f"Se ha removido la exención de **{module_desc}** en {target_ch.mention}.\n\n"
                    f"**Exenciones restantes en este canal:** {rem_badges}"
                )
            else:
                desc = (
                    f"El canal {target_ch.mention} ya no tiene exenciones.\n"
                    f"Dalet volverá a vigilar y moderar todas las funciones en este canal con normalidad."
                )

            embed = discord.Embed(
                title=f"{DaletAtoms.GLYPH_CHECK} Exención Removida de Canal",
                description=desc,
                color=DaletAtoms.COLOR_SUCCESS,
            )
            DaletMolecules.add_standard_footer(embed, context_text="Admin │ Usa /mod status para ver la config")
            return await interaction.followup.send(embed=embed, ephemeral=True)

    @mod_group.command(name="off", description="Desactiva la auto-moderación en este servidor.")
    @app_commands.checks.has_permissions(administrator=True)
    async def mod_off(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        config = await self.bot.admin_repo.get_moderation_config(interaction.guild_id)
        if not config:
            return await interaction.followup.send("La moderación no estaba configurada.", ephemeral=True)

        await self.bot.admin_repo.update_moderation_config(
            server_id=interaction.guild_id,
            enabled=False,
        )
        await interaction.followup.send(
            f"{DaletAtoms.GLYPH_CHECK} Moderación desactivada. Usa `/mod setup` para reactivarla.", ephemeral=True
        )

    @mod_group.command(name="status", description="Muestra la configuración granular y módulos activos.")
    @app_commands.checks.has_permissions(manage_messages=True)
    async def mod_status(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        config = await self.bot.admin_repo.get_moderation_config(interaction.guild_id)

        embed = discord.Embed(
            title=f"{DaletAtoms.EMOJI_DALET} Estado de la Auto-Moderación", color=DaletAtoms.COLOR_INFO
        )

        if not config or not config["enabled"]:
            embed.description = "La auto-moderación está **desactivada** en este servidor.\nUsa `/mod setup` para activarla con un clic."
            return await interaction.followup.send(embed=embed, ephemeral=True)

        log_ch = interaction.guild.get_channel(config.get("log_channel_id") or 0)
        embed.add_field(name="Estado General", value=f"{DaletAtoms.GLYPH_CHECK} Activa", inline=True)
        embed.add_field(
            name="Canal de Alertas", value=log_ch.mention if log_ch else f"{DaletAtoms.GLYPH_UP} Sin canal", inline=True
        )
        shown_action = "timeout" if config["action"] == "ban" else config["action"]
        embed.add_field(name="Acción Adulto (NSFW)", value=_ACTION_LABELS.get(shown_action, shown_action), inline=True)
        embed.add_field(name="Duración Timeout", value=f"{config['timeout_minutes']} min", inline=True)

        # Canales exentos
        ignored_map = config.get("ignored_channels_map", {})
        if ignored_map:
            lines = []
            for cid, mods in ignored_map.items():
                ch = interaction.guild.get_channel(cid)
                ch_str = ch.mention if ch else f"`#{cid}`"
                badges = ", ".join(_EXEMPT_MODULE_NAMES.get(m, m) for m in sorted(mods) if m in _EXEMPT_MODULE_NAMES)
                lines.append(f"{DaletAtoms.GLYPH_SUB} {ch_str} ({badges})")
            exempt_str = "\n".join(lines)
        else:
            exempt_str = "Ninguno (todos vigilados)"
        embed.add_field(name=f"{DaletAtoms.GLYPH_POINTER} Canales Exentos", value=exempt_str, inline=False)

        # Módulos granulares
        modules_lines = [
            f"{DaletAtoms.GLYPH_CHECK if config.get('anti_flood', True) else DaletAtoms.GLYPH_CROSS} **Anti-Flood / Ráfagas:** {'Activo' if config.get('anti_flood', True) else 'Desactivado'}",
            f"{DaletAtoms.GLYPH_CHECK if config.get('filter_links', True) else DaletAtoms.GLYPH_CROSS} **Filtro Enlaces Adultos:** {'Activo' if config.get('filter_links', True) else 'Desactivado'}",
            f"{DaletAtoms.GLYPH_CHECK if config.get('filter_scams', True) else DaletAtoms.GLYPH_CROSS} **Anti-Phishing & Scams:** {'Activo' if config.get('filter_scams', True) else 'Desactivado'}",
            f"{DaletAtoms.GLYPH_CHECK} **Protección Ilegal (CSAM):** Siempre Activa",
        ]
        embed.add_field(
            name=f"{DaletAtoms.GLYPH_POINTER} Módulos Granulares", value="\n".join(modules_lines), inline=False
        )

        recent = await self.bot.admin_repo.get_recent_mod_actions(interaction.guild_id, limit=5)
        if recent:
            lines = [
                f"`{r['UserName']}` — {r['Severity']} — {r['ActionTaken']} ({r['OccurredAt'][:16]})" for r in recent
            ]
            embed.add_field(name=f"{DaletAtoms.GLYPH_POINTER} Últimas acciones", value="\n".join(lines), inline=False)

        DaletMolecules.add_standard_footer(embed, context_text="Admin │ Usa /mod toggle o /mod ignore")
        await interaction.followup.send(embed=embed, ephemeral=True)

    @mod_setup.error
    @mod_channel.error
    @mod_action.error
    @mod_timeout.error
    @mod_toggle.error
    @mod_ignore.error
    @mod_off.error
    @mod_status.error
    async def mod_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        if isinstance(error, app_commands.MissingPermissions):
            await interaction.response.send_message(
                f"{DaletAtoms.GLYPH_CROSS} Necesitas permisos de administrador.", ephemeral=True
            )
        else:
            logger.error(f"Error en comando /mod: {error}")
            if not interaction.response.is_done():
                await interaction.response.send_message(
                    f"{DaletAtoms.GLYPH_CROSS} Error inesperado al procesar el comando.", ephemeral=True
                )


async def setup(bot: commands.Bot):
    await bot.add_cog(ModerationCog(bot))
