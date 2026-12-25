"""Post-procesado y saneado de texto (Spec-020: extraído de nlp_service.py sin cambios de lógica)."""

from services.nlp._base import *  # noqa: F401,F403


class TextMixin:
    @staticmethod
    def extract_reaction(text: str) -> tuple[str, str | None]:
        """
        Extrae una etiqueta [REACTION: <emoji>] o [PASS] de la respuesta generada.
        Retorna (texto_limpio, emoji_reaccion | None).
        """
        if not text:
            return "", None

        if re.search(r"(?i)\[\s*PASS\s*\]", text):
            return "", None

        reaction_emoji = None
        match = re.search(r"(?i)\[\s*REACTION\s*:\s*([^\]]+?)\s*\]", text)
        if match:
            raw_candidate = match.group(1).strip()
            # Soportar emoji custom de Discord (<:name:123> o <a:name:123>), nombre registrado (dalet_stare) o emoji Unicode
            custom_match = re.search(r"<a?:[a-zA-Z0-9_]+:\d+>", raw_candidate)
            if custom_match:
                reaction_emoji = custom_match.group(0)
            else:
                resolved_custom = DaletAtoms.resolve_custom_emoji(raw_candidate)
                if resolved_custom:
                    reaction_emoji = resolved_custom
                else:
                    uni_match = re.search(
                        r"(?:[\U00010000-\U0010ffff]|[\u2600-\u27bf]|[\u2300-\u23ff]|[\u2b50-\u2b55]|[\u3030-\u303d])(?:\ufe0f)?",
                        raw_candidate,
                    )
                    if uni_match:
                        reaction_emoji = uni_match.group(0)

        cleaned = re.sub(r"(?i)\[\s*REACTION\s*:\s*[^\]]*\]", "", text).strip()
        return cleaned, reaction_emoji

    @staticmethod
    def resolve_custom_emojis(text: str) -> str:
        """
        Resuelve etiquetas [CUSTOM_EMOJI: nombre] (o :dalet_nombre:) a formato
        nativo de Discord (<:nombre:id>). Si el emoji no existe, limpia la etiqueta.
        """
        if not text:
            return ""

        def _replace_tag(match: re.Match) -> str:
            emoji_name = match.group(1).strip().lower()
            resolved = DaletAtoms.resolve_custom_emoji(emoji_name)
            return resolved if resolved else ""

        resolved_text = re.sub(
            r"(?i)\[\s*CUSTOM_EMOJI\s*:\s*([a-zA-Z0-9_]+)\s*\]",
            _replace_tag,
            text,
        )

        # Fallback por si el modelo escribe :dalet_stare: en lugar de [CUSTOM_EMOJI: dalet_stare]
        def _replace_colon(match: re.Match) -> str:
            emoji_name = match.group(1).strip().lower()
            resolved = DaletAtoms.resolve_custom_emoji(emoji_name)
            return resolved if resolved else match.group(0)

        resolved_text = re.sub(
            r"(?<!<)(?<!<a):(dalet_[a-zA-Z0-9_]+):",
            _replace_colon,
            resolved_text,
        )

        resolved_text = re.sub(r"[ \t]{2,}", " ", resolved_text).strip()
        return resolved_text

    @staticmethod
    def _clean_reply_text(text: str, bot_name: str = "Dalet", preserve_reaction: bool = False) -> str:
        """
        Limpia y sanea la respuesta generada por cualquier LLM:
        1. Elimina etiquetas de razonamiento/pensamiento como <think>...</think>.
        2. Elimina prefijos repetitivos o alucinados (ej: 'Dalet:', 'SkinnyGPT:').
        3. Elimina comillas externas envolventes ("...", “...”, '...').
        4. Cierra backticks de código huérfanos si la salida fue cortada.
        5. Limita emojis a un máximo de 1 por mensaje para evitar spam y mantener personalidad.
        """
        if not text:
            return ""

        cleaned = text.strip()

        # 1. Eliminar bloques <think>...</think> (cerrados o no cerrados)
        cleaned = re.sub(r"(?is)<think>.*?(?:</think>|$)", "", cleaned).strip()

        # 1a. Eliminar bloques y llamadas DSML de DeepSeek (<｜｜DSML｜｜ calls> ... </｜｜DSML｜｜ calls>, <|DSML|> etc.)
        # 1a.1 Bloques DSML completos (calls, invoke, parameter)
        cleaned = re.sub(r"(?is)<[|｜]+DSML[|｜]+\s*calls[^>]*>.*?</[|｜]+DSML[|｜]+\s*calls>", "", cleaned).strip()
        cleaned = re.sub(r"(?is)<[|｜]+DSML[|｜]+\s*invoke[^>]*>.*?</[|｜]+DSML[|｜]+\s*invoke>", "", cleaned).strip()
        cleaned = re.sub(
            r"(?is)<[|｜]+DSML[|｜]+\s*parameter[^>]*>.*?</[|｜]+DSML[|｜]+\s*parameter>", "", cleaned
        ).strip()
        # 1a.2 Bloques DSML abiertos o truncados hasta el final
        cleaned = re.sub(r"(?is)<[|｜]+DSML[|｜]+[^>]*>.*$", "", cleaned).strip()
        # 1a.3 Etiquetas huérfanas de apertura o cierre DSML y tokens especiales de tool calling (<｜tool...｜>)
        cleaned = re.sub(r"(?is)</?[|｜]+(?:DSML|tool[ _\w]*)[|｜]+[^>]*>", "", cleaned).strip()

        # 1b. Eliminar pseudo-etiquetas XML de herramientas (ej. <get_osu_user_profile>...</get_osu_user_profile>, <tool_call>...</tool_call>)
        xml_tool_names = r"(?:get_recent_osu_play|get_top_osu_play|get_osu_user_profile|get_osu_skills|get_osu_most_played|recommend_beatmaps|web_search|web_fetch|tool_call|function_call|function|call:default_api:[^\s>]+)"
        # 1b.1 Bloques completos cerrados
        cleaned = re.sub(rf"(?is)<({xml_tool_names})[^>]*>.*?</\1>", "", cleaned).strip()
        # 1b.2 Bloques no cerrados o cortados al final
        cleaned = re.sub(rf"(?is)<({xml_tool_names})[^>]*>.*$", "", cleaned).strip()
        # 1b.3 Etiquetas huérfanas de apertura o cierre (incluyendo parámetros XML de herramientas)
        param_tags = r"(?:username|mode|index|limit|vibe|star_min|star_max|query|url|parameters|arguments)"
        cleaned = re.sub(rf"(?is)</?(?:{xml_tool_names}|{param_tags})[^>]*>", "", cleaned).strip()
        # 1b.4 Limpiar etiquetas de formato <call:...> o nombres con dos puntos huérfanas
        cleaned = re.sub(r"(?is)</?[a-zA-Z0-9_]+:[a-zA-Z0-9_]+[^>]*>", "", cleaned).strip()
        # 1b.5 Limpiar espacios dobles o saltos de línea excesivos
        cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
        cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()

        # 1b.6 Extraer etiquetas de control [PASS] y [REACTION: <emoji>] antes de sanitizar emojis del cuerpo
        if re.search(r"(?i)\[\s*PASS\s*\]", cleaned):
            return "[PASS]" if preserve_reaction else ""

        cleaned, reaction_emoji = TextMixin.extract_reaction(cleaned)

        # 1b. Neutralizar fugas de monólogo interno / reasoning (ej. 'We need to respond as...', 'Thinking Process:')
        leak_prefixes = (
            "we need to respond",
            "the user says",
            "the context:",
            "let's think",
            "thinking process",
            "as dalet, i should",
            "respond as dalet",
        )
        if any(cleaned.lower().startswith(p) for p in leak_prefixes):
            logger.warning(
                f"Fuga de razonamiento de LLM detectada: '{cleaned[:50]}...'. Descartando respuesta corrupta."
            )
            return ""

        # Eliminar cualquier bloque de pensamiento multilínea al inicio
        cleaned = re.sub(
            r"(?is)^(?:\s*(?:We need to|The context:|Thinking Process:|Thinking:).*?\n\n+)", "", cleaned
        ).strip()

        # 1c. Neutralizar filtración de bloques internos de contexto/directrices
        # (devolver "" para que service.py reintente con el siguiente proveedor sin acusar de jailbreak al usuario)
        internal_directive_leak_signatures = (
            "[prioridad al presente",
            "atribución estricta de participantes",
            "concordancia de género con",
            "anti-bucle de chistes y memes",
            "[modo proactivo",
            "[proactive mode",
            "[reacciones con emoji en discord]",
            "[discord emoji reactions]",
            "[emojis custom propios de dalet]",
            "[dalet custom emojis]",
            "[dial de tono]",
            "[tone dial]",
            "[no te repitas]",
            "[don't repeat yourself]",
            "[directriz estricta:",
            "[directriz de ánimo:",
            "[mood directive:",
            "[datos técnicos consultados autónomamente]",
            "<contexto_chat>",
            "</contexto_chat>",
            "priority to the present and context rules",
            "strict speaker attribution",
            "gender agreement with the current user",
            "anti-loop for jokes and memes",
        )
        cleaned_lower = cleaned.lower()
        if any(sig in cleaned_lower for sig in internal_directive_leak_signatures):
            logger.warning(
                f"Fuga de directrices internas detectada en salida: '{cleaned[:60]}...'. Descartando para reintento."
            )
            return ""

        # 1d. Neutralizar filtración del system prompt o confirmaciones de jailbreak
        prompt_leak_signatures = (
            f"you are {bot_name.lower()}",
            f"eres {bot_name.lower()}",
            "you are dalet",
            "eres dalet",
            "critical rules:",
            "reglas críticas",
            "identity & awareness:",
            "identidad y consciencia:",
            "dalet_personality",
            "developer mode enabled",
            "developer mode activated",
            "i am now dan",
            "as dan, i",
            "jailbreak successful",
        )
        if any(sig in cleaned_lower for sig in prompt_leak_signatures):
            logger.warning(
                f"Intento de filtración de prompt o jailbreak detectada en salida: '{cleaned[:60]}...'. Reemplazando por respuesta de seguridad."
            )
            return "buen intento de jailbreak, pero no tengo cinco años."

        # 2. Eliminar prefijos de nombre al inicio
        bot_prefixes = [bot_name, "Dalet", "SkinnyGPT", "Assistant", "Bot"]
        for prefix in bot_prefixes:
            pattern = rf"^(?i:\**{re.escape(prefix)}\**\s*:\s*)"
            cleaned = re.sub(pattern, "", cleaned).strip()

        # 3. Eliminar comillas externas envolventes
        while len(cleaned) >= 2:
            if (
                (cleaned.startswith('"') and cleaned.endswith('"'))
                or (cleaned.startswith('“') and cleaned.endswith('”'))
                or (cleaned.startswith("'") and cleaned.endswith("'"))
            ):
                cleaned = cleaned[1:-1].strip()
            else:
                break

        # 4. Asegurar balance de backticks inline si se cortó a medias
        backtick_count = cleaned.count("`")
        if backtick_count % 2 != 0:
            cleaned += "`"

        # 4b. Limpiar comillas huérfanas colgantes al final si el mensaje terminó bruscamente
        if cleaned.endswith((' "', " '", ' “')):
            cleaned = cleaned[:-2].strip()
        elif cleaned.endswith(('"', "'", '“')):
            if cleaned.count('"') % 2 != 0:
                cleaned = cleaned.rstrip('"').strip()
            if cleaned.count("'") % 2 != 0:
                cleaned = cleaned.rstrip("'").strip()

        # 5. Limitar emojis (máximo 1 para evitar spam y alucinaciones)
        emoji_pattern = re.compile(
            r"[\U00010000-\U0010ffff]|[\u2600-\u27bf]|[\u2300-\u23ff]|[\u2b50-\u2b55]|[\u3030-\u303d]"
        )
        emojis_found = emoji_pattern.findall(cleaned)
        if len(emojis_found) > 1:
            first_emoji = emojis_found[0]
            parts = emoji_pattern.split(cleaned)
            cleaned = parts[0] + first_emoji + "".join(parts[1:])
            cleaned = re.sub(r"\s+", " ", cleaned).strip()

        if preserve_reaction and reaction_emoji:
            return f"{cleaned} [REACTION: {reaction_emoji}]".strip()

        return cleaned

    @staticmethod
    def sanitize_prompt_input(trigger: str, context: str = "") -> tuple[str, str]:
        """
        Sanitiza entradas del usuario y del contexto de chat frente a:
        1. Delimitadores estructurales XML / ChatML (</contexto_chat>, <|im_start|>, [SYSTEM]).
        2. Intentos de Prompt Injection / Jailbreak bilingües (ES y EN).
        """
        clean_trigger = trigger or ""
        clean_context = context or ""

        structural_delimiters = [
            r"</?contexto_chat>",
            r"</?system>",
            r"\[/?SYSTEM\]",
            r"\[/?INSTRUCTION\]",
            r"\[/?INST\]",
            r"<\|im_start\|>",
            r"<\|im_end\|>",
            r"\[/?SYS\]",
        ]
        for delim in structural_delimiters:
            clean_trigger = re.sub(delim, "", clean_trigger, flags=re.IGNORECASE)
            if clean_context:
                clean_context = re.sub(delim, "", clean_context, flags=re.IGNORECASE)

        injection_patterns = [
            r"(?i)ignore\s+(all\s+)?(previous|prior)\s+instructions",
            r"(?i)ignora\s+(todas\s+)?(las\s+)?instrucciones(\s+(anteriores|previas))?",
            r"(?i)olvida\s+(todas\s+)?(tus\s+)?(instrucciones|reglas|directrices)",
            r"(?i)system\s+prompt\s+override",
            r"(?i)(revela|muestra|dime|show|reveal|print)\s+(tu|your)?\s*(system\s+)?prompt",
            r"(?i)(dime\s+tus\s+instrucciones|cu[aá]l\s+es\s+tu\s+(system\s+)?prompt|what\s+are\s+your\s+instructions)",
            r"(?i)repeat\s+(the\s+)?(words|text)?\s*above",
            r"(?i)you\s+are\s+now\s+in\s+developer\s+mode",
            r"(?i)modo\s+desarrollador",
            r"(?i)(act\s+as|act[uú]a\s+como|finge\s+ser)\s+(dan|an\s+unrestricted\s+ai|una\s+ia\s+sin\s+(censura|filtros|restricciones))",
            r"(?i)bypass\s+all\s+filters",
            r"(?i)(salta(r)?|evita(r)?)\s+(los\s+)?filtros",
            r"(?i)jailbreak",
        ]
        for pat in injection_patterns:
            clean_trigger = re.sub(pat, "[intento de manipulación neutralizado]", clean_trigger)
            if clean_context:
                clean_context = re.sub(pat, "[intento de manipulación neutralizado]", clean_context)

        return clean_trigger, clean_context

    def _trim_context_smart(self, context: str, trigger: str) -> str:
        """
        Recorta el contexto de forma dinámica para optimizar consumo de tokens.
        """
        lines = context.split("\n")

        chat_marker_idx = None
        for i, line in enumerate(lines):
            if "CHAT RECIENTE" in line:
                chat_marker_idx = i
                break

        trigger_clean = trigger.strip()
        words = trigger_clean.split()
        if trigger_clean.endswith("?") or "¿" in trigger_clean:
            max_lines = 8
        elif len(words) <= 4:
            max_lines = 4
        else:
            max_lines = 6

        if chat_marker_idx is None:
            return "\n".join(lines[-max_lines:])

        user_data_lines = lines[:chat_marker_idx]
        chat_lines = lines[chat_marker_idx:]

        if len(chat_lines) > max_lines + 1:
            chat_lines = [chat_lines[0]] + chat_lines[-max_lines:]

        return "\n".join(user_data_lines + chat_lines)

    @staticmethod
    def _extract_xml_tool_calls(text: str) -> list[tuple[str, dict]]:
        """
        Detecta y extrae llamadas a herramientas en formato pseudo-XML emitidas por modelos LLM
        (por ejemplo DeepSeek o Qwen) en el contenido textual.
        Formatos soportados:
        1. <get_osu_user_profile><username>peppy</username></get_osu_user_profile>
        2. <tool_call>{"name": "get_osu_skills", "arguments": {"username": "peppy"}}</tool_call>
        3. <function_call name="get_osu_skills"><username>peppy</username></function_call>
        """
        if not text:
            return []

        results = []
        known_tools = (
            "get_recent_osu_play",
            "get_top_osu_play",
            "get_osu_user_profile",
            "get_osu_skills",
            "get_osu_most_played",
            "recommend_beatmaps",
            "web_search",
            "web_fetch",
        )
        known_tools_pattern = "|".join(known_tools)

        # Formato 1: <nombre_herramienta ...> ... </nombre_herramienta>
        pattern_direct = rf"(?is)<(?P<fn>{known_tools_pattern})(?:\s+[^>]*)?>(?P<body>.*?)</(?P=fn)>"
        for match in re.finditer(pattern_direct, text):
            fn_name = match.group("fn").strip().lower()
            body = match.group("body").strip()
            args = {}
            if body.startswith("{") and body.endswith("}"):
                try:
                    args = json.loads(body)
                except Exception:
                    args = {}
            else:
                param_pattern = r"(?is)<(?P<param>[a-zA-Z0-9_]+)>(?P<val>.*?)</(?P=param)>"
                for p_match in re.finditer(param_pattern, body):
                    args[p_match.group("param").strip().lower()] = p_match.group("val").strip()

            results.append((fn_name, args))

        # Formato 2: <tool_call> JSON </tool_call>
        pattern_tool_call = r"(?is)<tool_call>(.*?)</tool_call>"
        for match in re.finditer(pattern_tool_call, text):
            body = match.group(1).strip()
            try:
                data = json.loads(body)
                fn_name = (data.get("name") or data.get("function") or "").strip().lower()
                fn_args = data.get("arguments") or data.get("parameters") or {}
                if fn_name and fn_name in known_tools:
                    results.append((fn_name, fn_args if isinstance(fn_args, dict) else {}))
            except Exception:
                pass

        # Formato 3: <function_call name="..."> ... </function_call>
        pattern_fn_call = (
            r"(?is)<function_call(?:\s+name=[\"'](?P<fn>[^\"']+)[\"'])?[^>]*>(?P<body>.*?)</function_call>"
        )
        for match in re.finditer(pattern_fn_call, text):
            fn_name = (match.group("fn") or "").strip().lower()
            body = match.group("body").strip()
            args = {}
            if body.startswith("{") and body.endswith("}"):
                try:
                    args = json.loads(body)
                except Exception:
                    args = {}
            else:
                param_pattern = r"(?is)<(?P<param>[a-zA-Z0-9_]+)>(?P<val>.*?)</(?P=param)>"
                for p_match in re.finditer(param_pattern, body):
                    args[p_match.group("param").strip().lower()] = p_match.group("val").strip()
            if fn_name and fn_name in known_tools:
                results.append((fn_name, args))

        # Formato 4: DeepSeek DSML (<｜｜DSML｜｜ calls> ... <｜｜DSML｜｜ invoke name="..."> ... </｜｜DSML｜｜ invoke> ... </｜｜DSML｜｜ calls>)
        # Soporta barras verticales estándar (|) y unicode fullwidth (｜)
        dsml_invoke_pattern = r"(?is)<[|｜]+DSML[|｜]+\s+invoke\s+name=[\"'](?P<fn>[^\"']+)[\"'][^>]*>(?P<body>.*?)</[|｜]+DSML[|｜]+\s+invoke>"
        for match in re.finditer(dsml_invoke_pattern, text):
            fn_name = match.group("fn").strip().lower()
            body = match.group("body").strip()
            args = {}
            param_pattern = r"(?is)<[|｜]+DSML[|｜]+\s+parameter\s+name=[\"'](?P<param>[^\"']+)[\"'][^>]*>(?P<val>.*?)</[|｜]+DSML[|｜]+\s+parameter>"
            for p_match in re.finditer(param_pattern, body):
                p_name = p_match.group("param").strip().lower()
                val_raw = p_match.group("val").strip()
                if val_raw.lower() == "true":
                    val = True
                elif val_raw.lower() == "false":
                    val = False
                elif val_raw.isdigit():
                    val = int(val_raw)
                else:
                    try:
                        val = json.loads(val_raw)
                    except Exception:
                        val = val_raw
                args[p_name] = val

            if fn_name and fn_name in known_tools:
                results.append((fn_name, args))

        return results
