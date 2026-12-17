"""
Handler de Eventos Globales de Discord.
Maneja: on_ready, on_command_error, on_guild_join.
"""

import logging

import discord
from discord import app_commands
from discord.ext import commands, tasks

from handlers.dalet_helpcommands_handlers import HelpPaginator, build_help_pages
from services.command_telemetry import prefix_name, slash_name, track_command
from ui.atoms import DaletAtoms
from ui.molecules import DaletMolecules

logger = logging.getLogger("dalet.handlers.events")


class EventsHandler(commands.Cog):
    """Agrupa los listeners de eventos globales del bot."""

    def __init__(self, bot):
        self.bot = bot
        self._presence_index = 0
        self._synced = False
        self._activities = [
            discord.Activity(type=discord.ActivityType.watching, name="the chat, pretending not to read it"),
            discord.Activity(type=discord.ActivityType.watching, name="your replays • /recent"),
            discord.Activity(type=discord.ActivityType.playing, name="osu! • /skills │ /help"),
            discord.Activity(type=discord.ActivityType.listening, name="people who didn't ask me"),
            discord.Activity(type=discord.ActivityType.competing, name="top ranks • /top"),
            discord.Activity(type=discord.ActivityType.playing, name="remembering who said what"),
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

        # Spec-026: registrar el fallo (los checks de cooldown/canal bloqueado no cuentan como fallo)
        if not isinstance(error, app_commands.CheckFailure):
            track_command(
                self.bot,
                slash_name(interaction.command),
                interaction.user,
                interaction.guild_id,
                interaction.channel_id,
                success=False,
            )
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
    # Spec-026: telemetría de comandos completados (fire-and-forget)
    # -------------------------------------------------------------------------

    @commands.Cog.listener()
    async def on_app_command_completion(self, interaction: discord.Interaction, command):
        track_command(
            self.bot,
            slash_name(command),
            interaction.user,
            interaction.guild_id,
            interaction.channel_id,
            success=True,
            card=getattr(interaction, "original_response", None),  # logros "Con Dalet": la línea va aquí
        )

    @commands.Cog.listener()
    async def on_command_completion(self, ctx: commands.Context):
        track_command(
            self.bot,
            prefix_name(ctx.command),
            ctx.author,
            ctx.guild.id if ctx.guild else None,
            ctx.channel.id,
            success=True,
            card=lambda: self._prefix_card(ctx),
        )

    async def _prefix_card(self, ctx: commands.Context):
        """La primera tarjeta (embed) que Dalet mandó después del comando. Solo se busca si hubo un logro."""
        try:
            async for m in ctx.channel.history(limit=8, after=ctx.message):
                if m.author.id == self.bot.user.id and m.embeds:
                    return m
        except Exception:
            return None
        return None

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

    async def _safe_send(self, ctx, text: str):
        """Respuesta de error que respeta la pausa global y no deja escapar un 429."""
        from services.discord_guard import is_paused, pause_for_ip_block

        if is_paused(self.bot):
            return
        try:
            await ctx.send(text)
        except discord.HTTPException as e:
            if e.status == 429:
                await pause_for_ip_block(self.bot, e, "command_error", origin="dalet_events")
            else:
                logger.debug(f"No se pudo responder al error de comando: {e}")

    @commands.Cog.listener()
    async def on_command_error(self, ctx, error):
        """Manejo global de errores de comandos."""
        # Spec-026: registrar el fallo si hubo un comando real (no CommandNotFound ni checks)
        if ctx.command is not None and not isinstance(error, commands.CheckFailure):
            track_command(
                self.bot,
                prefix_name(ctx.command),
                ctx.author,
                ctx.guild.id if ctx.guild else None,
                ctx.channel.id,
                success=False,
            )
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
            await self._safe_send(ctx, "ese comando no lo tengo")

        elif isinstance(error, commands.MissingRequiredArgument):
            await self._safe_send(ctx, f"te faltan argumentos. revisa con `d.help {ctx.command.name}`")

        elif isinstance(error, (commands.NotOwner, commands.MissingPermissions)):
            await self._safe_send(ctx, "no tienes permisos para hacer eso")

        elif isinstance(error, commands.CheckFailure):
            # Cooldowns (Spec-016) y canales bloqueados: el check ya avisó al usuario o es silencioso a propósito
            return

        elif isinstance(error, commands.CommandInvokeError):
            original = getattr(error, "original", error)
            if isinstance(original, discord.HTTPException) and original.status == 429:
                logger.warning(f"Rate limit 429 en comando '{ctx.command}'. Throttle activo.")
                from services.discord_guard import pause_for_ip_block

                await pause_for_ip_block(self.bot, original, f"command:{ctx.command}", origin="dalet_events")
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

        embed = build_join_embed(self.bot, "en")
        view = GuildJoinView(self.bot)

        try:
            await target_channel.send(embed=embed, view=view)
        except Exception as e:
            logger.error(f"Error enviando bienvenida en {guild.name}: {e}")


# ─── Mensaje de presentación al entrar a un servidor (Spec-026) ──────────────

_JOIN_TEXT = {
    "en": {
        "title": "Oh. So this is where I live now.",
        "quote": "searching who asked",
        "intro": (
            "I'm **Dalet**. Not an assistant, not a help desk. I'm the one in the chat with a dry "
            "sense of humor and opinions nobody asked for. I remember the people I talk to, I learn "
            "how each of you is, and I take osu! way too seriously."
        ),
        "fields": [
            (
                "How to talk to me",
                [
                    "Mention me (`@Dalet`) or reply to one of my messages. That's it, no commands needed.",
                    "The more you talk to me, the better I know you. I get less cold with people I know.",
                    "Ask me anything. You'll get an answer. Whether you like it is another matter.",
                ],
            ),
            (
                "The thing I love: osu!",
                [
                    "`/link <user>` so I can follow your plays.",
                    "`/recent`, `/top`, `/skills`: I'll show your numbers. And tell you what I think of them.",
                ],
            ),
            (
                "For admins",
                [
                    "`/proactive`: lets me join conversations in a channel on my own. Off by default. "
                    "I won't spam, promise. Mostly.",
                    "`/language`: English or Spanish. `/lock`: channels where I stay quiet.",
                ],
            ),
            (
                "Your data",
                [
                    "`/privacy me` shows what I remember about you. `/privacy forget` makes me forget it. "
                    "`/privacy optout` and I stop remembering.",
                ],
            ),
        ],
        "outro": "`/help` for everything else. `/feedback` if you want to complain to my creator. `/donate` if you ever feel like supporting me (never required).",
        "footer": "made by Litxe │ prefix d. or /",
    },
    "es": {
        "title": "Ah. Así que ahora vivo aquí.",
        "quote": "buscando quién preguntó",
        "intro": (
            "Soy **Dalet**. No soy una asistente ni un centro de soporte. Soy la del chat con humor "
            "seco y opiniones que nadie pidió. Me acuerdo de la gente con la que hablo, aprendo cómo "
            "es cada uno, y me tomo osu! demasiado en serio."
        ),
        "fields": [
            (
                "Cómo hablarme",
                [
                    "Mencióname (`@Dalet`) o respóndele a un mensaje mío. Ya, sin comandos.",
                    "Mientras más me hables, mejor te conozco. Con la gente que conozco soy menos fría.",
                    "Pregúntame lo que quieras. Te voy a responder. Que te guste es otro tema.",
                ],
            ),
            (
                "Lo que me encanta: osu!",
                [
                    "`/link <usuario>` para seguir tus jugadas.",
                    "`/recent`, `/top`, `/skills`: te muestro tus números. Y te digo lo que pienso de ellos.",
                ],
            ),
            (
                "Para admins",
                [
                    "`/proactive`: me deja meterme sola en las conversaciones de un canal. Apagado por "
                    "defecto. No voy a hacer spam, prometido. Casi.",
                    "`/language`: inglés o español. `/lock`: canales donde me quedo callada.",
                ],
            ),
            (
                "Tus datos",
                [
                    "`/privacy me` muestra lo que recuerdo de ti. `/privacy forget` hace que lo olvide. "
                    "`/privacy optout` y dejo de recordar.",
                ],
            ),
        ],
        "outro": "`/help` para todo lo demás. `/feedback` si quieres quejarte con mi creador. `/donate` si algún día quieres apoyarme (nunca es obligatorio).",
        "footer": "hecha por Litxe │ prefijo d. o /",
    },
}


def build_join_embed(bot, lang: str = "en") -> discord.Embed:
    """Presentación de Dalet con su propia voz al entrar a un servidor (EN por defecto, ES con el botón)."""
    txt = _JOIN_TEXT["es" if lang == "es" else "en"]
    embed = discord.Embed(
        title=f"{DaletAtoms.EMOJI_DALET} {txt['title']}",
        description=f'> *"{txt["quote"]}"*\n\n{txt["intro"]}',
        color=DaletAtoms.COLOR_PRIMARY,
    )
    if bot.user and bot.user.display_avatar:
        embed.set_thumbnail(url=bot.user.display_avatar.url)
    for name, lines in txt["fields"]:
        embed.add_field(
            name=f"{DaletAtoms.GLYPH_POINTER} {name}",
            value="\n".join(f"{DaletAtoms.GLYPH_SUB} {line}" for line in lines),
            inline=False,
        )
    embed.add_field(name="\u200b", value=txt["outro"], inline=False)
    DaletMolecules.add_standard_footer(embed, context_text=f"{DaletAtoms.VERSION} │ {txt['footer']}")
    return embed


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
                ephemeral=True,
            )
        try:
            await self.bot.admin_repo.set_server_language(interaction.guild_id, "es")
            button.disabled = True
            button.label = f"{DaletAtoms.GLYPH_CHECK} Idioma: Español"
            # Spec-026: la presentación se reescribe en español en el mismo mensaje
            await interaction.response.edit_message(embed=build_join_embed(self.bot, "es"), view=self)
            await interaction.followup.send(
                "¡Listo! El idioma de Dalet en este servidor ha sido configurado en **Español**.\n"
                "Usa `/help` o `d.help` para explorar los comandos en español.",
                ephemeral=True,
            )
        except Exception as e:
            logger.error(f"Error cambiando idioma desde botón de bienvenida: {e}")
            await interaction.response.send_message(
                f"{DaletAtoms.GLYPH_CROSS} Error configurando el idioma.", ephemeral=True
            )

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
