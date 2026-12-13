"""
Handler de Eventos Globales de Discord.
Maneja: on_ready, on_command_error, on_guild_join.
"""
import logging
import discord
from discord import app_commands
from discord.ext import commands, tasks

from ui.atoms import DaletAtoms
from ui.molecules import DaletMolecules
from handlers.dalet_helpcommands_handlers import build_help_pages, HelpPaginator

logger = logging.getLogger("dalet.handlers.events")


class EventsHandler(commands.Cog):
    """Agrupa los listeners de eventos globales del bot."""

    def __init__(self, bot):
        self.bot = bot
        self._presence_index = 0
        self._synced = False
        self._activities = [
            discord.Activity(type=discord.ActivityType.playing, name="osu! • /skills │ /help"),
            discord.Activity(type=discord.ActivityType.watching, name="replays • /recent"),
            discord.Activity(type=discord.ActivityType.listening, name="circle clicks • /op"),
            discord.Activity(type=discord.ActivityType.competing, name="top ranks • /top"),
            discord.Activity(type=discord.ActivityType.playing, name="osu! • /compare │ /feedback"),
        ]
        self.rotate_presence.start()
        # Spec-018: manejador global de errores para slash commands
        self._old_tree_on_error = bot.tree.on_error
        bot.tree.on_error = self.on_app_command_error
        self._health_reported = False

    def cog_unload(self):
        self.rotate_presence.cancel()
        self.bot.tree.on_error = self._old_tree_on_error

    @tasks.loop(minutes=4)
    async def rotate_presence(self):
        """Ciclo rotativo de actividades en tiempo real para el perfil de Discord."""
        if not self.bot.is_ready():
            # Spec-018: no llamar wait_until_ready antes del login (lanzaba RuntimeError y mataba el loop)
            return
        custom = getattr(self.bot, "custom_status", None)
        if custom:
            try:
                await self.bot.change_presence(activity=discord.Game(name=custom))
            except Exception as e:
                logger.debug(f"Error setting custom status: {e}")
            return

        activity = self._activities[self._presence_index % len(self._activities)]
        self._presence_index += 1
        try:
            await self.bot.change_presence(activity=activity)
        except Exception as e:
            logger.debug(f"Error rotating presence: {e}")

    @rotate_presence.error
    async def _rotate_presence_error(self, error):
        logger.error(f"Fallo en la tarea rotate_presence: {error}", exc_info=error)
        if not self.rotate_presence.is_running():
            self.rotate_presence.restart()

    # -------------------------------------------------------------------------
    # Spec-018: errores de slash commands
    # -------------------------------------------------------------------------

    async def on_app_command_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        from ui.locales import t
        lang = "en"
        try:
            lang = await self.bot.admin_repo.resolve_language(interaction.user.id, interaction.guild_id, default="en")
        except Exception:
            pass

        if isinstance(error, app_commands.MissingPermissions):
            msg = t("errors.no_permission", lang)
        elif isinstance(error, app_commands.CommandOnCooldown):
            msg = t("osu.cooldown", lang, seconds=max(1, int(error.retry_after + 0.99)))
        elif isinstance(error, app_commands.CheckFailure):
            # Cooldowns propios (Spec-016) ya respondieron al usuario
            return
        else:
            original = getattr(error, "original", error)
            if isinstance(original, discord.HTTPException) and original.status == 429:
                logger.warning(f"Rate limit 429 en slash '{getattr(interaction.command, 'name', '?')}'.")
                return
            logger.error(
                f"Error en slash command '/{getattr(interaction.command, 'qualified_name', '?')}' "
                f"(guild={interaction.guild_id}, user={interaction.user.id}): {original}",
                exc_info=original,
            )
            msg = t("errors.generic", lang)

        try:
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)
        except Exception:
            pass

    # -------------------------------------------------------------------------
    # on_ready
    # -------------------------------------------------------------------------

    @commands.Cog.listener()
    async def on_ready(self):
        """Se ejecuta cuando el bot está listo y conectado."""
        if not self._synced:
            try:
                import config
                dev_guild_id = config.get_dev_guild_id() if config.IS_DEV else None
                if dev_guild_id:
                    # Spec-015: en dev, registrar comandos solo en el servidor de pruebas (instantáneo)
                    guild = discord.Object(id=dev_guild_id)
                    self.bot.tree.copy_global_to(guild=guild)
                    synced = await self.bot.tree.sync(guild=guild)
                else:
                    synced = await self.bot.tree.sync()
                self._synced = True
                logger.info(f"Slash commands sincronizados ({len(synced)} comandos registrados).")
            except Exception as e:
                logger.error(f"Error sincronizando slash commands en on_ready: {e}")

            try:
                from ui.atoms import DaletAtoms
                app_emojis = await self.bot.fetch_application_emojis()
                loaded_cnt = DaletAtoms.load_application_emojis(app_emojis)
                logger.info(f"Application Emojis cargados en RAM: {loaded_cnt}")
            except Exception as e:
                logger.warning(f"No se pudieron cargar Application Emojis: {e}")

        logger.info(f"Bot conectado como {self.bot.user} (ID: {self.bot.user.id})")

        # Spec-018: resumen de salud al arrancar (una vez por proceso)
        if not self._health_reported:
            self._health_reported = True
            try:
                from services.alerts import notify
                notify("Dalet conectada", self._health_summary(), color=0x57F287)
            except Exception as e:
                logger.debug(f"No se pudo enviar resumen de salud: {e}")

    def _health_summary(self) -> str:
        from database.turso_client import TursoClient
        lines = [f"Servidores: **{len(self.bot.guilds)}**"]
        nlp = getattr(self.bot, "nlp_service", None)
        if nlp is not None:
            checks = {
                "DeepSeek": getattr(nlp, "_is_deepseek_healthy", lambda: False),
                "Gemini": getattr(nlp, "_is_gemini_healthy", lambda: False),
                "Groq": getattr(nlp, "_is_groq_healthy", lambda: False),
                "OpenRouter": getattr(nlp, "_is_openrouter_healthy", lambda: False),
            }
            parts = []
            for name, fn in checks.items():
                try:
                    ok = fn()
                except Exception:
                    ok = False
                parts.append(f"{'✓' if ok else '✕'} {name}")
            lines.append("IA: " + " │ ".join(parts))
        import config
        if not config.turso_enabled():
            lines.append(f"BD: ✓ SQLite dev local ({config.sqlite_filename()}) · Turso de producción sin tocar")
        else:
            lines.append(f"BD: {'✓ Turso' if TursoClient.is_available() else '▫ SQLite local (Turso no disponible)'}")
        osu = getattr(self.bot, "osu_service", None)
        lines.append(f"osu!: {'✓ credenciales' if osu and osu.client_id else '✕ sin OSU_CLIENT_ID'}")
        return "\n".join(lines)

    # -------------------------------------------------------------------------
    # on_command_error
    # -------------------------------------------------------------------------

    @commands.Cog.listener()
    async def on_command_error(self, ctx, error):
        """Manejo global de errores de comandos."""
        if isinstance(error, commands.CommandNotFound):
            # Spec-023: los comandos secretos (d.ol, ...) los responde el cog de easter eggs
            try:
                from handlers.dalet_eastereggs import match_prefixed
                if match_prefixed(ctx.message.content):
                    return
            except Exception:
                pass
            # No responder a prefijos de otros bots
            if ctx.message.content.startswith(("!", "/", ".")):
                return
            await ctx.send("ese comando no lo tengo")

        elif isinstance(error, commands.MissingRequiredArgument):
            await ctx.send(
                f"te faltan argumentos. revisa con `d.help {ctx.command.name}`"
            )

        elif isinstance(error, (commands.NotOwner, commands.MissingPermissions)):
            await ctx.send("no tienes permisos para hacer eso")

        elif isinstance(error, commands.CheckFailure):
            # Cooldowns (Spec-016) y canales bloqueados: el check ya avisó al usuario o es silencioso a propósito
            return

        elif isinstance(error, commands.CommandInvokeError):
            original = getattr(error, "original", error)
            if isinstance(original, discord.HTTPException) and original.status == 429:
                logger.warning(
                    f"Rate limit 429 en comando '{ctx.command}'. Throttle activo."
                )
                return
            logger.error(f"Error en comando '{ctx.command}': {error}", exc_info=True)

        else:
            logger.error(f"Error inesperado en comando: {error}", exc_info=True)

    # -------------------------------------------------------------------------
    # on_guild_join
    # -------------------------------------------------------------------------

    @commands.Cog.listener()
    async def on_guild_join(self, guild: discord.Guild):
        """Envía una presentación y guía interactiva cuando el bot entra a un servidor nuevo."""
        # Asegurar registro del servidor en la BD con reactividad activa por defecto
        try:
            await self.bot.user_repo.set_server_reactive(guild.id, guild.name, True)
        except Exception as e:
            logger.debug(f"Error registrando servidor en on_guild_join: {e}")

        # Búsqueda inteligente del canal más adecuado
        target_channel = guild.system_channel
        if not target_channel or not target_channel.permissions_for(guild.me).send_messages:
            priority_names = ["general", "chat", "bot", "bots", "comandos", "main"]
            candidates = [c for c in guild.text_channels if c.permissions_for(guild.me).send_messages]
            target_channel = None
            for name in priority_names:
                for c in candidates:
                    if name in c.name.lower():
                        target_channel = c
                        break
                if target_channel:
                    break
            if not target_channel and candidates:
                target_channel = candidates[0]

        if not target_channel:
            return

        embed = discord.Embed(
            title=f"{DaletAtoms.EMOJI_DALET} Thanks for adding Dalet to {guild.name}!",
            description=(
                f'> *"searching who asked"*\n\n'
                f"Hello! I am **Dalet** — your high-precision **osu! analytics companion**, "
                f"cynical conversational AI, and community utility bot.\n\n"
                f"Here is a quick guide to get started in your server:"
            ),
            color=DaletAtoms.COLOR_PRIMARY
        )

        if self.bot.user and self.bot.user.display_avatar:
            embed.set_thumbnail(url=self.bot.user.display_avatar.url)

        embed.add_field(
            name=f"{DaletAtoms.GLYPH_POINTER} osu! Analytics & Skill Radar",
            value=(
                f"{DaletAtoms.GLYPH_SUB} `/link <user>` {DaletAtoms.GLYPH_POINTER} Link your Discord account to your osu! profile\n"
                f"{DaletAtoms.GLYPH_SUB} `/skills [user]` {DaletAtoms.GLYPH_POINTER} 5-dimension radar (Aim, Speed, Acc, Stamina, Reading)\n"
                f"{DaletAtoms.GLYPH_SUB} `/recent` & `/top` {DaletAtoms.GLYPH_POINTER} Detailed score breakdown with PP, UR & star rating\n"
                f"{DaletAtoms.GLYPH_SUB} `/op [user]` {DaletAtoms.GLYPH_POINTER} Full profile overview, global rank, and statistics"
            ),
            inline=False
        )

        embed.add_field(
            name=f"{DaletAtoms.GLYPH_POINTER} Conversational AI & Lore",
            value=(
                f"{DaletAtoms.GLYPH_SUB} `@Dalet <message>` {DaletAtoms.GLYPH_POINTER} Chat directly with Dalet in any channel\n"
                f"{DaletAtoms.GLYPH_SUB} `/resumir` {DaletAtoms.GLYPH_POINTER} Instant smart AI digest of recent channel conversations\n"
                f"{DaletAtoms.GLYPH_SUB} `/lore <topic>` {DaletAtoms.GLYPH_POINTER} Search server chat history archives with cynical AI commentary"
            ),
            inline=False
        )

        embed.add_field(
            name=f"{DaletAtoms.GLYPH_POINTER} Administration & Language",
            value=(
                f"{DaletAtoms.GLYPH_SUB} `/language [en/es]` {DaletAtoms.GLYPH_POINTER} Switch between English (default) and Español\n"
                f"{DaletAtoms.GLYPH_SUB} `/lock` & `/unlock` {DaletAtoms.GLYPH_POINTER} Restrict or allow Dalet interactions in specific channels\n"
                f"{DaletAtoms.GLYPH_SUB} `/proactive` {DaletAtoms.GLYPH_POINTER} Toggle proactive AI conversation in a channel\n"
                f"{DaletAtoms.GLYPH_SUB} `/setwelcome` {DaletAtoms.GLYPH_POINTER} Configure the welcome channel for new members"
            ),
            inline=False
        )

        embed.add_field(
            name=f"{DaletAtoms.GLYPH_POINTER} Feedback & Developer Contact",
            value=(
                f"{DaletAtoms.GLYPH_SUB} `/feedback <message>` {DaletAtoms.GLYPH_POINTER} Send suggestions, bug reports, or ideas directly to the developer\n"
                f"{DaletAtoms.GLYPH_SUB} `/help` or `d.help` {DaletAtoms.GLYPH_POINTER} Open the interactive categorized command guide"
            ),
            inline=False
        )

        DaletMolecules.add_standard_footer(
            embed,
            context_text=f"Dalet {DaletAtoms.VERSION} │ Litxe │ Prefix: d. or /"
        )

        view = GuildJoinView(self.bot)

        try:
            await target_channel.send(embed=embed, view=view)
        except Exception as e:
            logger.error(f"Error enviando bienvenida en {guild.name}: {e}")


