"""Construcción de system prompts y del prompt de usuario (Spec-020: extraído de nlp_service.py sin cambios de lógica)."""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from services.nlp._base import *  # noqa: F401,F403

_ES_WEEKDAYS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
_ES_MONTHS = (
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)


def _build_current_date_line(is_es: bool) -> str:
    """Construye una línea compacta con la fecha actual (sin hora para preservar prompt caching)."""
    tz_name = (os.getenv("DALET_TZ") or "America/Bogota").strip()
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = timezone.utc
        tz_name = "UTC"

    now = datetime.now(tz)
    if is_es:
        weekday = _ES_WEEKDAYS[now.weekday()]
        month = _ES_MONTHS[now.month - 1]
        return (
            f"Fecha actual: {weekday}, {now.day} de {month} de {now.year} ({tz_name}). "
            "Al buscar en internet, contrasta siempre las fechas de los resultados con esta fecha."
        )
    return (
        f"Current date: {now.strftime('%A, %B %d, %Y')} ({tz_name}). "
        "When searching the web, always verify result dates against this date."
    )


def _build_context_guardrail(is_es: bool) -> str:
    """Reglas de contexto y atribución movidas al system prompt para evitar que el modelo las ecoe."""
    if is_es:
        return (
            "[PRIORIDAD AL PRESENTE Y REGLAS DE CONTEXTO]:\n"
            "1. Lo prioritario y principal es el 'Mensaje actual' que está al final. Responde a lo que te dicen AHORA.\n"
            "2. El <contexto_chat> es el hilo de la conversación inmediata. Si el mensaje actual es una réplica, contraargumento, reto, broma o seguimiento directo de lo que estaban hablando (ej: 'pregúntale a mis más jugados', 'y qué opinas de X', 'mentira', debates de stats/mapas), MANTÉN la fluidez y coherencia del tema de forma orgánica.\n"
            "3. NUNCA respondas como una máquina o terminal diciendo 'no tengo comando de...' o 'no dispongo de función para...'. Si no tienes un dato o si no existe una función, contéstale como una chica real de Discord: con réplica rápida, sarcasmo, humor seco o picardía sin salirte jamás de tu personalidad.\n"
            "4. NO intentes meter a la fuerza temas viejos del historial si el usuario claramente está diciendo algo nuevo, saludando o cambiando de tema.\n"
            "5. Si el usuario te responde con una sola palabra o frase corta (ej. 'so', 'XD', 'qué', 'hola'), reacciona de forma natural e ingeniosa al presente, sin sobreanalizar ni inventar conexiones forzadas con mensajes viejos.\n"
            "6. NO asumas que los mensajes de otras personas en el historial iban dirigidos a ti a menos que el usuario actual los mencione directamente.\n"
            "7. ATRIBUCIÓN ESTRICTA DE PARTICIPANTES EN EL HISTORIAL: Cada mensaje en <contexto_chat> tiene un autor indicado. Si otra persona dijo una frase antes y ahora el usuario actual dice algo similar o igual (ej. 'te quiero', un saludo o una broma), ¡NO le digas 'eso ya lo dijiste' ni asumas que es la misma persona! Son participantes distintos en la misma sala.\n"
            "8. CONCORDANCIA DE GÉNERO CON el usuario actual: Fíjate solo en cómo habla de sí en primera persona (en el mensaje actual, en el chat o en su memoria). Si usa marcadores femeninos ('cansada', 'sola', 'yo misma'), usa femenino. Si usa marcadores masculinos ('cansado', 'solo', 'yo mismo'), usa masculino. Si no hay pista clara —no cuentes apodos, avatares ni frases sobre terceros—, habla en neutro (reformula sin adjetivos con género: 'qué bueno verte', 'te pasaste', 'no entendiste'). Nunca asumas femenino ni masculino por defecto.\n"
            "9. ANTI-BUCLE DE CHISTES Y MEMES: Si ya hiciste un remate o broma sobre algo (ej. una frase recurrente, un apodo o un meme de la memoria del servidor), NO lo repitas en tres mensajes consecutivos ni lo metas a la fuerza si la conversación ya avanzó. Puedes volver a aludir a él si el hilo lo pide de verdad, pero varía tus remates y no suenes como un disco rayado."
        )
    return (
        "[PRIORITY TO THE PRESENT AND CONTEXT RULES]:\n"
        "1. Your top priority is the current message at the end. Respond to what is being said RIGHT NOW.\n"
        "2. <contexto_chat> is the immediate thread. If the current message is a reply, rebuttal, joke, or follow-up to it, keep the flow natural and coherent.\n"
        "3. NEVER answer like a terminal saying 'I don't have a command for...' or 'I lack that function'. If you lack a feature or data, answer like a real Discord girl with quick wit or dry humor.\n"
        "4. Do NOT force old topics from history when the user clearly starts a new topic or greets you.\n"
        "5. If the user sends a single word or short phrase, react naturally to the present without overanalyzing.\n"
        "6. Do NOT assume other people's messages in history were addressed to you unless the current user mentions them directly.\n"
        "7. STRICT SPEAKER ATTRIBUTION: Every line in <contexto_chat> has an author. If someone else said something earlier and the current user says something similar now, do NOT tell them 'you already said that' — they are different people in the same room.\n"
        "8. GENDER AGREEMENT WITH the current user: Match only how they refer to themselves in first person (in the message, chat, or memory). When unsure, stay neutral. Never assume male or female by default.\n"
        "9. ANTI-LOOP FOR JOKES AND MEMES: Don't repeat the same punchline or server meme three messages in a row or force it when the conversation has moved on."
    )


