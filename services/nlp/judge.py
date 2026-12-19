"""Juez corto y barato (Spec-026): preguntas de una letra para decisiones internas.

No es una respuesta de chat, así que no pasa por el prompt de personalidad de
`generate_reply`, pero sí respeta el presupuesto diario (Spec-017): comprueba
`ai_budget.check()` antes de llamar y el consumo se registra con
`_record_telemetry_delta`, igual que cualquier otra generación.
"""

from services.nlp._base import *  # noqa: F401,F403

# Groq retiró llama-3.1-8b-instant. qwen/qwen3.8-27b responde una letra limpia con max_tokens=3;
# los gpt-oss gastan esos tokens razonando y devuelven texto vacío. Configurable con GROQ_JUDGE_MODEL.
JUDGE_MODELS = {
    "groq": ("https://api.groq.com/openai/v1/chat/completions", "qwen/qwen3.8-27b"),
    "deepseek": ("https://api.deepseek.com/chat/completions", "deepseek-flash"),
}


_THINK_RE = re.compile(r"<think>.*?(</think>|$)", re.DOTALL | re.IGNORECASE)


class JudgeMixin:
    async def _cheap_completion(
        self,
        messages: list[dict],
        max_tokens: int,
        timeout: float,
        temperature: float,
        order: tuple[str, ...] = ("groq", "deepseek"),
        model_env: dict | None = None,
        no_thinking: bool = False,
    ) -> str | None:
        """Una llamada corta al proveedor barato que esté sano. Registra tokens en el presupuesto."""
        model_env = model_env or {"groq": "GROQ_JUDGE_MODEL", "deepseek": "DEEPSEEK_MODEL"}
        candidates = []
        for provider in order:
            if provider == "groq" and self._is_groq_healthy():
                candidates.append(("groq", self.groq_api_key))
            elif provider == "deepseek" and self._is_deepseek_healthy():
                candidates.append(("deepseek", self.deepseek_api_key))

        for provider, key in candidates:
            url, default_model = JUDGE_MODELS[provider]
            payload = {
                "model": (os.getenv(model_env.get(provider, "")) or default_model).strip(),
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
            if no_thinking and provider == "deepseek":
                # Spec-032: el modelo de DeepSeek puede gastar todo max_tokens razonando y devolver texto vacío
                payload["thinking"] = {"type": "disabled"}
            try:
                response = await self._http_client.post(
                    url,
                    headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                    json=payload,
                    timeout=timeout,
                )
                if response.status_code != 200:
                    logger.debug(f"Llamada corta {provider} HTTP {response.status_code}")
                    continue
                result = response.json()
                text = _THINK_RE.sub("", result["choices"][0]["message"]["content"] or "").strip()
                usage = result.get("usage", {})
                prompt_chars = sum(len(m.get("content") or "") for m in messages)
                p_tokens = usage.get("prompt_tokens") or prompt_chars // 4
                c_tokens = usage.get("completion_tokens") or max(1, len(text) // 4)
                self.telemetry[provider]["requests"] += 1
                self.telemetry[provider]["prompt_tokens"] += p_tokens
                self.telemetry[provider]["completion_tokens"] += c_tokens
                asyncio.create_task(self._record_telemetry_delta(provider, 1, p_tokens, c_tokens, 0.0))
                return text
            except Exception as e:
                logger.debug(f"Llamada corta {provider} falló: {e}")
        return None

    async def judge_short(self, prompt: str, max_tokens: int = 3, timeout: float = 3.0) -> str | None:
        """Devuelve el texto crudo del modelo más barato disponible, o None si no se pudo."""
        from services.ai_budget import ai_budget

        if ai_budget.check():
            return None
        return await self._cheap_completion(
            [{"role": "user", "content": prompt}],
            max_tokens=max_tokens,
            timeout=timeout,
            temperature=0,
        )

    async def _quick_line(
        self,
        prompt: str,
        system: str,
        max_tokens: int = 50,
        timeout: float = 4.0,
        temperature: float = 0.9,
        no_thinking: bool = False,
    ) -> str | None:
        """Spec-029: una frase corta en su voz (tarjetas de osu!, resúmenes de momentos).

        La llama `generate_reply(quick_line=True)` DESPUÉS del control de presupuesto. No pasa por
        Jev, herramientas, memoria ni el prompt grande de personalidad: solo un system corto.
        DeepSeek primero porque no gasta tokens razonando; Groq como respaldo.
        """
        messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
        return await self._cheap_completion(
            messages,
            max_tokens=max_tokens,
            timeout=timeout,
            temperature=temperature,
            order=("deepseek", "groq"),
            no_thinking=no_thinking,
        )
