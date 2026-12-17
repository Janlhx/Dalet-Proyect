import asyncio
import logging
import random
import re
import time

try:
    from cachetools import TTLCache
except ImportError:

    class TTLCache(dict):  # Fallback ligero para entornos de CI/tests sin cachetools
        def __init__(self, maxsize=1000, ttl=3600, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.maxsize = maxsize
            self.ttl = ttl


import discord
from discord.ext import commands

import config
from services.discord_guard import (
    can_react,
    can_reply_with_reference,
    can_send,
    handle_send_forbidden,
    is_paused,
    pause_for_ip_block,
)
from services.message_split import split_message
from services.nlp.vision import collect_image_urls, max_images_per_message
from services.notice_throttle import NOTICE_REACTION, REACT, SEND, NoticeThrottle
from services.persona import addressing
from services.persona.tone import RecentReplies, is_too_similar, pick_non_repeating

logger = logging.getLogger("dalet.handlers.nlp")

# Configuración de comportamiento proactivo y reactivo
BASE_RESPONSE_RATE = 0.30  # Probabilidad base de intervenir proactivamente al cumplir umbral
COOLDOWN_TIME = 45  # Segundos mínimos entre intervenciones proactivas por canal
MIN_MESSAGES_BETWEEN_REPLIES = 6
MAX_MESSAGES_WINDOW = 20
REACTIVE_SESSION_MAX = 12
REACTIVE_SESSION_COOLDOWN = 2
REPEAT_NOTICE_KEYS = ("chat.repeat_1", "chat.repeat_2", "chat.repeat_3")  # Spec-024: avisos localizados, sin repetir
# Variantes de cada aviso fijo (ui/locales.py). Se elige una al azar sin repetir la última del canal.
NOTICE_KEYS = {
    "cooldown_session": ("chat.cooldown_session", "chat.cooldown_session_2", "chat.cooldown_session_3"),
    "cooldown_user": ("chat.cooldown_user", "chat.cooldown_user_2", "chat.cooldown_user_3"),
    "cooldown_busy": ("chat.cooldown_busy", "chat.cooldown_busy_2", "chat.cooldown_busy_3"),
    "repeat": REPEAT_NOTICE_KEYS,
    "budget_user": ("chat.budget_user_1", "chat.budget_user_2", "chat.budget_user_3", "chat.budget_user_4"),
    "budget_server": ("chat.budget_server_1", "chat.budget_server_2", "chat.budget_server_3"),
}


class DaletNLPChat(commands.Cog):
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

    async def cog_load(self):
        try:
            if hasattr(self.bot, "user_repo") and self.bot.user_repo:
                await self.bot.user_repo.ensure_memories_schema()
        except Exception as e:
            logger.debug(f"Error asegurando esquema de memorias: {e}")

    def _check_rate_limit(self, guild_id: int, channel_id: int, user_id: int, priority: str = "mention") -> bool:
        """
        Aplica un rate limiter usando Token Bucket en 3 niveles (Guild -> Canal -> Usuario).
        Límites calibrados para proteger contra abusos y ráfagas de spam:
        - Level 1 Guild: máx 25 tokens, 1 token / 2.0s (~30 por min).
        - Level 2 Canal: máx 15 tokens, 1 token / 3.0s (~20 por min).
        - Level 3 Usuario: máx 3 tokens de ráfaga, 1 token / 5.0s (~12 por min).
        """
        now = time.time()

        # 1. Límite de Guild (Servidor)
        g_tokens, g_last = self.guild_ratelimits.get(guild_id, (25.0, now))
        g_elapsed = now - g_last
        g_tokens = min(25.0, g_tokens + g_elapsed * (1.0 / 2.0))
        self.guild_ratelimits[guild_id] = (g_tokens, now)

        if priority == "proactive" and g_tokens < 5.0:
            logger.debug(f"Proactividad omitida para proteger cuota de guild {guild_id}")
            return False

        if g_tokens < 1.0:
            self._last_wait = ("busy", (1.0 - g_tokens) * 2.0)
            logger.warning(f"Rate limit de Servidor excedido para {guild_id} (Tokens: {g_tokens:.2f})")
            return False

        # 2. Límite de Canal
        c_tokens, c_last = self.channel_ratelimits.get(channel_id, (15.0, now))
        c_elapsed = now - c_last
        c_tokens = min(15.0, c_tokens + c_elapsed * (1.0 / 3.0))
        self.channel_ratelimits[channel_id] = (c_tokens, now)

        if c_tokens < 1.0:
            self._last_wait = ("busy", (1.0 - c_tokens) * 3.0)
            logger.warning(f"Rate limit excedido para canal {channel_id} (Tokens: {c_tokens:.2f})")
            return False

        # 3. Límite de Usuario (máx 3 tokens de ráfaga, recarga 1 token / 5s)
        u_tokens, u_last = self.user_ratelimits.get(user_id, (3.0, now))
        u_elapsed = now - u_last
        u_tokens = min(3.0, u_tokens + u_elapsed * (1.0 / 5.0))
        self.user_ratelimits[user_id] = (u_tokens, now)

        if u_tokens < 1.0:
            self._last_wait = ("user", (1.0 - u_tokens) * 5.0)
            logger.warning(f"Rate limit excedido para usuario {user_id} (Tokens: {u_tokens:.2f})")
            return False

        # Consumir un token de cada nivel
        self.guild_ratelimits[guild_id] = (g_tokens - 1.0, now)
        self.channel_ratelimits[channel_id] = (c_tokens - 1.0, now)
        self.user_ratelimits[user_id] = (u_tokens - 1.0, now)
        return True

    def _check_reactive_session(self, guild_id: int, user_id: int) -> str:
        """
        Controla las sesiones reactive por usuario/servidor.
        Conversación continua y natural sin interrupciones arbitrarias.
        """
        now = time.time()
        key = (guild_id, user_id)
        session = self.reactive_sessions.get(key)

        if session is not None:
            cooldown_until = session.get("cooldown_until", 0)
            if cooldown_until > now:
                return "blocked"

            if cooldown_until > 0:
                self.reactive_sessions[key] = {"count": 1, "cooldown_until": 0}
                return "ok"

            session["count"] += 1
            if session["count"] >= REACTIVE_SESSION_MAX:
                session["cooldown_until"] = now + REACTIVE_SESSION_COOLDOWN * 60
                return "blocked"
            return "ok"

        self.reactive_sessions[key] = {"count": 1, "cooldown_until": 0}
        return "ok"

    async def _notice_language(self, message: discord.Message) -> str:
        try:
            return await self.bot.admin_repo.resolve_language(
                message.author.id, message.guild.id if message.guild else None, default="en"
            )
        except Exception:
            return "en"

    def _pick_notice(self, kind: str, lang: str, channel_id: int, **kwargs) -> str:
        """Elige una variante del aviso al azar, sin repetir la última que salió en el canal."""
        from ui.locales import t

        options = [t(k, lang, **kwargs) for k in NOTICE_KEYS[kind]]
        last = self._last_repeat_notice.get((channel_id, kind))
        line = pick_non_repeating(options, last)
        self._last_repeat_notice[(channel_id, kind)] = line
        return line

    async def _throttled_notice(
        self,
        message: discord.Message,
        kind: str,
        decision: str,
        delete_after: float | None = None,
        **fmt,
    ) -> None:
        """Ejecuta la decisión del NoticeThrottle: mandar el aviso, reaccionar o nada.

        Nunca muestra "escribiendo..." ni llama al LLM. Si el envío no es posible (sin permiso
        o pausa global) no se intenta otra vez hasta la siguiente ventana.
        """
        if self._paused():
            return
        try:
            if decision == SEND:
                if not can_send(message):
                    return
                lang = await self._notice_language(message)
                text = self._pick_notice(kind, lang, message.channel.id, **fmt)
                none = discord.AllowedMentions.none()
                if can_reply_with_reference(message):
                    await message.reply(text, mention_author=False, delete_after=delete_after, allowed_mentions=none)
                else:
                    await message.channel.send(text, delete_after=delete_after, allowed_mentions=none)
            elif decision == REACT:
                if not can_react(message):
                    return
                await message.add_reaction(NOTICE_REACTION)
        except discord.HTTPException as e:
            if e.status == 429:
                await self._handle_429(e, f"notice_{kind}")
            elif decision == SEND and handle_send_forbidden(e, message.channel, f"notice_{kind}"):
                pass
            else:
                logger.debug(f"No se pudo mandar el aviso '{kind}': {e}")
        except Exception as e:
            logger.debug(f"No se pudo mandar el aviso '{kind}': {e}")

    async def _notify_cooldown(self, message: discord.Message, kind: str, seconds: float):
        """
        Avisa al usuario de que Dalet está en cooldown con él: una vez cada 10 min por
        (canal, usuario, tipo); después solo una reacción cada 5 min y si no, silencio.
        Discord solo permite mensajes efímeros en interacciones (slash), así que en el chat se usa
        una respuesta corta que se borra sola a los 10 segundos.
        """
        if self._paused():
            return
        notice = f"cooldown_{kind}" if f"cooldown_{kind}" in NOTICE_KEYS else "cooldown_user"
        decision = self.notice_throttle.decide_notice(notice, message.channel.id, message.author.id)
        secs = max(1, int(seconds + 0.99))
        wait = f"{secs // 60} min" if secs >= 120 else f"{secs}s"
        await self._throttled_notice(message, notice, decision, delete_after=10, wait=wait)

    async def _send_budget_notice(self, message: discord.Message, reason: str):
        """Presupuesto diario agotado: aviso una vez por día de presupuesto (usuario: por canal y
        usuario; servidor: por canal). Luego una reacción cada 5 min como mucho, si no, silencio."""
        if self._paused():
            return
        from services.ai_budget import ai_budget

        reason = "server" if reason == "server" else "user"
        decision = self.notice_throttle.decide_budget(
            reason,
            ai_budget.day,
            message.guild.id if message.guild else 0,
            message.channel.id,
            message.author.id,
        )
        logger.info(
            f"Presupuesto de IA agotado ({reason}) para usuario {message.author.id} "
            f"en canal {message.channel.id}: {decision}"
        )
        await self._throttled_notice(message, f"budget_{reason}", decision)

    def _paused(self) -> bool:
        """Pausa por bloqueo de IP: la propia del cog o la global del bot (la pueden activar otros cogs)."""
        return time.time() < getattr(self, "error_cooldown", 0.0) or is_paused(self.bot)

    async def _handle_429(self, exception, source="unknown"):
        """Centraliza el manejo de errores 429 de Discord (bloqueo de IP de Cloudflare).

        La lógica vive en services/discord_guard.py para que todos los cogs activen la misma
        pausa global; aquí solo se sincroniza el estado propio del cog.
        """
        wait_secs = await pause_for_ip_block(self.bot, exception, source, origin="dalet_nlpchat")
        self.consecutive_429s = self.bot.global_consecutive_429s
        self.error_cooldown = self.bot.global_error_cooldown
        return wait_secs

    @staticmethod
    def _is_meaningful_proactive_message(content: str) -> bool:
        """
        Verifica si un mensaje tiene suficiente sustancia conversacional para que valga
        la pena evaluarlo en modo proactivo (descarta monosílabos, risas sueltas o links puros).
        """
        if not content:
            return False

        # Limpiar menciones, emojis custom y URLs
        cleaned = re.sub(r"<@!?\d+>|<a?:[a-zA-Z0-9_]+:\d+>|https?://\S+", "", content).strip()
        if len(cleaned) < 12:
            return False

        words = [w for w in cleaned.split() if len(w) > 1]
        if len(words) < 3:
            return False

        # Descartar si es únicamente risa repetida (ej. "jajajaja xd lol")
        filler_pattern = r"^(?:(?:ja)+|(?:je)+|xd+|lol+|lmao+|ok+|si+|sí+|no+|wtf+|\?+|!+|\s+)+$"
        if re.match(filler_pattern, cleaned, flags=re.IGNORECASE):
            return False

        return True

    def _should_respond(self, channel_id: int = 0, content: str = "") -> bool:
        """
        Decide si el bot debe evaluar una intervención proactiva en este canal.
        Mantiene estado aislado por canal (O(1) en TTLCache) y exige que el mensaje
        tenga sustancia conversacional antes de invocar al LLM.
        """
        now = time.time()
        state = self.proactive_channels.get(channel_id)
        if state is None:
            state = {"count": 0, "last_reply_time": self.last_reply_time}

        state["count"] += 1
        self.message_counter = state["count"]
        self.proactive_channels[channel_id] = state

        if now - state["last_reply_time"] < COOLDOWN_TIME:
            return False

        if state["count"] < MIN_MESSAGES_BETWEEN_REPLIES:
            return False

        # Si se pasó el texto del mensaje y es trivial/corto, mantener el contador alto
        # para evaluar el siguiente mensaje con contenido real en el canal.
        if content and not self._is_meaningful_proactive_message(content):
            return False

        # Si ya alcanzamos el tope de la ventana, disparo garantizado sobre este mensaje con sustancia
        if state["count"] >= MAX_MESSAGES_WINDOW:
            return True

        # Probabilidad progresiva: sube desde BASE_RESPONSE_RATE hacia 1.0 a medida que avanza la ventana
        progress = (state["count"] - MIN_MESSAGES_BETWEEN_REPLIES) / max(
            1, MAX_MESSAGES_WINDOW - MIN_MESSAGES_BETWEEN_REPLIES
        )
        dynamic_prob = BASE_RESPONSE_RATE + (1.0 - BASE_RESPONSE_RATE) * (progress * 0.5)
        return random.random() < dynamic_prob

    async def _after_reply_flavor(self, message, sent_msg, reply: str, question: str, is_direct_mention: bool) -> dict:
        """Spec-030: registra su mensaje para detectar risas y cierra chiste/opinión de este turno."""
        flavor = {}
        try:
            from services.persona.moments import get_moment_service
            from services.persona.opinions import get_opinion_service

            moments = get_moment_service()
            if sent_msg is not None and message.guild:
                moments.tracker.register(
                    sent_msg.id,
                    message.guild.id,
                    message.channel.id,
                    reply,
                    message.author.id if is_direct_mention else None,
                    context=question,
                )
            ms = getattr(self.bot, "memory_service", None)
            flavor = ms.take_flavor(message.channel.id, message.author.id) if ms and hasattr(ms, "take_flavor") else {}
            if flavor.get("moment"):
                await moments.note_reply(flavor["moment"], reply)
            opinions = get_opinion_service()
            if flavor.get("opinion"):
                await opinions.note_used(flavor["opinion"])
            elif is_direct_mention and message.guild:
                mentions_member = bool(
                    [u for u in message.mentions if not (self.bot.user and u.id == self.bot.user.id)]
                ) or bool(message.role_mentions)
                await opinions.maybe_form(
                    message.guild.id,
                    message.author.id,
                    question,
                    reply,
                    mentions_member=mentions_member,
                    already_matched=False,
                    server_terms=await opinions.server_terms(message.guild),
                )
        except Exception as e:
            logger.debug(f"[Spec-030] after_reply falló: {e}")
        return flavor or {}

    @staticmethod
    def _pushback_callback(opinion, user_id, server_id):
        if not opinion or opinion.get("kind") != "learned":
            return None

        async def _cb():
            from services.persona.opinions import get_opinion_service

            await get_opinion_service().record_pushback(opinion, user_id, server_id)

        return _cb

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return

        # Spec-017/019: fijar el contexto (servidor/usuario/canal) para presupuesto de IA y privacidad
        from services.ai_budget import set_ai_scope

        set_ai_scope(message.guild.id, message.author.id, message.channel.id)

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

    def _is_bot_mentioned(self, message: discord.Message) -> bool:
        """Spec-026: mención REAL a Dalet. Ignora @everyone/@here y menciones de rol
        (discord.py `mentioned_in()` devuelve True con @everyone)."""
        me = self.bot.user
        if me is None:
            return False
        if any(getattr(m, "id", None) == me.id for m in getattr(message, "mentions", []) or []):
            # Al responder a un mensaje de Dalet con ping, Discord también la añade a mentions:
            # eso cuenta igual (es una respuesta a ella).
            return True
        content = message.content or ""
        return f"<@{me.id}>" in content or f"<@!{me.id}>" in content

    def _is_reply_to_bot(self, message: discord.Message) -> bool:
        """Spec-026: ¿el mensaje responde a uno de Dalet? Usa el mensaje ya resuelto o la caché,
        sin llamadas extra a la API."""
        ref = getattr(message, "reference", None)
        me = self.bot.user
        if ref is None or me is None:
            return False
        resolved = getattr(ref, "resolved", None)
        if resolved is None and getattr(ref, "message_id", None):
            resolved = discord.utils.get(getattr(self.bot, "cached_messages", []) or [], id=ref.message_id)
        author = getattr(resolved, "author", None)
        return bool(author is not None and getattr(author, "id", None) == me.id)

    async def _is_addressed(
        self, message: discord.Message, custom_name: str, reply_mode: str, bot_mentioned: bool
    ) -> bool:
        """Spec-026: aplica la cascada de services/persona/addressing.py y, si queda en duda,
        consulta al juez barato (una vez por mensaje)."""
        recent = (
            time.time() - self._last_reply_to.get((message.channel.id, message.author.id), 0.0)
            < addressing.CONTEXT_WINDOW_S
        )
        verdict = addressing.decide(
            message.content,
            custom_name=custom_name,
            bot_mentioned=bot_mentioned,
            reply_to_bot=self._is_reply_to_bot(message),
            mention_everyone=bool(getattr(message, "mention_everyone", False)),
            mode=reply_mode,
        )
        if verdict != addressing.AMBIGUOUS:
            return verdict == addressing.YES

        cached = self._addressing_cache.get(message.id)
        if cached is not None:
            return cached
        nlp = getattr(self.bot, "nlp_service", None)
        result = await addressing.judge_addressing(
            nlp,
            message.content,
            custom_name or "Dalet",
            recently_talking=recent,
        )
        self._addressing_cache[message.id] = result
        logger.info(
            f"[ADDRESSING] Juez: {'a ella' if result else 'sobre ella'} (msg {message.id}, recently_talking={recent})"
        )
        return result

    async def _send_repeat_notice(self, message: discord.Message):
        """Spec-024: aviso corto cuando alguien manda el mismo mensaje dos veces seguidas.

        Las frases vienen de ui/locales.py en el idioma del usuario y nunca se repite la última
        del canal. Como los demás avisos: uno cada 10 min por (canal, usuario), luego reacción o nada.
        """
        if self._paused():
            return
        decision = self.notice_throttle.decide_notice("repeat", message.channel.id, message.author.id)
        await self._throttled_notice(message, "repeat", decision)

    async def generate_response(
        self,
        message: discord.Message,
        is_direct_mention: bool,
        trigger_type: str = "mention",
        bot_name: str = "Dalet",
        is_reactive: bool = False,
    ):
        user_id = message.author.id
        if user_id in self.active_user_responses:
            return

        if self._paused():
            if is_direct_mention:
                logger.warning("Throttling activo por 429 previos. Ignorando respuesta.")
            return

        # Sin permiso para escribir ni reaccionar no tiene sentido gastar una llamada al LLM
        allowed_send = can_send(message)
        allowed_react = can_react(message)
        if not allowed_send and not allowed_react:
            logger.info(f"Sin permisos para escribir ni reaccionar en el canal {message.channel.id}; se omite.")
            return

        # Presupuesto agotado: se decide aquí, antes de leer memoria, mostrar "escribiendo..." o llamar al LLM
        from services.ai_budget import AiScope, ai_budget

        budget_scope = AiScope(message.guild.id if message.guild else None, user_id, message.channel.id)
        budget_block = ai_budget.check(budget_scope)
        if budget_block == "user":
            # Spec-031: quizá es supporter de Ko-fi y aún no lo sabíamos (máx. 1 verificación cada pocas horas)
            from services.supporters import supporters

            if await supporters.maybe_recheck(self.bot, user_id):
                budget_block = ai_budget.check(budget_scope)
        if budget_block:
            if is_direct_mention:
                await self._send_budget_notice(message, budget_block)
            return

        self.active_user_responses.add(user_id)
        try:
            # Spec-028: solo se recogen imágenes cuando le hablan a ella (nunca en modo proactivo)
            image_urls = collect_image_urls(message) if is_direct_mention else []

            # También revisar imagen y contenido del mensaje al que se responde (reply)
            ref_summary = ""
            if message.reference:
                ref = message.reference.resolved
                if not isinstance(ref, discord.Message) and message.reference.message_id:
                    try:
                        ref = await message.channel.fetch_message(message.reference.message_id)
                    except Exception as e:
                        logger.debug(f"No se pudo resolver mensaje de referencia: {e}")

                if isinstance(ref, discord.Message):
                    # En modo proactivo, si el usuario le está haciendo Reply a OTRO bot (ej. Sengo), no meterse
                    if not is_direct_mention and getattr(ref.author, "bot", False) and ref.author != self.bot.user:
                        return

                    # Solo heredar imágenes del mensaje referenciado cuando el usuario le habla a Dalet directamente
                    if is_direct_mention and not image_urls:
                        image_urls = collect_image_urls(ref, include_embeds=False)

                    # Extraer texto y/o contenido de Embeds del mensaje al que se responde
                    if ref.author == self.bot.user:
                        if ref.embeds:
                            emb = ref.embeds[0]
                            parts = []
                            if emb.title:
                                parts.append(f"Título: {emb.title}")
                            if emb.description:
                                parts.append(f"Descripción: {emb.description}")
                            for f in emb.fields[:5]:
                                parts.append(f"{f.name}: {f.value}")
                            ref_summary = f"[El usuario te está respondiendo directamente a este Embed que enviaste tú ({bot_name}): {' | '.join(parts)}]"
                        elif ref.content:
                            ref_summary = f"[El usuario te está respondiendo directamente a tu mensaje anterior: \"{ref.content}\"]"
                    elif is_direct_mention:
                        if ref.embeds:
                            emb = ref.embeds[0]
                            parts = []
                            if emb.title:
                                parts.append(f"Título: {emb.title}")
                            if emb.description:
                                parts.append(f"Descripción: {emb.description}")
                            for f in emb.fields[:3]:
                                parts.append(f"{f.name}: {f.value}")
                            ref_summary = f"[El usuario te responde en referencia a este Embed de {ref.author.display_name}: {' | '.join(parts)}]"
                        elif ref.content:
                            ref_summary = f"[El usuario está respondiendo al mensaje de {ref.author.display_name}: \"{ref.content}\"]"
                    else:
                        if ref.content:
                            ref_summary = (
                                f"[Contexto del hilo: {message.author.display_name} le está respondiendo al mensaje de "
                                f"{ref.author.display_name} (\"{ref.content}\"), NO a ti]"
                            )

            # Si el usuario mencionó a Dalet sin usar Reply explícito pero pregunta por 'mi top', 'mis skills', etc.,
            # recuperar el Embed más reciente enviado por Dalet en el canal (solo en mención directa)
            if is_direct_mention and not ref_summary:
                trigger_probes = (
                    "opina",
                    "opinas",
                    "qué tal",
                    "que tal",
                    "mi top",
                    "este top",
                    "mi play",
                    "mi jugada",
                    "mis skills",
                    "mi perfil",
                    "eso",
                    "esto",
                    "mira mi",
                    "cómo ves",
                    "como ves",
                    "qué te parece",
                    "que te parece",
                    "cómo juego",
                    "como juego",
                    "mi rendimiento",
                    "califica mi",
                    "critica mi",
                    "qué opinas de mi",
                    "que opinas de mi",
                    "cómo me ves",
                    "como me ves",
                )
                if any(p in message.content.lower() for p in trigger_probes):
                    try:
                        async for prev_msg in message.channel.history(limit=6, before=message):
                            if prev_msg.author == self.bot.user and prev_msg.embeds:
                                emb = prev_msg.embeds[0]
                                parts = []
                                if emb.title:
                                    parts.append(f"Título: {emb.title}")
                                if emb.description:
                                    parts.append(f"Descripción: {emb.description}")
                                for f in emb.fields[:5]:
                                    parts.append(f"{f.name}: {f.value}")
                                ref_summary = f"[Contexto visual reciente en este canal: Hace un momento enviaste tú ({bot_name}) este Embed: {' | '.join(parts)}]"
                                break
                    except Exception as e:
                        logger.debug(f"Error consultando historial reciente de embeds: {e}")

            # Spec-028: sin duplicados y como mucho AI_VISION_MAX_IMAGES por mensaje
            image_urls = list(dict.fromkeys(image_urls))[: max_images_per_message()]

            # Normalizar menciones numéricas de Discord a nombres reales para que la IA entienda a quién se refieren
            clean_content = message.content
            if self.bot.user:
                clean_content = re.sub(rf"<@!?{self.bot.user.id}>", f"@{bot_name}", clean_content)
            for mentioned_user in getattr(message, "mentions", []):
                if self.bot.user and mentioned_user.id == self.bot.user.id:
                    continue
                m_label = (
                    f"@{mentioned_user.display_name} [BOT]"
                    if getattr(mentioned_user, "bot", False)
                    else f"@{mentioned_user.display_name}"
                )
                clean_content = re.sub(rf"<@!?{mentioned_user.id}>", m_label, clean_content)
            # Reemplazar menciones restantes sin resolver por '@usuario'
            clean_content = re.sub(r"<@!?\d+>", "@usuario", clean_content)
            clean_content = clean_content.strip() or message.content
            # Truncado de seguridad para evitar muros de texto abusivos (máx 400 caracteres)
            if len(clean_content) > 400:
                clean_content = clean_content[:400] + "..."

            # Obtener contexto de conversación del canal (solo inyectar memorias personales en mención directa)
            server_id = message.guild.id if message.guild else None
            from services.ai_budget import set_ai_scope

            set_ai_scope(server_id, message.author.id, message.channel.id)  # Spec-017
            context = await self.bot.memory_service.get_relevant_context(
                message.channel.id,
                message.author.id,
                clean_content,
                check_user_memory=is_direct_mention,
                bot_id=self.bot.user.id if self.bot.user else None,
                bot_name=bot_name,
                user_name=message.author.display_name,
                server_id=server_id,
            )

            if ref_summary:
                context = f"{ref_summary}\n\n{context}" if context else ref_summary

            # Inyectar miembros activos solo si es contextualmente relevante
            active_users = ""
            content_lower_probe = clean_content.lower()
            if any(k in content_lower_probe for k in ("quién", "quien", "gente", "todos", "alguien", "sala", "canal")):
                members_list = [m.display_name for m in message.channel.members if not m.bot][:6]
                active_users = ", ".join(members_list)

            # Obtener idioma configurado del servidor (default: 'en')
            server_lang = "en"
            if message.guild:
                try:
                    server_lang = await self.bot.admin_repo.resolve_language(
                        message.author.id, message.guild.id, default="en"
                    )
                except Exception:
                    server_lang = "en"

            is_proactive_turn = trigger_type == "proactive"
            # Cooldown de reacciones con emoji (180s por canal) para no saturar con emojis seguidos
            can_react_now = allowed_react and time.time() >= self.reaction_cooldowns.get(message.channel.id, 0.0)

            # Spec-024: dial de tono. Solo cuando le hablan directamente (en modo proactivo habla al canal, no a alguien).
            familiarity, tone_calibration = None, ""
            if is_direct_mention and hasattr(self.bot, "memory_service") and self.bot.memory_service:
                try:
                    familiarity, tone_calibration = await self.bot.memory_service.get_tone_profile(
                        message.author.id, server_id
                    )
                except Exception as e:
                    logger.debug(f"[TONE] Sin perfil de tono para {message.author.display_name}: {e}")

            async def _ask_llm(avoid_lines=None, timeout=20.0):
                return await asyncio.wait_for(
                    self.bot.nlp_service.generate_reply(
                        clean_content,
                        context,
                        message.author.display_name,
                        bot_name=bot_name,
                        image_urls=image_urls,
                        user_id=message.author.id,
                        channel_id=message.channel.id,
                        active_room_users=active_users,
                        is_reactive=is_reactive,
                        language=server_lang,
                        allow_reactions=can_react_now,
                        is_proactive=is_proactive_turn,
                        familiarity=familiarity,
                        tone_calibration=tone_calibration,
                        avoid_lines=avoid_lines,
                    ),
                    timeout=timeout,
                )

            # Generar respuesta con protección de timeout estricto (máx 25s)
            # En modo proactivo evitamos mostrar "Dalet está escribiendo..." antes de saber
            # si el modelo eligió [PASS] o solo reaccionar con un emoji.
            async with self.bot.discord_semaphore:
                try:
                    if is_direct_mention and allowed_send:
                        async with message.channel.typing():
                            raw_reply = await _ask_llm(timeout=25.0)
                    else:
                        raw_reply = await _ask_llm()
                except asyncio.TimeoutError:
                    logger.warning(f"Timeout generando respuesta para {message.author.display_name}")
                    raw_reply = None
                except discord.HTTPException as e:
                    if e.status == 429:
                        await self._handle_429(e, "typing")
                        return
                    if handle_send_forbidden(e, message.channel, "typing"):
                        allowed_send = False
                    try:
                        raw_reply = await _ask_llm()
                    except Exception as e:
                        logger.error(f"Error llamando nlp_service (sin typing): {e}")
                        raw_reply = None
                except Exception as e:
                    logger.error(f"Error llamando nlp_service: {e}")
                    raw_reply = None

                # El presupuesto se agotó justo mientras se preparaba la respuesta: pasa por el mismo aviso limitado
                from services.ai_budget import over_budget_message

                if raw_reply and raw_reply.strip() in (over_budget_message("es"), over_budget_message("en")):
                    if is_direct_mention:
                        await self._send_budget_notice(message, ai_budget.check(budget_scope) or "user")
                    return

                # Spec-024: anti-repetición. Si la respuesta es casi igual a algo que Dalet dijo hace poco
                # en este canal, en modo proactivo se descarta (mejor callar) y en mención se pide otra UNA vez.
                recent = list(self.recent_replies.get(message.channel.id))
                if raw_reply and recent and is_too_similar(raw_reply, recent):
                    if not is_direct_mention:
                        logger.info("[ANTI-REPEAT] Respuesta proactiva repetida descartada.")
                        raw_reply = None
                    else:
                        logger.info("[ANTI-REPEAT] Respuesta repetida; regenerando una vez.")
                        try:
                            retry = await _ask_llm(avoid_lines=recent, timeout=20.0)
                            if retry:
                                raw_reply = retry
                        except Exception as e:
                            logger.debug(f"[ANTI-REPEAT] Reintento falló, se envía la original: {e}")

            from services.nlp_service import NLPService

            reply, reaction_emoji = NLPService.extract_reaction(raw_reply or "")
            reply = NLPService.resolve_custom_emojis(reply)

            # 1. Aplicar reacción con emoji si Dalet decidió reaccionar al mensaje (respetando cooldown)
            if reaction_emoji and can_react_now and not self._paused():
                try:
                    await message.add_reaction(reaction_emoji)
                    self.reaction_cooldowns[message.channel.id] = time.time() + 180.0
                    self.consecutive_429s = 0
                    self.bot.global_consecutive_429s = 0
                except discord.HTTPException as e:
                    if e.status == 429:
                        await self._handle_429(e, "reaction")
                    else:
                        logger.debug(f"No se pudo agregar reacción '{reaction_emoji}': {e}")
                except Exception as e:
                    logger.debug(f"Error aplicando reacción '{reaction_emoji}': {e}")

            # 2. Enviar respuesta de texto si hay contenido verbal (usando Reply nativo sin @ping)
            # Se vuelve a mirar: los permisos pueden cambiar mientras el LLM responde (o hubo un 403 reciente)
            if reply and not (allowed_send and can_send(message)):
                logger.info(f"Sin permiso para escribir en el canal {message.channel.id}; respuesta descartada.")
                reply = ""
            if reply and self._paused():
                reply = ""  # otro cog activó la pausa mientras se generaba la respuesta
            if reply:
                try:
                    sent_msg = await self._send_reply_chunks(message, reply)
                    self.consecutive_429s = 0
                    self.bot.global_consecutive_429s = 0

                    self.recent_replies.add(message.channel.id, reply.strip())  # Spec-024
                    if is_direct_mention:
                        self._last_reply_to[(message.channel.id, message.author.id)] = time.time()  # Spec-026

                    # Guardar respuesta en SQLite/Buffer para tener el contexto cronológico perfecto
                    await self.bot.user_repo.log_message(
                        self.bot.user.id,
                        bot_name,
                        message.guild.id,
                        str(message.guild.name),
                        message.channel.id,
                        str(message.channel.name),
                        reply.strip(),
                    )

                    # Log asíncrono no-bloqueante
                    asyncio.create_task(
                        self._log_interaction(
                            message,
                            trigger_type,
                            getattr(self.bot.nlp_service, "active_provider", "gemini"),
                            reply,
                        )
                    )

                    # Spec-030: seguir sus risas, chiste usado, opinión usada o formada
                    flavor = await self._after_reply_flavor(
                        message, sent_msg, reply.strip(), clean_content, is_direct_mention
                    )

                    # Iniciar análisis reflexivo de recuerdos en segundo plano (asíncrono, 0 lag al usuario)
                    if hasattr(self.bot, "memory_service") and self.bot.memory_service:
                        opinion = flavor.get("opinion")
                        asyncio.create_task(
                            self.bot.memory_service.analyze_and_record_memory(
                                user_id=message.author.id,
                                user_name=message.author.display_name,
                                user_message=clean_content,
                                dalet_reply=reply.strip(),
                                nlp_service=self.bot.nlp_service,
                                server_id=server_id,
                                opinion_stance=opinion["stance"]
                                if opinion and opinion.get("kind") == "learned"
                                else None,
                                on_opinion_pushback=self._pushback_callback(opinion, message.author.id, server_id),
                            )
                        )

                    # Logros "Con Dalet" (Hola, Dalet / rachas de chat). Nunca en turnos proactivos
                    # ni se agregan al mensaje: solo se guardan (y quedan como hito para que los saque ella).
                    if trigger_type != "proactive":
                        asyncio.create_task(self._record_chat_usage(message.author, server_id))

                except discord.HTTPException as e:
                    if e.status == 429:
                        await self._handle_429(e, "send_message")
                    elif not handle_send_forbidden(e, message.channel, "send_message"):
                        logger.error(f"Error HTTP enviando mensaje: {e}")

            if not is_direct_mention:
                now_ts = time.time()
                if reply or reaction_emoji:
                    self.last_reply_time = now_ts
                    self.message_counter = 0
                    self.proactive_channels[message.channel.id] = {
                        "count": 0,
                        "last_reply_time": now_ts,
                    }
                else:
                    # Si eligió [PASS], hacer una pausa breve antes de volver a evaluar el canal
                    self.proactive_channels[message.channel.id] = {
                        "count": MIN_MESSAGES_BETWEEN_REPLIES // 2,
                        "last_reply_time": now_ts - (COOLDOWN_TIME // 2),
                    }

        except Exception as e:
            logger.error(f"Error generando respuesta: {e}", exc_info=True)
        finally:
            self.active_user_responses.discard(user_id)

    @staticmethod
    async def _record_chat_usage(author, server_id) -> None:
        try:
            from services.dalet_usage import get_usage_service

            await get_usage_service().record(author.id, server_id, chat=True)
        except Exception as e:
            logger.debug(f"[Con Dalet] no se pudo registrar el chat de {getattr(author, 'id', '?')}: {e}")

    async def _send_reply_chunks(self, message: discord.Message, reply: str):
        """Envía la respuesta partida en trozos de <=2000 caracteres.

        El primero va como reply nativo (sin @ping) si hay permiso para leer el historial;
        el resto con channel.send. Si el reply falla por algo que no sea 429 (p. ej. el mensaje
        original se borró), ese mismo trozo se reenvía con channel.send: nunca el texto entero.
        """
        mentions = discord.AllowedMentions(everyone=False, roles=False, users=True)
        chunks = split_message(reply)
        if not chunks:
            return None
        first, rest = chunks[0], chunks[1:]
        if hasattr(message, "reply") and can_reply_with_reference(message):
            try:
                sent = await message.reply(first, mention_author=False, allowed_mentions=mentions)
            except discord.HTTPException as e_rep:
                # 429 o 403: reenviar con channel.send solo sumaría otra petición rechazada
                if e_rep.status in (429, 403):
                    raise
                sent = await message.channel.send(first, allowed_mentions=mentions)
        else:
            sent = await message.channel.send(first, allowed_mentions=mentions)
        for chunk in rest:
            if self._paused() or not can_send(message):
                return sent
            await message.channel.send(chunk, allowed_mentions=mentions)
        return sent  # Spec-030: el primer trozo, para seguir las risas

    async def _log_interaction(self, message: discord.Message, trigger_type: str, provider: str, reply: str):
        """Registra la interacción de IA en BD de forma no-bloqueante."""
        try:
            await self.bot.analytics_repo.log_ai_interaction(
                message.guild.id, message.channel.id, trigger_type, provider, 0, True
            )
        except Exception:
            pass


async def setup(bot):
    await bot.add_cog(DaletNLPChat(bot))
