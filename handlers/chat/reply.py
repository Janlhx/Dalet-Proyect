"""Cómo responde Dalet: generar la respuesta, enviarla en trozos y registrar uso (Spec-034: DaletNLPChat partido en mixins)."""

import asyncio
import re
import time

import discord

from handlers.chat.common import COOLDOWN_TIME, MIN_MESSAGES_BETWEEN_REPLIES, logger
from services.discord_guard import (
    can_react,
    can_reply_with_reference,
    can_send,
    handle_send_forbidden,
)
from services.message_split import split_message
from services.nlp.vision import collect_image_urls, max_images_per_message
from services.persona.tone import is_too_similar


class ChatReplyMixin:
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

    async def _build_mentioned_users_public_context(self, message: discord.Message, server_id: int | None) -> str:
        """Resumen público de terceros mencionados EN EL MISMO SERVIDOR (nunca en DM, nunca memorias L1/L2/L3)."""
        if not server_id or not getattr(message, "mentions", None):
            return ""
        user_repo = getattr(self.bot, "user_repo", None)
        if not user_repo or not hasattr(user_repo, "get_user_public_messages_in_server"):
            return ""

        from services.privacy_service import privacy

        blocks = []
        seen_ids = set()
        bot_id = self.bot.user.id if self.bot.user else None
        for mentioned in message.mentions:
            uid = getattr(mentioned, "id", None)
            if not uid or uid in seen_ids or uid == bot_id or uid == message.author.id:
                continue
            if getattr(mentioned, "bot", False):
                continue
            seen_ids.add(uid)
            if len(seen_ids) > 2:
                break

            try:
                if not await privacy.can_store(uid, server_id):
                    blocks.append(
                        f"[Resumen público de {mentioned.display_name}]: Esta persona desactivó el registro de mensajes; no des datos ni resúmenes sobre ella."
                    )
                    continue
                msgs = await user_repo.get_user_public_messages_in_server(uid, server_id, limit=6)
                stats = None
                if hasattr(user_repo, "get_user_social_stats"):
                    try:
                        stats = await user_repo.get_user_social_stats(uid, server_id)
                    except Exception:
                        stats = None
            except Exception as e:
                logger.debug(f"Error cargando resumen público de {uid} en servidor {server_id}: {e}")
                continue

            if not msgs and not stats:
                continue

            parts = []
            if stats and stats.get("total_messages"):
                parts.append(f"{stats['total_messages']} mensajes registrados en este servidor")
            if msgs:
                snippets = " | ".join(
                    f'"{(m.get("content") or "").replace(chr(10), " ")[:110]}"' for m in msgs if m.get("content")
                )
                if snippets:
                    parts.append(f"mensajes públicos recientes aquí: {snippets}")
            if parts:
                blocks.append(
                    f"[Resumen público de {mentioned.display_name} en ESTE servidor (solo chat público aquí)]: "
                    + "; ".join(parts)
                )

        return "\n".join(blocks)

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

            # En servidor (nunca en DM): resumen público acotado de terceros mencionados en este server
            if message.guild and is_direct_mention:
                mentioned_public_ctx = await self._build_mentioned_users_public_context(message, server_id)
                if mentioned_public_ctx:
                    context = f"{context}\n\n{mentioned_public_ctx}" if context else mentioned_public_ctx

            # Inyectar miembros activos solo si es contextualmente relevante (DMChannel no tiene .members)
            active_users = ""
            content_lower_probe = clean_content.lower()
            if message.guild and any(
                k in content_lower_probe for k in ("quién", "quien", "gente", "todos", "alguien", "sala", "canal")
            ):
                members_list = [m.display_name for m in message.channel.members if not m.bot][:6]
                active_users = ", ".join(members_list)

            # Obtener idioma configurado del servidor (en DM: preferencia guardada por /dm o 'es')
            if message.guild:
                server_lang = "en"
                try:
                    server_lang = await self.bot.admin_repo.resolve_language(
                        message.author.id, message.guild.id, default="en"
                    )
                except Exception:
                    server_lang = "en"
            else:
                dm_langs = getattr(self, "dm_languages", {})
                server_lang = dm_langs.get(message.author.id, "es")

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
                        is_dm=(message.guild is None),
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

                    # Guardar respuesta en SQLite/Buffer para tener el contexto cronológico perfecto (solo en servidores)
                    if message.guild:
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
                message.guild.id if message.guild else 0, message.channel.id, trigger_type, provider, 0, True
            )
        except Exception:
            pass
