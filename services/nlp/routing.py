"""Salud de proveedores, clasificación Jev y selección de proveedor (Spec-020: extraído de nlp_service.py sin cambios de lógica)."""
from services.nlp._base import *  # noqa: F401,F403


class RoutingMixin:
    def _is_deepseek_healthy(self) -> bool:
        return bool(self.deepseek_api_key and time.time() >= self._deepseek_cooldown_until)

    def _is_gemini_healthy(self) -> bool:
        return bool(self.client and time.time() >= self._gemini_cooldown_until)

    def _is_groq_healthy(self) -> bool:
        return bool(self.groq_api_key and time.time() >= self._groq_cooldown_until)

    def _is_openrouter_healthy(self) -> bool:
        return bool(self.openrouter_api_key and time.time() >= self._openrouter_cooldown_until)

    async def _classify_with_jev(self, text: str) -> dict:
        """
        Clasifica la intención del mensaje usando TypeSafe Jev (System One).

        Jev procesa todas las preguntas sobre el mismo estado en una única llamada HTTP,
        por lo que ampliar de 2 a 5 preguntas no incrementa la latencia de forma apreciable.

        Returns:
            dict con las claves (todos tienen valores por defecto seguros ante fallos):
                is_opinion      (float 0‒1)  — ¿pide opinión de sus stats propios?
                topic           (str)         — categoría principal del mensaje
                direct_osu_action (str)       — acción osu! directa reconocida sin ambigüedad
                user_mood       (str)         — registro emocional del mensaje
                player_scope    (str)         — ¿habla de sí mismo o de otro jugador?
        """
        if not self.typesafe_api_key or not AsyncTypeSafeClient:
            return {}

        try:
            async with AsyncTypeSafeClient(api_key=self.typesafe_api_key) as client:
                res = await asyncio.wait_for(
                    client.system_one(
                        state={"message": text},
                        questions={
                            # ¿El usuario pide que Dalet opine sobre sus propias stats o jugadas?
                            "is_opinion": Noul(
                                instructions="Is the user asking for an opinion, rating, review, or critique of their own gameplay, profile, skills, or stats?"
                            ),
                            # Categoría principal del mensaje; incluye beatmap_request como nueva opción.
                            "topic": Choice(
                                instructions="What is the primary category of this message?",
                                criteria={
                                    "osu":             "Specifically about osu! rhythm game, beatmaps, or a player's osu stats",
                                    "other_game":      "About other video games such as Valorant, CS2, League of Legends, Apex, fighting games, etc.",
                                    "comparison":      "Asking to compare options, choose a favorite, or pick between alternatives",
                                    "beatmap_request": "Asking for beatmap recommendations by style, difficulty, or 'vibe' (e.g. 'recommend me a warmup map', 'algo para streams')",
                                    "general":         "General conversation, jokes, memes, code, or other topics not listed above",
                                }
                            ),
                            # Acción osu! directa e inequívoca: el usuario solo quiere ver datos, no commentary.
                            # "none" cubre cualquier ambigüedad o petición de opinión con los datos.
                            "direct_osu_action": Choice(
                                instructions="If the user is unambiguously asking to retrieve a specific osu! data view for themselves (not asking for opinion or analysis), which one?",
                                criteria={
                                    "recent_play": "Show my most recent play or last score (e.g. 'mi última jugada', 'rs', 'recent')",
                                    "top_plays":   "Show my top plays or best scores (e.g. 'mi top', 'mis mejores jugadas', 'top plays')",
                                    "skills":      "Show my skill breakdown or radar (e.g. 'mis skills', 'mi radar de habilidades')",
                                    "profile":     "Show my profile stats: rank, pp, accuracy (e.g. 'mi perfil', 'mis stats globales', 'mi rank')",
                                    "most_played": "Show my most played beatmaps or retry counts (e.g. 'mis más jugados', 'most played', 'mapas que más juego')",
                                    "none":        "No direct data retrieval request, or the user is asking for commentary/opinion, or about another player",
                                }
                            ),
                            # Registro emocional del mensaje para adaptar el tono de la respuesta.
                            "user_mood": Choice(
                                instructions="What is the emotional register or social dynamic of this message toward the bot?",
                                criteria={
                                    "banter":     "Teasing, challenging, provoking, or playfully trash-talking the bot",
                                    "frustrated": "Tilted, venting, or expressing frustration about gameplay failures or bad luck",
                                    "serious":    "Asking for genuine technical advice, help, or a concrete recommendation",
                                    "casual":     "Regular conversation, greetings, jokes, or neutral questions",
                                }
                            ),
                            # Resolución de target player antes de llegar al LLM.
                            "player_scope": Choice(
                                instructions="Whose osu! data or gameplay is the user asking about?",
                                criteria={
                                    "self":  "The user is asking about themselves ('my top', 'how do I play', 'mis skills', 'yo', 'mi')",
                                    "other": "The user is asking about a specific named player (e.g. 'WhiteCat', 'mrekk', 'el perfil de X')",
                                    "none":  "The message is not about any specific player's data",
                                }
                            ),
                        }
                    ),
                    timeout=2.5
                )
                is_opinion_val    = getattr(res.answers.get("is_opinion"),          "noul",   0.0)
                topic_val         = getattr(res.answers.get("topic"),               "choice", "general")
                direct_action_val = getattr(res.answers.get("direct_osu_action"),   "choice", "none")
                user_mood_val     = getattr(res.answers.get("user_mood"),           "choice", "casual")
                player_scope_val  = getattr(res.answers.get("player_scope"),        "choice", "none")

                logger.debug(
                    f"TypeSafe Jev: is_opinion={is_opinion_val:.2f}, topic={topic_val}, "
                    f"action={direct_action_val}, mood={user_mood_val}, scope={player_scope_val}"
                )
                return {
                    "is_opinion":        is_opinion_val,
                    "topic":             topic_val,
                    "direct_osu_action": direct_action_val,
                    "user_mood":         user_mood_val,
                    "player_scope":      player_scope_val,
                }
        except Exception as e:
            logger.debug(f"TypeSafe Jev classification omitted or failed: {e}")
            return {}

    async def _shortcut_osu_reply(
        self,
        action: str,
        osu_username: str,
        discord_username: str,
        user_id: int | None,
        bot_name: str,
        language: str,
        context: str,
        trigger: str,
    ) -> str | None:
        """
        Shortcut path: ejecuta la herramienta osu! indicada y genera una respuesta LLM
        focalizada, evitando el flujo de function calling de 2 pasos (LLM → tool → LLM).

        Se activa cuando Jev detecta una acción directa inequívoca (recent_play, top_plays,
        skills, profile) para el usuario vinculado. El ahorro proviene de:
          · Saltar la primera llamada LLM completa (la que decide qué tool invocar).
          · Usar max_tokens reducido (300 vs 750) al necesitar solo el veredicto, no narrativa.

        El LLM sigue generando la respuesta con su personalidad completa; nada está hardcodeado.

        Returns:
            Texto generado si todo el flujo tuvo éxito, None si algún paso falla.
            En caso de None el caller continúa al provider chain normal como fallback.
        """
        tool_name = ACTION_TO_TOOL_MAP.get(action)
        if not tool_name:
            logger.debug(f"Shortcut: acción '{action}' no tiene herramienta mapeada.")
            return None

        try:
            tool_result = await self._execute_osu_tool(
                tool_name, {"username": osu_username}, user_id=user_id
            )
        except Exception as e:
            logger.warning(f"Shortcut osu! ({action}): falló '{tool_name}': {e}")
            return None

        # Construir kwargs para la generación focalizada.
        # Se pasa shortcut_tool_data para que _format_user_prompt_with_context lo inyecte
        # después del contexto conversacional y antes del mensaje del usuario.
        shortcut_kwargs: dict = {
            "linked_osu_username": osu_username,
            "topic":               "osu",
            "is_opinion_req":      False,
            "needs_tools":         False,        # Tools ya ejecutadas; no activar function calling
            "max_tokens_override": 300,          # Veredicto breve; no narrativa conversacional
            "shortcut_tool_data":  tool_result,  # Inyectado en user_msg por _format_user_prompt_with_context
            "language":            language,
            "user_id":             user_id,
            "user_mood":           "casual",
            "player_scope":        "self",
        }

        logger.info(
            f"Shortcut osu! activado: action={action}, tool={tool_name}, user={discord_username}"
        )
        return await self._generate_deepseek_reply(
            trigger=trigger,
            context=context,
            username=discord_username,
            bot_name=bot_name,
            image_description="",
            is_fallback=False,
            is_reactive=True,
            **shortcut_kwargs,
        )

    def _select_provider(self, has_images: bool, needs_web_search: bool, trigger: str, needs_tools: bool = False) -> str:
        """
        Determina dinámicamente qué proveedor usar según intención, salud y balanceo.
        Jerarquía v4.0:
        1. Imágenes (Visión) -> Gemini Flash
        2. Herramientas osu! o Búsqueda Web nativa (/v1/tools/search & /v1/tools/fetch) -> DeepSeek
        3. Modo forzado por env (si se especifica)
        4. Modo "auto" -> DeepSeek como motor primario dominante.
           Fallbacks: Groq (ultra rápido), Gemini, OpenRouter.
        """
        deepseek_ok = self._is_deepseek_healthy()
        gemini_ok = self._is_gemini_healthy()
        groq_ok = self._is_groq_healthy()
        openrouter_ok = self._is_openrouter_healthy()

        # Si el mensaje contiene imágenes adjuntas -> Gemini Vision es prioritario
        if has_images:
            if gemini_ok:
                return "gemini"
            elif deepseek_ok:
                return "deepseek"
            elif openrouter_ok:
                return "openrouter"
            elif groq_ok:
                return "groq"

        # Si requiere herramientas (osu! o Web Search/Fetch nativo de DeepSeek) -> DeepSeek prioritario
        if (needs_tools or needs_web_search) and deepseek_ok:
            return "deepseek"
        elif needs_web_search and gemini_ok:
            return "gemini"

        # Modo estricto o forzado por env
        if self.routing_mode == "deepseek" and deepseek_ok:
            return "deepseek"
        elif self.routing_mode == "groq" and groq_ok:
            return "groq"
        elif self.routing_mode == "openrouter" and openrouter_ok:
            return "openrouter"
        elif self.routing_mode == "gemini" and gemini_ok:
            return "gemini"

        # Modo "auto" / default: DeepSeek como motor primario dominante
        if deepseek_ok:
            return "deepseek"

        # Fallbacks si DeepSeek está momentáneamente en cooldown
        if groq_ok:
            return "groq"
        if gemini_ok:
            return "gemini"
        if openrouter_ok:
            return "openrouter"

        # Último recurso si todos están en cooldown pero hay claves
        if self.deepseek_api_key: return "deepseek"
        if self.groq_api_key: return "groq"
        if self.client: return "gemini"
        return "openrouter"
