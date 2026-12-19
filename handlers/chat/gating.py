"""Cuándo responde Dalet: rate limits, sesiones reactivas, avisos de cooldown y presupuesto, si la mencionaron (Spec-034: DaletNLPChat partido en mixins)."""

import random
import re
import time

import discord

from handlers.chat.common import (
    BASE_RESPONSE_RATE,
    COOLDOWN_TIME,
    MAX_MESSAGES_WINDOW,
    MIN_MESSAGES_BETWEEN_REPLIES,
    NOTICE_KEYS,
    REACTIVE_SESSION_COOLDOWN,
    REACTIVE_SESSION_MAX,
    logger,
)
from services.discord_guard import (
    can_react,
    can_reply_with_reference,
    can_send,
    handle_send_forbidden,
    is_paused,
    pause_for_ip_block,
)
from services.notice_throttle import NOTICE_REACTION, REACT, SEND
from services.persona import addressing
from services.persona.tone import pick_non_repeating


class ChatGatingMixin:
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