# ─── Vista interactiva para nuevos servidores ────────────────────────────────

class GuildJoinView(discord.ui.View):
    """Botones interactivos adjuntos al mensaje de presentación de bienvenida."""

    def __init__(self, bot):
        super().__init__(timeout=86400)  # 24 horas
        self.bot = bot

    @discord.ui.button(label="✦ Cambiar a Español", style=discord.ButtonStyle.secondary, custom_id="guild_join_lang_es")
    async def switch_lang_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.user.guild_permissions.administrator:
            return await interaction.response.send_message(
                f"{DaletAtoms.GLYPH_CROSS} Solo administradores del servidor pueden cambiar la configuración de idioma.",
                ephemeral=True
            )
        try:
            await self.bot.admin_repo.set_server_language(interaction.guild_id, "es")
            button.disabled = True
            button.label = f"{DaletAtoms.GLYPH_CHECK} Idioma: Español"
            await interaction.response.edit_message(view=self)
            await interaction.followup.send(
                "¡Listo! El idioma de Dalet en este servidor ha sido configurado en **Español**.\n"
                "Usa `/help` o `d.help` para explorar los comandos en español.",
                ephemeral=True
            )
        except Exception as e:
            logger.error(f"Error cambiando idioma desde botón de bienvenida: {e}")
            await interaction.response.send_message(f"{DaletAtoms.GLYPH_CROSS} Error configurando el idioma.", ephemeral=True)

    @discord.ui.button(label="▸ Command Guide / Guía", style=discord.ButtonStyle.primary, custom_id="guild_join_help")
    async def help_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        server_lang = "en"
        if interaction.guild_id and hasattr(self.bot, "admin_repo"):
            server_lang = await self.bot.admin_repo.get_server_language(interaction.guild_id)
        pages, cat_names = build_help_pages(self.bot, interaction.user, server_lang=server_lang)
        view = HelpPaginator(pages, cat_names, lang=server_lang)
        await interaction.response.send_message(embed=pages[0], view=view, ephemeral=True)


async def setup(bot):
    await bot.add_cog(EventsHandler(bot))