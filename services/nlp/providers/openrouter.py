"""Proveedor OpenRouter (Spec-020: extraído de nlp_service.py sin cambios de lógica)."""

from services.nlp._base import *  # noqa: F401,F403


class OpenRouterMixin:
    async def _generate_openrouter_reply(
        self,
        trigger: str,
        context: str,
        username: str,
        bot_name: str,
        image_description: str = "",
        is_fallback: bool = False,
        is_reactive: bool = False,
        **kwargs,
    ):
        if not self.openrouter_api_key:
            return None

        active_room_users = kwargs.get("active_room_users", "")

        primary_model = (os.getenv("OPENROUTER_MODEL") or "deepseek/deepseek-chat").strip()
        models_to_try = [primary_model]
        candidates = (
            "deepseek/deepseek-chat",
            "google/gemini-2.0-flash-001",
            "meta-llama/llama-3.3-70b-instruct",
            "qwen/qwen-2.5-72b-instruct",
            "mistralai/mistral-small-24b-instruct-2501",
        )
        for cand in candidates:
            if cand not in models_to_try:
                models_to_try.append(cand)

        url = "https://openrouter.ai/api/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.openrouter_api_key}",
            "HTTP-Referer": "https://dalet-proyect.onrender.com",
            "X-Title": "Dalet Discord Bot",
            "Content-Type": "application/json",
        }

        lang = kwargs.get("language", "en")
        system_prompt = self._get_system_prompt(bot_name, lang, active_room_users, kwargs.get("system_prompt_override"))

        user_msg = self._format_user_prompt_with_context(trigger, context, username, image_description, **kwargs)
        max_tokens = kwargs.get("max_tokens") or kwargs.get("max_tokens_override") or 1500

        for model_name in models_to_try:
            t0 = time.time()
            data = {
                "model": model_name,
                "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_msg}],
                "temperature": 0.65,
                "max_tokens": max_tokens,
            }

            try:
                logger.info(f"Llamando OpenRouter: {model_name} (fallback={is_fallback})")
                response = await self._http_client.post(url, headers=headers, json=data)

                if response.status_code == 429:
                    logger.warning(f"OpenRouter 429 Rate Limit en {model_name}. Circuit Breaker abierto por 60s.")
                    self._openrouter_cooldown_until = time.time() + 60
                    self.telemetry["openrouter"]["errors"] += 1
                    return None

                if response.status_code == 404:
                    logger.warning(f"OpenRouter modelo {model_name} no disponible (404). Probando alternativa...")
                    continue

                if response.status_code != 200:
                    logger.error(f"OpenRouter error HTTP {response.status_code} ({model_name}): {response.text}")
                    continue

                result = response.json()
                raw_text = result['choices'][0]['message']['content'] or ""
                preserve_rx = bool(kwargs.get("allow_reactions") or kwargs.get("is_proactive"))
                reply_text = self._clean_reply_text(raw_text, bot_name, preserve_reaction=preserve_rx)
                latency_ms = int((time.time() - t0) * 1000)

                usage = result.get("usage", {})
                p_tokens = usage.get("prompt_tokens") or (len(user_msg) // 4)
                c_tokens = usage.get("completion_tokens") or (len(reply_text) // 4)

                self.telemetry["openrouter"]["requests"] += 1
                self.telemetry["openrouter"]["prompt_tokens"] += p_tokens
                self.telemetry["openrouter"]["completion_tokens"] += c_tokens
                self.telemetry["openrouter"]["latencies_ms"].append(latency_ms)
                if len(self.telemetry["openrouter"]["latencies_ms"]) > 50:
                    self.telemetry["openrouter"]["latencies_ms"].pop(0)

                asyncio.create_task(self._record_telemetry_delta("openrouter", 1, p_tokens, c_tokens, 0.0))

                self.telemetry["recent_interactions"].append(
                    {
                        "provider": "OpenRouter",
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

            except Exception as e:
                logger.warning(f"OpenRouter excepción con {model_name}: {e}. Probando siguiente...")

        self.telemetry["openrouter"]["errors"] += 1
        return None