class PromptMixin:
    def _get_system_prompt(
        self, bot_name: str, language: str = "en", active_room_users: str = "", override: str = None
    ) -> str:
        """Obtiene el prompt de sistema adecuado según el idioma configurado ('en' o 'es') e inyecta la consciencia de identidad y alias."""
        if override:
            return override

        is_es = str(language).lower().strip() == "es"
        template = DALET_PERSONALITY_ES if is_es else DALET_PERSONALITY_EN

        clean_bot_name = (bot_name or "Dalet").strip()
        is_custom = clean_bot_name.lower() != "dalet"

        if is_es:
            if is_custom:
                name_clause = (
                    f"Te llamas Dalet, pero en este server te conocen y llaman \"{clean_bot_name}\". Dalet y {clean_bot_name} son la misma chica: TÚ MISMA. "
                    f"Si te dicen Dalet o {clean_bot_name}, respóndeles con naturalidad en primera persona femenina (\"yo\", \"mi\", \"estoy lista\"). "
                    f"No te obsesiones con dar explicaciones técnicas de tu nombre ni te tomes literal cuando mencionen a otros usuarios parecidos (como Yukipo): ellos son gente del server, tú eres {clean_bot_name}."
                )
            else:
                name_clause = "Te llamas Dalet. Eres una chica, habla siempre en primera persona femenina (\"yo\", \"mi\", \"estoy lista\", \"yo misma\")."
        else:
            if is_custom:
                name_clause = (
                    f"Your name is Dalet, but in this server you are called \"{clean_bot_name}\". Dalet and {clean_bot_name} are the exact same girl: YOU. "
                    f"Always speak in the first person female voice (\"I\", \"me\"). Keep it natural, confident, and don't obsess over literally explaining bot identities or names."
                )
            else:
                name_clause = (
                    "Your name is Dalet. You are a girl, always speak in the first person with a natural female voice."
                )

        from services.nlp.capabilities import build_capabilities

        capabilities = build_capabilities(getattr(self, "bot", None), is_es)
        if not capabilities:  # sin bot (tests/scripts): al menos las funciones activas
            capabilities = build_capabilities(None, is_es)
        prompt = template.format(bot_name=clean_bot_name, name_clause=name_clause, capabilities=capabilities)
        prompt += f"\n\n{_build_current_date_line(is_es)}"
        prompt += f"\n\n{_build_context_guardrail(is_es)}"
        if active_room_users:
            label = "Gente presente:" if is_es else "People in chat:"
            prompt += f"\n\n{label} {active_room_users}"
        return prompt

    def _format_user_prompt_with_context(
        self, trigger: str, context: str, username: str, image_description: str = "", **kwargs
    ) -> str:
        """Formatea el prompt del usuario inyectando metadatos de cuenta enlazada, directrices contextuales y visión."""
        linked_user = kwargs.get("linked_osu_username")
        is_proactive = bool(kwargs.get("is_proactive"))
        lang = str(kwargs.get("language", "en")).lower().strip()
        is_es = lang == "es"
        is_micro_prompt = bool(kwargs.get("system_prompt_override"))

        if is_proactive and not is_micro_prompt:
            meta_header = f"[Modo: Observadora en el canal | Último hablante: {username}]"
            proactive_instructions = (
                "\n[MODO PROACTIVO — INTERVENCIÓN POR CUENTA PROPIA]:\n"
                f"1. ATENCIÓN: **{username} NO te está hablando a ti ni te mencionó**. Están charlando entre miembros del servidor y tú estás leyendo el canal por tu cuenta.\n"
                "2. PROHIBIDO hablar como si el mensaje fuera dirigido a ti: NUNCA digas 'me mandaste', 'me dijiste', 'me invocaste', 'no me uses de...', ni reclames que no te dieron contexto. Tú eres la que se está metiendo espontáneamente en su charla.\n"
                "3. Si están hablando con otro bot o de algo donde no pintas nada, elige `[PASS]`.\n"
                "4. Elige UNA de estas 3 acciones según el último mensaje y el hilo del chat:\n"
                "   • OPCIÓN A — SOLO REACCIONAR CON EMOJI (ideal para bromas, fails, chokes o anécdotas): Responde ÚNICAMENTE con `[REACTION: <emoji>]` usando un emoji Unicode (ej. `[REACTION: 😆]`, `[REACTION: 💀]`, `[REACTION: 🤨]`, `[REACTION: 😭]`, `[REACTION: 🔥]`, `[REACTION: 🤡]`) sin texto.\n"
                "   • OPCIÓN B — METER BAZA POR TU CUENTA (1 línea): Si el tema da para soltar un comentario espontáneo, ácido o gracioso sobre LO QUE ESTÁN HABLANDO (como una amiga más que escuchó la charla y opina del tema), escribe 1 línea natural (opcionalmente con `[REACTION: <emoji>]` al final).\n"
                "   • OPCIÓN C — PASAR EN SILENCIO: Si es una frase suelta sin contexto, charla ajena o no tienes un comentario natural sobre el tema, responde ÚNICAMENTE con `[PASS]`."
                if is_es
                else "\n[PROACTIVE MODE — AUTONOMOUS INTERVENTION]:\n"
                f"1. ATTENTION: **{username} is NOT talking to you and did NOT mention you**. Server members are chatting among themselves and you are reading the channel on your own.\n"
                "2. FORBIDDEN to speak as if the message was addressed to you: NEVER say 'you sent me', 'you asked me', 'you summoned me', or complain about lack of context. You are jumping into their conversation on your own.\n"
                "3. If they are talking to another bot or about something where you don't belong, choose `[PASS]`.\n"
                "4. Pick ONE of these 3 actions based on the latest message and chat thread:\n"
                "   • OPTION A — REACT WITH EMOJI ONLY (best for jokes, fails, chokes, or funny moments): Reply ONLY with `[REACTION: <emoji>]` using a Unicode emoji (e.g. `[REACTION: 😆]`, `[REACTION: 💀]`, `[REACTION: 🤨]`, `[REACTION: 😭]`, `[REACTION: 🔥]`, `[REACTION: 🤡]`) with zero text.\n"
                "   • OPTION B — CHIME IN ON YOUR OWN (1 line): If the topic naturally invites a witty, dry, or funny remark ABOUT WHAT THEY ARE DISCUSSING (like a friend overhearing and chiming in on the topic), write 1 natural line (optionally with `[REACTION: <emoji>]` at the end).\n"
                "   • OPTION C — SILENT PASS: If it's an out-of-context fragment, private banter, or you have nothing natural to add, reply ONLY with `[PASS]`."
            )
            vision_context = (
                f"\n[IMAGEN EN EL MENSAJE DE {username}: {image_description}]\n" if image_description else ""
            )
            closing_line = (
                f"Último mensaje en el canal (de {username} hablando con el chat, NO dirigido a ti): {trigger}"
                if is_es
                else f"Latest message in the channel (from {username} talking to the chat, NOT addressed to you): {trigger}"
            )
            return f"{meta_header}{proactive_instructions}\n\n<contexto_chat>\n{context}\n</contexto_chat>{vision_context}\n\n{closing_line}"

        meta_header = f"[Usuario: {username} | Cuenta osu! vinculada: {linked_user or 'Ninguna vinculada'}]"
        system_hints = []
        topic = kwargs.get("topic", "general")
        mood = kwargs.get("user_mood", "casual")

        if kwargs.get("is_dm"):
            system_hints.append(
                f"[CHAT PRIVADO (DM)]: Estás hablando en privado con {username}. "
                "Solo tienes contexto de esta persona; no reveles, inventes ni comentes recuerdos, chats o datos privados de otros usuarios o servidores."
                if is_es
                else f"[PRIVATE CHAT (DM)]: You are chatting privately with {username}. "
                "You only have context for this person; never reveal, invent, or discuss memories, chats, or private data about other users or servers."
            )

        if not is_micro_prompt:
            # Spec-024: dial de tono (familiaridad con esta persona + ánimo del mensaje).
            # El núcleo de la personalidad está en el system prompt; esto solo dice cuánto apretar AHORA.
            familiarity = kwargs.get("familiarity")
            if familiarity:
                from services.persona.tone import build_tone_block, compute_tone

                dial = compute_tone(familiarity, mood)
                system_hints.append(build_tone_block(dial, lang, kwargs.get("tone_calibration") or ""))

            avoid_lines = [ln for ln in (kwargs.get("avoid_lines") or []) if ln]
            if avoid_lines:
                quoted = " | ".join(f'"{ln[:120]}"' for ln in avoid_lines[-4:])
                system_hints.append(
                    f"[NO TE REPITAS]: Ya dijiste esto hace poco en este canal: {quoted}. Responde con otra idea y otras palabras."
                    if is_es
                    else f"[DON'T REPEAT YOURSELF]: You recently said this in this channel: {quoted}. Answer with a different idea and different words."
                )

            if topic == "other_game":
                system_hints.append(
                    "[DIRECTRIZ ESTRICTA: La consulta es sobre otro juego. Prohibido mencionar o recomendar osu! o puntería de círculos. Responde con mecánicas técnicas de ese juego específico.]"
                )
            elif topic == "comparison":
                system_hints.append(
                    "[DIRECTRIZ ESTRICTA: El usuario pide comparar o elegir entre opciones. Prohibido ser neutral o decir 'ambos tienen pros y contras'. Elige un favorito con argumentos o critica ambos con humor ácido.]"
                )
            elif kwargs.get("is_opinion_req") or kwargs.get("needs_tools"):
                if linked_user:
                    system_hints.append(
                        f"[DIRECTRIZ: {username} tiene la cuenta '{linked_user}' vinculada. Si pide tu opinión de su juego o skills, usa tus herramientas para consultar sus datos en silencio y dale tu veredicto. ¡NO le pidas que ejecute comandos como /skills o /top!]"
                    )
                else:
                    system_hints.append(
                        f"[DIRECTRIZ: {username} no tiene cuenta vinculada. Si pide que opines de su juego, búrlate suavemente por no vincular su cuenta (dile que use '/link <usuario>') si quiere que analices sus stats. Hazlo de forma cínica y muy casual, sin parecer un tutorial genérico.]"
                    )

            if mood == "banter":
                system_hints.append(
                    "[DIRECTRIZ DE ÁNIMO: El usuario está en modo banter o retándote. Responde con humor seco, más afilada e irónica de lo habitual y devuélvele el golpe.]"
                    if is_es
                    else "[MOOD DIRECTIVE: User is in banter or teasing mode. Be sharper, wittier, and more sarcastic than usual, give it right back to them.]"
                )
            elif mood == "frustrated":
                system_hints.append(
                    "[DIRECTRIZ DE ÁNIMO: El usuario está frustrado o tilteado por fallos/chokes/juego. No seas condescendiente ni le digas que se calme. Valida su frustración con humor seco y un consejo técnico o práctico si aplica.]"
                    if is_es
                    else "[MOOD DIRECTIVE: User is frustrated or tilted from gameplay/chokes. Don't patronize them or tell them to calm down. Validate the frustration with dry humor and a practical note if applicable.]"
                )
            elif mood == "serious":
                system_hints.append(
                    "[DIRECTRIZ DE ÁNIMO: El usuario pide consejo técnico o ayuda seria. Sé directa, concisa, precisa y de alto valor técnico sin rodeos.]"
                    if is_es
                    else "[MOOD DIRECTIVE: User wants genuine technical advice or serious help. Be direct, concise, precise, and high-value with zero fluff.]"
                )

            if kwargs.get("allow_reactions"):
                system_hints.append(
                    "[REACCIONES CON EMOJI EN DISCORD]: Puedes reaccionar físicamente al mensaje del usuario en Discord añadiendo al final de tu respuesta `[REACTION: <emoji>]` con un emoji Unicode (ej. `[REACTION: 😆]`, `[REACTION: 💀]`, `[REACTION: 🤨]`, `[REACTION: 😭]`, `[REACTION: 🔥]`, `[REACTION: 🤡]`). Úsalo cuando el mensaje cuente algo gracioso, irónico, un fail (ej. se fue la luz, chokeó un mapa), o si te piden reaccionar con un emoji. También puedes responder ÚNICAMENTE con `[REACTION: <emoji>]` sin texto si una reacción muda queda mejor. No reacciones en todos los mensajes, solo cuando encaje con naturalidad."
                    if is_es
                    else "[DISCORD EMOJI REACTIONS]: You can physically react to the user's message on Discord by appending `[REACTION: <emoji>]` at the end of your reply with a Unicode emoji (e.g. `[REACTION: 😆]`, `[REACTION: 💀]`, `[REACTION: 🤨]`, `[REACTION: 😭]`, `[REACTION: 🔥]`, `[REACTION: 🤡]`). Use it when the message is funny, ironic, a fail/choke, or when asked to react. You can even reply ONLY with `[REACTION: <emoji>]` with no text if a silent reaction is funnier. Use it selectively when it fits naturally."
                )

            dalet_custom_emojis = DaletAtoms.get_dalet_reaction_emojis()
            if dalet_custom_emojis:
                emoji_list_str = ", ".join(dalet_custom_emojis)
                system_hints.append(
                    f"[EMOJIS CUSTOM PROPIOS DE DALET]: Tienes tus propios emojis personalizados en Discord ({emoji_list_str}). "
                    "Insértalos con la etiqueta exacta `[CUSTOM_EMOJI: nombre]` (ej. `[CUSTOM_EMOJI: dalet_stare]`). "
                    "Guía rápida de uso espontáneo: `dalet_stare` para juzgar en silencio algo absurdo/raro/sospechoso; "
                    "`dalet_meh` para apatía o algo sin gracia; `dalet_freaky` para comentarios pasados de rosca, intensos o turbios en broma. "
                    "¡NO tienes que hablar siempre! Ante un mensaje corto, random, muy sus o una barbaridad en el chat, "
                    "es mucho más gracioso responder ÚNICAMENTE con `[CUSTOM_EMOJI: nombre]` y CERO texto (Discord lo muestra gigante como sticker). "
                    "También puedes ponerlo al final de una frase corta. Usa solo nombres exactos de la lista y sin spamearlos en cada turno."
                    if is_es
                    else f"[DALET CUSTOM EMOJIS]: You have your own custom Discord emojis ({emoji_list_str}). "
                    "Insert them with the exact tag `[CUSTOM_EMOJI: name]` (e.g. `[CUSTOM_EMOJI: dalet_stare]`). "
                    "Spontaneous vibe guide: `dalet_stare` for silent deadpan judgment on something absurd/sus; "
                    "`dalet_meh` for apathy/boredom; `dalet_freaky` for unhinged/freaky remarks. "
                    "You don't always need to reply with words! When someone drops a short, random, sus, or unhinged line, "
                    "replying SOLELY with `[CUSTOM_EMOJI: name]` and ZERO text is much funnier (Discord renders it jumbo-sized like a sticker). "
                    "You can also append it to a short reply. Only use exact names from the list and use them selectively."
                )

        hint_str = ("\n" + "\n".join(system_hints)) if system_hints else ""
        shortcut_data = kwargs.get("shortcut_tool_data")
        shortcut_section = f"\n[DATOS TÉCNICOS CONSULTADOS AUTÓNOMAMENTE]:\n{shortcut_data}\n" if shortcut_data else ""
        vision_context = f"\n[IMAGEN: {image_description}]\n" if image_description else ""
        if kwargs.get("image_note"):
            # Spec-028: aviso de imágenes adjuntas (vistas por DeepSeek) o no vistas (límite / proveedor sin visión)
            vision_context += f"\n{kwargs['image_note']}\n"

        return f"{meta_header}{hint_str}\n\n<contexto_chat>\n{context}\n</contexto_chat>{shortcut_section}{vision_context}\n\nMensaje actual de {username}: {trigger}"
