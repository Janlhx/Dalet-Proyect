"""Proveedor Groq (Spec-020: extraído de nlp_service.py sin cambios de lógica)."""

from services.nlp._base import *  # noqa: F401,F403
from services.nlp.groq_limits import CHAT_SHARE, estimate_tokens, groq_request_budget, keep_tail

_MIN_COMPLETION_TOKENS = 600


class GroqMixin:
    async def _generate_groq_reply(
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
        if not self.groq_api_key:
            return None

        active_room_users = kwargs.get("active_room_users", "")

        # Modelos activos en Groq según catálogo oficial
        raw_groq = (os.getenv("GROQ_MODEL") or "openai/gpt-oss-120b").strip()
        # Si tiene el nombre deprecado antiguo, auto-reemplazar a gpt-oss-120b
        if "llama-3.3-70b-versatile" in raw_groq:
            raw_groq = "openai/gpt-oss-120b"

        primary_groq = raw_groq
        groq_models_to_try = [primary_groq]
        # Catálogo vigente (GET https://api.groq.com/openai/v1/models, 2026-12-13).
        # llama-3.3-70b-versatile y llama-3.1-8b-instant ya no existen en Groq.
        catalog_candidates = (
            "openai/gpt-oss-120b",
            "openai/gpt-oss-20b",
            "qwen/qwen3.8-27b",
        )
        for alt_m in catalog_candidates:
            if alt_m not in groq_models_to_try:
                groq_models_to_try.append(alt_m)

        url = "https://api.groq.com/openai/v1/chat/completions"
        headers = {"Authorization": f"Bearer {self.groq_api_key}", "Content-Type": "application/json"}

        lang = kwargs.get("language", "en")
        groq_system = self._get_system_prompt(bot_name, lang, active_room_users, kwargs.get("system_prompt_override"))

        user_msg = self._format_user_prompt_with_context(trigger, context, username, image_description, **kwargs)
        max_tokens = kwargs.get("max_tokens") or kwargs.get("max_tokens_override") or 1500

        # Plan gratis de Groq: prompt + max_tokens no puede pasar el TPM (GROQ_TPM_LIMIT) o devuelve 413.
        budget = groq_request_budget(CHAT_SHARE)
        prompt_tokens = estimate_tokens(groq_system, user_msg)
        if prompt_tokens + max_tokens > budget:
            # 1) Menos tokens de respuesta (sin bajar de un mínimo razonable)
            max_tokens = max(min(max_tokens, _MIN_COMPLETION_TOKENS), min(max_tokens, budget - prompt_tokens))
            overflow = prompt_tokens + max_tokens - budget
            # 2) Recortar el historial del canal quedándose con lo más reciente
            if overflow > 0 and context:
                context = keep_tail(context, estimate_tokens(context) - overflow - 16)
                user_msg = self._format_user_prompt_with_context(
                    trigger, context, username, image_description, **kwargs
                )
                prompt_tokens = estimate_tokens(groq_system, user_msg)
            if prompt_tokens + max_tokens > budget:
                logger.info(
                    f"Groq omitido: petición estimada en {prompt_tokens + max_tokens} tokens "
                    f"(presupuesto {budget}); se pasa al siguiente proveedor."
                )
                return None
            logger.info(f"Groq: petición recortada a ~{prompt_tokens + max_tokens} tokens (presupuesto {budget}).")

        for model_name in groq_models_to_try:
            t0 = time.time()
            data = {
                "model": model_name,
                "messages": [{"role": "system", "content": groq_system}, {"role": "user", "content": user_msg}],
                "temperature": 0.65,
                "max_tokens": max_tokens,
            }

            try:
                logger.info(f"Llamando Groq: {model_name} (fallback={is_fallback})")
                response = await self._http_client.post(url, headers=headers, json=data, timeout=6.0)

                if response.status_code == 429:
                    logger.warning(f"Groq 429 Rate Limit en {model_name}. Circuit Breaker abierto por 60s.")
                    self._groq_cooldown_until = time.time() + 60
                    self.telemetry["groq"]["errors"] += 1
                    return None

                if response.status_code == 413:
                    # Petición demasiado grande para el TPM: mandar lo mismo a otro modelo no sirve
                    logger.warning(
                        f"Groq 413 (petición demasiado grande) en {model_name}; se pasa al siguiente proveedor."
                    )
                    self.telemetry["groq"]["errors"] += 1
                    return None

                if response.status_code == 404:
                    logger.warning(f"Groq modelo {model_name} no disponible (404). Probando alternativa...")
                    continue

                if response.status_code != 200:
                    logger.error(f"Groq error HTTP {response.status_code} ({model_name}): {response.text}")
                    continue

                result = response.json()
                raw_text = result['choices'][0]['message']['content'] or ""
                preserve_rx = bool(kwargs.get("allow_reactions") or kwargs.get("is_proactive"))
                reply_text = self._clean_reply_text(raw_text, bot_name, preserve_reaction=preserve_rx)
                latency_ms = int((time.time() - t0) * 1000)

                usage = result.get("usage", {})
                p_tokens = usage.get("prompt_tokens") or (len(user_msg) // 4)
                c_tokens = usage.get("completion_tokens") or (len(reply_text) // 4)

                self.telemetry["groq"]["requests"] += 1
                self.telemetry["groq"]["prompt_tokens"] += p_tokens
                self.telemetry["groq"]["completion_tokens"] += c_tokens
                self.telemetry["groq"]["latencies_ms"].append(latency_ms)
                if len(self.telemetry["groq"]["latencies_ms"]) > 50:
                    self.telemetry["groq"]["latencies_ms"].pop(0)

                asyncio.create_task(self._record_telemetry_delta("groq", 1, p_tokens, c_tokens, 0.0))

                self.telemetry["recent_interactions"].append(
                    {
                        "provider": "Groq",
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
                logger.warning(f"Timeout (6s) en Groq {model_name}. Intentando siguiente...")
                continue
            except Exception as e:
                logger.warning(f"Groq excepción con {model_name}: {e}. Probando siguiente...")

        self.telemetry["groq"]["errors"] += 1
        return None
