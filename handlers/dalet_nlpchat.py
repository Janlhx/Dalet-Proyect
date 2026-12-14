import logging
import random
import re
import time
import asyncio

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
from services.persona.tone import RecentReplies, is_too_similar, pick_non_repeating
from services.persona import addressing

logger = logging.getLogger("dalet.handlers.nlp")

# Configuración de comportamiento proactivo (Spec-027: las reglas viven en services/proactive.py)
from services.proactive import (  # noqa: E402  (se reexportan para comandos y tests)
    BASE_RESPONSE_RATE, COOLDOWN_TIME, MIN_MESSAGES_BETWEEN_REPLIES, MAX_MESSAGES_WINDOW,
    REACTION_COOLDOWN, PREFILTER_LINES, is_meaningful, new_channel_state, proactive_gate, run_prefilter,
)
REACTIVE_SESSION_MAX = 12
REACTIVE_SESSION_COOLDOWN = 2
REPEAT_NOTICE_KEYS = ("chat.repeat_1", "chat.repeat_2", "chat.repeat_3")  # Spec-024: avisos localizados, sin repetir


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
        self.proactive_gate = proactive_gate  # Spec-027: topes diarios y contadores compartidos con el Dashboard
        self.reaction_cooldowns: TTLCache = TTLCache(maxsize=2000, ttl=3600)
        self._cooldown_notified: TTLCache = TTLCache(maxsize=5000, ttl=3600)  # avisos de cooldown ya enviados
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
            logger.warning(
                f"Rate limit excedido para canal {channel_id} (Tokens: {c_tokens:.2f})"
            )
            return False

        # 3. Límite de Usuario (máx 3 tokens de ráfaga, recarga 1 token / 5s)
        u_tokens, u_last = self.user_ratelimits.get(user_id, (3.0, now))
        u_elapsed = now - u_last
        u_tokens = min(3.0, u_tokens + u_elapsed * (1.0 / 5.0))
        self.user_ratelimits[user_id] = (u_tokens, now)

        if u_tokens < 1.0:
            self._last_wait = ("user", (1.0 - u_tokens) * 5.0)
            logger.warning(
                f"Rate limit excedido para usuario {user_id} (Tokens: {u_tokens:.2f})"
            )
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

    async def _notify_cooldown(self, message: discord.Message, kind: str, seconds: float):
        """
        Avisa al usuario de que Dalet está en cooldown con él, una sola vez por ventana de cooldown.
        Discord solo permite mensajes efímeros en interacciones (slash), así que en el chat se usa
        una respuesta corta que se borra sola a los 10 segundos.
        """
        now = time.time()
        key = (message.guild.id if message.guild else 0, message.author.id)
        if now < self._cooldown_notified.get(key, 0.0):
            return
        self._cooldown_notified[key] = now + max(seconds, 10.0)
        try:
            from ui.locales import t
            try:
                lang = await self.bot.admin_repo.resolve_language(
                    message.author.id, message.guild.id if message.guild else None, default="en"
                )
            except Exception:
                lang = "en"
            secs = max(1, int(seconds + 0.99))
            wait = f"{secs // 60} min" if secs >= 120 else f"{secs}s"
            await message.reply(
                t(f"chat.cooldown_{kind}", lang, wait=wait),
                mention_author=False,
                delete_after=10,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except discord.HTTPException as e:
            if e.status == 429:
                await self._handle_429(e, "cooldown_notice")
        except Exception as e:
            logger.debug(f"No se pudo avisar del cooldown: {e}")

    async def _handle_429(self, exception, source="unknown"):
        """Centraliza el manejo de errores 429 con backoff exponencial."""
        self.bot.global_consecutive_429s += 1
        self.consecutive_429s = self.bot.global_consecutive_429s

        is_hard_limit = "1015" in str(exception) or "Cloudflare" in str(exception)

        if is_hard_limit:
            wait_secs = min(180 * (2 ** (self.consecutive_429s - 1)), 1800)
            logger.error(
                f"HARD Rate Limit (Cloudflare 1015) en {source}. Throttle: {wait_secs}s"
            )
        else:
            wait_secs = min(30 * (2 ** (self.consecutive_429s - 1)), 600)
            logger.warning(f"Discord 429 en {source}. Throttle: {wait_secs}s")

        self.error_cooldown = time.time() + wait_secs
        self.bot.global_error_cooldown = self.error_cooldown

        try:
            await self.bot.analytics_repo.log_error(
                "discord_429_hard" if is_hard_limit else "discord_429",
                f"Source: {source}. Throttle: {wait_secs}s. Consecutivos: {self.consecutive_429s}",
                f"dalet_nlpchat.{source}",
                None,
            )
        except Exception:
            pass

        return wait_secs

    @staticmethod
    def _is_meaningful_proactive_message(content: str) -> bool:
        """
        Verifica si un mensaje tiene suficiente sustancia conversacional para que valga
        la pena evaluarlo en modo proactivo (descarta monosílabos, risas sueltas o links puros).
        """
        return is_meaningful(content)

    def _proactive_state(self, channel_id: int) -> dict:
        """Spec-027: estado propio del canal. Un canal nuevo empieza con last_reply_time = 0,
        sin heredar el último momento en que Dalet habló en OTRO canal."""
        state = self.proactive_channels.get(channel_id)
        if state is None:
            state = new_channel_state()
            self.proactive_channels[channel_id] = state
        return state

    def _should_respond(self, channel_id: int = 0, content: str = "", author_id: int | None = None,
                        now: float | None = None) -> bool:
        """
        Decide si el bot debe evaluar una intervención proactiva en este canal (sin llamar a la IA).
        Spec-027: cuenta personas, no mensajes (ver services/proactive.py). El motivo del último
        "no" queda en self._last_proactive_reason.
        """
        state = self._proactive_state(channel_id)
        ok, reason = self.proactive_gate.observe(state, channel_id, author_id, content, now=now)
        self.proactive_channels[channel_id] = state
        self.message_counter = state["count"]
        self._last_proactive_reason = reason
        if not ok:
            logger.debug(f"[PROACTIVE] skip reason={reason} channel={channel_id}")
        return ok

    async def _recent_lines(self, message: discord.Message, bot_name: str) -> list[tuple[str, str]]:
        """Spec-027: últimos mensajes del canal para el pre-filtro (leídos al momento, no se guardan)."""
        lines: list[tuple[str, str]] = []
        try:
            async for prev in message.channel.history(limit=PREFILTER_LINES - 1, before=message):
                is_me = self.bot.user is not None and prev.author.id == self.bot.user.id
                lines.append((bot_name if is_me else prev.author.display_name, prev.content or ""))
        except Exception as e:
            logger.debug(f"[PROACTIVE] sin historial para el pre-filtro: {e}")
        lines.reverse()
        lines.append((message.author.display_name, message.content or ""))
        return lines[-PREFILTER_LINES:]

    async def _maybe_proactive(self, message: discord.Message, bot_name: str) -> None:
        """
        Spec-027: cascada del modo proactivo, de lo más barato a lo más caro:
        personas/umbral/topes (memoria) -> presupuesto proactivo -> rate limit ->
        pre-filtro de una letra (juez barato) -> llamada completa.
        Todo el costo de IA se cobra al servidor (scope proactivo, sin usuario).
        """
        channel_id = message.channel.id
        if not self._should_respond(channel_id, message.content, message.author.id):
            reason = getattr(self, "_last_proactive_reason", "")
            if reason in ("few_authors", "cap"):
                logger.info(f"[PROACTIVE] skip reason={reason} channel={channel_id}")
            return

        gate = self.proactive_gate
        state = self._proactive_state(channel_id)
        from services.ai_budget import ai_budget, set_proactive_scope
        set_proactive_scope(message.guild.id, channel_id)

        if ai_budget.check():
            return gate.record_skip(state, channel_id, "budget")

        if not self._check_rate_limit(message.guild.id, channel_id, self.bot.user.id, priority="proactive"):
            return gate.record_skip(state, channel_id, "ratelimit")

        lines = await self._recent_lines(message, bot_name)
        if not await run_prefilter(getattr(self.bot, "nlp_service", None), lines, bot_name):
            return gate.record_skip(state, channel_id, "prefilter_N")
        gate.record_prefilter_yes()

        await self.generate_response(
            message,
            is_direct_mention=False,
            trigger_type="proactive",
            bot_name=bot_name,
        )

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

        # Respuesta prioritaria de estado de conexión
        if content_lower in ("dalet on", "dalet, on", "dale on"):
            logger.info(f"Trigger 'dalet on' en #{message.channel.name}")
            try:
                await message.channel.send("estoy on")
            except discord.HTTPException as e:
                logger.error(f"Error respondiendo 'dalet on': {e}")
            return

        # Ignorar comandos del bot y prefijos comunes de otros bots
        if message.content.startswith(
            (*config.ALL_BOT_PREFIXES, "!", "/", ".", "?", "$", ">", "-", "+")
        ):
            return

        # Throttling por rate limits previos
        if time.time() < self.error_cooldown:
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
                    if saved is not None:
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
                custom_name = await self.bot.admin_repo.get_server_custom_name(
                    message.guild.id
                )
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
                bot_mentioned or self._is_reply_to_bot(message)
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
                if not self._check_rate_limit(message.guild.id, message.channel.id, message.author.id, priority="mention"):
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
                is_proactive = await self.bot.user_repo.is_channel_proactive(
                    message.channel.id
                )
            except Exception as e:
                logger.debug(f"Error consultando proactividad (usando False): {e}")

            # Si el mensaje menciona a OTRO bot (ej. Sengo, Mudae), no meterse en modo proactivo
            mentions_other_bot = any(
                getattr(m, "bot", False) and (not self.bot.user or m.id != self.bot.user.id)
                for m in getattr(message, "mentions", [])
            )
            if mentions_other_bot:
                return

            if is_proactive:
                await self._maybe_proactive(message, custom_name)
        except Exception as e:
            logger.error(f"Error procesando on_message en DaletNLPChat: {e}", exc_info=e)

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

    async def _is_addressed(self, message: discord.Message, custom_name: str, reply_mode: str, bot_mentioned: bool) -> bool:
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
            nlp, message.content, custom_name or "Dalet", recently_talking=recent,
        )
        self._addressing_cache[message.id] = result
        logger.info(
            f"[ADDRESSING] Juez: {'a ella' if result else 'sobre ella'} "
            f"(msg {message.id}, recently_talking={recent})"
        )
        return result

    async def _send_repeat_notice(self, message: discord.Message):
        """Spec-024: aviso corto cuando alguien manda el mismo mensaje dos veces seguidas.

        Antes eran 3 frases fijas en español elegidas al azar (1 de cada 3 veces salía la misma).
        Ahora vienen de ui/locales.py en el idioma del server y nunca se repite la última del canal.
        """
        from ui.locales import t
        try:
            lang = await self.bot.admin_repo.resolve_language(
                message.author.id, message.guild.id if message.guild else None, default="en"
            )
        except Exception:
            lang = "en"
        options = [t(k, lang) for k in REPEAT_NOTICE_KEYS]
        last = self._last_repeat_notice.get(message.channel.id)
        line = pick_non_repeating(options, last)
        self._last_repeat_notice[message.channel.id] = line
        try:
            await message.channel.send(line)
        except discord.HTTPException as e:
            if e.status == 429:
                await self._handle_429(e, "repeat_notice")
        except Exception:
            pass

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

        if time.time() < self.error_cooldown:
            if is_direct_mention:
                logger.warning(
                    "Throttling activo por 429 previos. Ignorando respuesta."
                )
            return

        self.active_user_responses.add(user_id)
        try:
            # Recopilar imágenes adjuntas o en embeds del propio mensaje actual
            image_urls = []
            if message.attachments:
                for att in message.attachments:
                    if att.content_type and att.content_type.startswith("image/"):
                        image_urls.append(att.url)
                    elif any(
                        att.filename.lower().endswith(ext)
                        for ext in (".png", ".jpg", ".jpeg", ".gif", ".webp")
                    ):
                        image_urls.append(att.url)

            if message.embeds:
                for embed in message.embeds:
                    if embed.image and embed.image.url:
                        image_urls.append(embed.image.url)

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
                        if trigger_type == "proactive":
                            self.proactive_gate.record_skip(
                                self._proactive_state(message.channel.id), message.channel.id, "other_bot"
                            )
                        return

                    # Solo heredar imágenes del mensaje referenciado cuando el usuario menciona/habla con Dalet directamente
                    if is_direct_mention and not image_urls:
                        for att in ref.attachments:
                            if any(
                                att.filename.lower().endswith(ext)
                                for ext in (".png", ".jpg", ".jpeg", ".gif", ".webp")
                            ):
                                image_urls.append(att.url)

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
                            if emb.title: parts.append(f"Título: {emb.title}")
                            if emb.description: parts.append(f"Descripción: {emb.description}")
                            for f in emb.fields[:3]: parts.append(f"{f.name}: {f.value}")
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
                    "opina", "opinas", "qué tal", "que tal", "mi top", "este top",
                    "mi play", "mi jugada", "mis skills", "mi perfil", "eso", "esto",
                    "mira mi", "cómo ves", "como ves", "qué te parece", "que te parece",
                    "cómo juego", "como juego", "mi rendimiento", "califica mi", "critica mi",
                    "qué opinas de mi", "que opinas de mi", "cómo me ves", "como me ves"
                )
                if any(p in message.content.lower() for p in trigger_probes):
                    try:
                        async for prev_msg in message.channel.history(limit=6, before=message):
                            if prev_msg.author == self.bot.user and prev_msg.embeds:
                                emb = prev_msg.embeds[0]
                                parts = []
                                if emb.title: parts.append(f"Título: {emb.title}")
                                if emb.description: parts.append(f"Descripción: {emb.description}")
                                for f in emb.fields[:5]: parts.append(f"{f.name}: {f.value}")
                                ref_summary = f"[Contexto visual reciente en este canal: Hace un momento enviaste tú ({bot_name}) este Embed: {' | '.join(parts)}]"
                                break
                    except Exception as e:
                        logger.debug(f"Error consultando historial reciente de embeds: {e}")

            image_urls = list(dict.fromkeys(image_urls))[:1]  # Solo 1 imagen

            # Normalizar menciones numéricas de Discord a nombres reales para que la IA entienda a quién se refieren
            clean_content = message.content
            if self.bot.user:
                clean_content = re.sub(rf"<@!?{self.bot.user.id}>", f"@{bot_name}", clean_content)
            for mentioned_user in getattr(message, "mentions", []):
                if self.bot.user and mentioned_user.id == self.bot.user.id:
                    continue
                m_label = f"@{mentioned_user.display_name} [BOT]" if getattr(mentioned_user, "bot", False) else f"@{mentioned_user.display_name}"
                clean_content = re.sub(rf"<@!?{mentioned_user.id}>", m_label, clean_content)
            # Reemplazar menciones restantes sin resolver por '@usuario'
            clean_content = re.sub(r"<@!?\d+>", "@usuario", clean_content)
            clean_content = clean_content.strip() or message.content
            # Truncado de seguridad para evitar muros de texto abusivos (máx 400 caracteres)
            if len(clean_content) > 400:
                clean_content = clean_content[:400] + "..."

            # Obtener contexto de conversación del canal (solo inyectar memorias personales en mención directa)
            server_id = message.guild.id if message.guild else None
            is_proactive_turn = trigger_type == "proactive"
            from services.ai_budget import set_ai_scope, set_proactive_scope
            if is_proactive_turn:
                # Spec-027: el costo de un turno proactivo es del servidor, no de quien escribió
                set_proactive_scope(server_id, message.channel.id)
            else:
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
                members_list = [
                    m.display_name for m in message.channel.members if not m.bot
                ][:6]
                active_users = ", ".join(members_list)

            # Obtener idioma configurado del servidor (default: 'en')
            server_lang = "en"
            if message.guild:
                try:
                    server_lang = await self.bot.admin_repo.resolve_language(message.author.id, message.guild.id, default="en")
                except Exception:
                    server_lang = "en"

            # Cooldown de reacciones con emoji (180s por canal) para no saturar con emojis seguidos
            can_react = time.time() >= self.reaction_cooldowns.get(message.channel.id, 0.0)
            if is_proactive_turn and self.proactive_gate.reactions_capped(message.channel.id):
                can_react = False  # Spec-027: tope de reacciones del canal en la última hora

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
                        allow_reactions=can_react,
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
                    if is_direct_mention:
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
                    try:
                        raw_reply = await _ask_llm()
                    except Exception as e:
                        logger.error(f"Error llamando nlp_service (sin typing): {e}")
                        raw_reply = None
                except Exception as e:
                    logger.error(f"Error llamando nlp_service: {e}")
                    raw_reply = None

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
            if reply and is_proactive_turn and self.proactive_gate.lines_capped(message.channel.id):
                reply = ""  # Spec-027: tope de líneas de la última hora alcanzado mientras se generaba
            spoke = reacted = False

            # 1. Aplicar reacción con emoji si Dalet decidió reaccionar al mensaje (respetando cooldown)
            if reaction_emoji and can_react:
                try:
                    await message.add_reaction(reaction_emoji)
                    reacted = True
                    self.reaction_cooldowns[message.channel.id] = time.time() + REACTION_COOLDOWN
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
            if reply:
                try:
                    if hasattr(message, "reply"):
                        try:
                            await message.reply(reply, mention_author=False, allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=True))
                        except discord.HTTPException as e_rep:
                            if e_rep.status == 429:
                                raise
                            await message.channel.send(reply, allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=True))
                    else:
                        await message.channel.send(reply, allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=True))
                    self.consecutive_429s = 0
                    self.bot.global_consecutive_429s = 0
                    spoke = True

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

                    # Iniciar análisis reflexivo de recuerdos en segundo plano (asíncrono, 0 lag al usuario)
                    if hasattr(self.bot, "memory_service") and self.bot.memory_service:
                        asyncio.create_task(
                            self.bot.memory_service.analyze_and_record_memory(
                                user_id=message.author.id,
                                user_name=message.author.display_name,
                                user_message=clean_content,
                                dalet_reply=reply.strip(),
                                nlp_service=self.bot.nlp_service,
                                server_id=server_id,
                            )
                        )

                except discord.HTTPException as e:
                    if e.status == 429:
                        await self._handle_429(e, "send_message")
                    else:
                        logger.error(f"Error HTTP enviando mensaje: {e}")

            if is_proactive_turn:
                if spoke or reacted:
                    self.last_reply_time = time.time()
                    self.message_counter = 0
                # Spec-027: reinicia el umbral (o pausa tras [PASS]), suma a los topes y deja una línea INFO
                self.proactive_gate.record_outcome(
                    self._proactive_state(message.channel.id), message.channel.id, spoke=spoke, reacted=reacted,
                )

        except Exception as e:
            logger.error(f"Error generando respuesta: {e}", exc_info=True)
        finally:
            self.active_user_responses.discard(user_id)


    async def _log_interaction(
        self, message: discord.Message, trigger_type: str, provider: str, reply: str
    ):
        """Registra la interacción de IA en BD de forma no-bloqueante."""
        try:
            await self.bot.analytics_repo.log_ai_interaction(
                message.guild.id, message.channel.id, trigger_type, provider, 0, True
            )
        except Exception:
            pass


async def setup(bot):
    await bot.add_cog(DaletNLPChat(bot))
