import time

import discord
from discord.ext import commands

import config
from handlers.chat.common import (  # noqa: F401  (re-export: imports existentes siguen funcionando)
    BASE_RESPONSE_RATE,
    COOLDOWN_TIME,
    MAX_MESSAGES_WINDOW,
    MIN_MESSAGES_BETWEEN_REPLIES,
    NOTICE_KEYS,
    REACTIVE_SESSION_COOLDOWN,
    REACTIVE_SESSION_MAX,
    REPEAT_NOTICE_KEYS,
    TTLCache,
    logger,
)
from handlers.chat.gating import ChatGatingMixin
from handlers.chat.reply import ChatReplyMixin
from services.discord_guard import (
    can_react,
    can_send,
    handle_send_forbidden,
)
from services.notice_throttle import NoticeThrottle
from services.persona import addressing
from services.persona.tone import RecentReplies


class DaletNLPChat(ChatGatingMixin, ChatReplyMixin, commands.Cog):
    """Maneja el procesamiento de lenguaje natural y respuestas conversacionales en Discord."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.last_reply_time = 0.0
        self.message_counter = 0
        self.active_user_responses: set[int] = set()
        self.error_cooldown = 0.0
        self.consecutive_429s = 0

        # Rate Limiting & Sesiones gestionadas con TTLCache (O(1), thread-safe, auto-expiración)
        self.guild_ratelimits: TTLCache = TTLCache(maxsize=1000, ttl=7200)
        self.channel_ratelimits: TTLCache = TTLCache(maxsize=2000, ttl=7200)
        self.user_ratelimits: TTLCache = TTLCache(maxsize=5000, ttl=7200)
        self.reactive_sessions: TTLCache = TTLCache(maxsize=2000, ttl=7200)
        self.recent_user_messages: TTLCache = TTLCache(maxsize=5000, ttl=300)
        self.proactive_channels: TTLCache = TTLCache(maxsize=2000, ttl=7200)
        self.reaction_cooldowns: TTLCache = TTLCache(maxsize=2000, ttl=3600)
        # Avisos fijos (cooldown, presupuesto, "no me repitas"): uno por ventana, luego como mucho una reacción
        self.notice_throttle = NoticeThrottle()
        # Spec-024: últimas respuestas de Dalet por canal (anti-repetición) y último aviso de "no me repitas"
        self.recent_replies = RecentReplies(per_channel=8)
        self._last_repeat_notice: TTLCache = TTLCache(maxsize=2000, ttl=3600)
        # Spec-026: última respuesta de Dalet a (canal, usuario) y veredictos del juez por mensaje
        self._last_reply_to: TTLCache = TTLCache(maxsize=5000, ttl=addressing.CONTEXT_WINDOW_S)
        self._addressing_cache: TTLCache = TTLCache(maxsize=2000, ttl=600)
        # Idioma preferido por usuario en DM (se fija con /dm según locale; por defecto 'es')
        self.dm_languages: TTLCache = TTLCache(maxsize=5000, ttl=86400 * 30)

    async def cog_load(self):
        try:
            if hasattr(self.bot, "user_repo") and self.bot.user_repo:
                await self.bot.user_repo.ensure_memories_schema()
        except Exception as e:
            logger.debug(f"Error asegurando esquema de memorias: {e}")

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot:
            return

        is_dm = message.guild is None and isinstance(message.channel, discord.DMChannel)
        if not message.guild and not is_dm:
            return

        # Spec-017/019: fijar el contexto (servidor/usuario/canal) para presupuesto de IA y privacidad
        from services.ai_budget import set_ai_scope

        set_ai_scope(message.guild.id if message.guild else None, message.author.id, message.channel.id)

        content_lower = message.content.lower().strip()

        # Spec-023: las frases secretas las responde el cog de easter eggs; no contestar dos veces
        try:
            from handlers.dalet_eastereggs import match_keyword

            if match_keyword(message.content):
                return
        except Exception:
            pass

        # Throttling por bloqueo de IP / rate limit previo: no enviar nada, ni siquiera "estoy on"
        if self._paused():
            return

        # Respuesta prioritaria de estado de conexión
        if content_lower in ("dalet on", "dalet, on", "dale on"):
            logger.info(f"Trigger 'dalet on' en #{message.channel.name}")
            if not can_send(message):
                return
            try:
                await message.channel.send("estoy on")
            except discord.HTTPException as e:
                if e.status == 429:
                    await self._handle_429(e, "dalet_on")
                elif not handle_send_forbidden(e, message.channel, "dalet_on"):
                    logger.error(f"Error respondiendo 'dalet on': {e}")
            return

        # Ignorar comandos del bot y prefijos comunes de otros bots
        if message.content.startswith((*config.ALL_BOT_PREFIXES, "!", "/", ".", "?", "$", ">", "-", "+")):
            return

        # Guardado de memoria explícita (soporte multilenguaje ES y EN)
        memory_triggers = ("recuerda que", "remember that", "mi nombre es", "my name is")
        if any(trig in content_lower for trig in memory_triggers):
            try:
                saved = await self.bot.memory_service.add_memory(
                    message.author.id, str(message.author.display_name), message.content
                )
                try:
                    # Solo confirmar si de verdad se guardó (BD disponible y sin opt-out)
                    if saved is not None and can_react(message) and not self._paused():
                        await message.add_reaction("✅")
                except discord.HTTPException as e:
                    if e.status == 429:
                        await self._handle_429(e, "reaction")
            except Exception as e:
                logger.error(f"Error guardando memoria: {e}")

        # --- Lógica de Decisión de Respuesta ---
        try:
            # En mensajes privados (DM): siempre respuesta directa, aislada de servidores/terceros
            if is_dm:
                if self._check_reactive_session(0, message.author.id) == "blocked":
                    session = self.reactive_sessions.get((0, message.author.id)) or {}
                    await self._notify_cooldown(message, "session", session.get("cooldown_until", 0) - time.time())
                    return

                if not self._check_rate_limit(0, message.channel.id, message.author.id, priority="mention"):
                    kind, wait = getattr(self, "_last_wait", ("user", 5.0))
                    await self._notify_cooldown(message, kind, wait)
                    return

                now = time.time()
                last_msg, last_time = self.recent_user_messages.get(message.author.id, ("", 0.0))
                clean_probe = content_lower.strip()
                if last_msg and clean_probe == last_msg and (now - last_time) < 10.0:
                    await self._send_repeat_notice(message)
                    return

                self.recent_user_messages[message.author.id] = (clean_probe, now)
                return await self.generate_response(
                    message,
                    is_direct_mention=True,
                    trigger_type="dm",
                    bot_name="Dalet",
                    is_reactive=True,
                )

            # Nombre personalizado del servidor (con fallback seguro)
            custom_name = "Dalet"
            try:
                custom_name = await self.bot.admin_repo.get_server_custom_name(message.guild.id)
            except Exception:
                pass

            if custom_name == "Dalet" and message.guild and message.guild.me and message.guild.me.nick:
                custom_name = message.guild.me.nick

            # Spec-026: ¿le están hablando A Dalet? (cascada de reglas + juez barato solo si hay duda)
            reply_mode = addressing.MODE_ALL
            try:
                reply_mode = await self.bot.user_repo.get_server_reply_mode(message.guild.id)
            except Exception:
                pass  # DB no disponible: modo por defecto

            bot_mentioned = self._is_bot_mentioned(message)
            name_mentioned = await self._is_addressed(message, custom_name, reply_mode, bot_mentioned)

            if reply_mode == addressing.MODE_OFF and (
                bot_mentioned
                or self._is_reply_to_bot(message)
                or addressing.find_name(addressing.tokenize(message.content), addressing.name_variants(custom_name))
            ):
                # El servidor tiene la reactividad apagada: no responder ni pasar a proactivo
                return

            if name_mentioned:
                # Verificar sesión reactive (anti-spam básico)
                if self._check_reactive_session(message.guild.id, message.author.id) == "blocked":
                    session = self.reactive_sessions.get((message.guild.id, message.author.id)) or {}
                    await self._notify_cooldown(message, "session", session.get("cooldown_until", 0) - time.time())
                    return

                # Aplicar Rate Limit a menciones
                if not self._check_rate_limit(
                    message.guild.id, message.channel.id, message.author.id, priority="mention"
                ):
                    kind, wait = getattr(self, "_last_wait", ("user", 5.0))
                    await self._notify_cooldown(message, kind, wait)
                    return

                # Anti-Spam Debounce: Evitar llamadas idénticas consecutivas del mismo usuario en <10s
                now = time.time()
                last_msg, last_time = self.recent_user_messages.get(message.author.id, ("", 0.0))
                clean_probe = content_lower.strip()
                if last_msg and clean_probe == last_msg and (now - last_time) < 10.0:
                    await self._send_repeat_notice(message)
                    return

                self.recent_user_messages[message.author.id] = (clean_probe, now)

                trigger_type = "mention" if bot_mentioned else "name_trigger"
                return await self.generate_response(
                    message,
                    is_direct_mention=True,
                    trigger_type=trigger_type,
                    bot_name=custom_name,
                    is_reactive=True,
                )

            # ¿El canal tiene modo proactivo activo?
            is_proactive = False
            try:
                is_proactive = await self.bot.user_repo.is_channel_proactive(message.channel.id)
            except Exception as e:
                logger.debug(f"Error consultando proactividad (usando False): {e}")

            # Si el mensaje menciona a OTRO bot (ej. Sengo, Mudae), no meterse en modo proactivo
            mentions_other_bot = any(
                getattr(m, "bot", False) and (not self.bot.user or m.id != self.bot.user.id)
                for m in getattr(message, "mentions", [])
            )
            if mentions_other_bot:
                return

            if is_proactive and self._should_respond(message.channel.id, message.content):
                # Aplicar Rate Limit también a proactividad por seguridad
                if not self._check_rate_limit(
                    message.guild.id, message.channel.id, self.bot.user.id, priority="proactive"
                ):
                    return

                await self.generate_response(
                    message,
                    is_direct_mention=False,
                    trigger_type="proactive",
                    bot_name=custom_name,
                )
        except Exception as e:
            logger.error(f"Error procesando on_message en DaletNLPChat: {e}")


async def setup(bot):
    await bot.add_cog(DaletNLPChat(bot))
