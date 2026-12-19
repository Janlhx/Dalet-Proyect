"""Proveedor Google Gemini (Spec-020: extraído de nlp_service.py sin cambios de lógica)."""

from services.nlp._base import *  # noqa: F401,F403


class GeminiMixin:
    async def _generate_gemini_reply(
        self,
        trigger: str,
        context: str,
        username: str,
        bot_name: str,
        image_description: str = "",
        needs_web_search: bool = False,
        is_reactive: bool = False,
        is_fallback: bool = False,
        **kwargs,
    ):
        if not self.client:
            return None

        active_room_users = kwargs.get("active_room_users", "")
        server_emojis = kwargs.get("server_emojis", "")

        lang = kwargs.get("language", "en")
        system_prompt = self._get_system_prompt(bot_name, lang, active_room_users, kwargs.get("system_prompt_override"))
        if server_emojis:
            system_prompt += f"\nEmojis: {server_emojis}"

        prompt = self._format_user_prompt_with_context(trigger, context, username, image_description, **kwargs)

        # Cadena de modelos de Gemini
        primary_model = os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip()
        models_to_try = [primary_model]
        for fallback_m in ("gemini-3.8-flash", "gemini-2.5-flash"):
            if fallback_m not in models_to_try:
                models_to_try.append(fallback_m)

        tools = [types.Tool(google_search=types.GoogleSearch())] if needs_web_search else None
        max_tokens = kwargs.get("max_tokens") or kwargs.get("max_tokens_override") or 1500

        config = types.GenerateContentConfig(
            system_instruction=system_prompt, temperature=0.8, max_output_tokens=max_tokens, tools=tools
        )

        for model_name in models_to_try:
            t0 = time.time()
            try:
                logger.info(f"Llamando Gemini: {model_name} (fallback={is_fallback}, search={needs_web_search})")
                response = await asyncio.wait_for(
                    self.client.aio.models.generate_content(model=model_name, contents=prompt, config=config),
                    timeout=6.0,
                )

                if response and response.text:
                    latency_ms = int((time.time() - t0) * 1000)
                    preserve_rx = bool(kwargs.get("allow_reactions") or kwargs.get("is_proactive"))
                    reply_text = self._clean_reply_text(response.text, bot_name, preserve_reaction=preserve_rx)

                    usage = getattr(response, "usage_metadata", None)
                    p_tokens = getattr(usage, "prompt_token_count", None) or (len(prompt) // 4)
                    c_tokens = getattr(usage, "candidates_token_count", None) or (len(reply_text) // 4)

                    self.telemetry["gemini"]["requests"] += 1
                    self.telemetry["gemini"]["prompt_tokens"] += p_tokens
                    self.telemetry["gemini"]["completion_tokens"] += c_tokens
                    self.telemetry["gemini"]["latencies_ms"].append(latency_ms)
                    if len(self.telemetry["gemini"]["latencies_ms"]) > 50:
                        self.telemetry["gemini"]["latencies_ms"].pop(0)

                    asyncio.create_task(self._record_telemetry_delta("gemini", 1, p_tokens, c_tokens, 0.0))

                    self.telemetry["recent_interactions"].append(
                        {
                            "provider": "Gemini",
                            "model": model_name,
                            "user": username,
                            "trigger": trigger[:50] + ("..." if len(trigger) > 50 else ""),
                            **self._feed_extras(reply_text),
                            "latency_ms": latency_ms,
                            "prompt_tokens": p_tokens,
                            "completion_tokens": c_tokens,
                            "timestamp": time.strftime("%H:%M:%S"),
                        }
                    )
                    if len(self.telemetry["recent_interactions"]) > 30:
                        self.telemetry["recent_interactions"].pop(0)

                    return reply_text

            except asyncio.TimeoutError:
                logger.warning(f"Timeout (6s) en Gemini {model_name}. Intentando siguiente...")
                continue
            except Exception as e:
                logger.warning(f"Gemini {model_name} falló ({e}). Intentando siguiente modelo...")
                if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
                    logger.warning("Gemini 429 detectado. Circuit Breaker abierto por 60s.")
                    self._gemini_cooldown_until = time.time() + 60
                    self.telemetry["gemini"]["errors"] += 1
                    return None

        self.telemetry["gemini"]["errors"] += 1
        return None
