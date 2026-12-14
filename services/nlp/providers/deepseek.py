"""Proveedor DeepSeek (Spec-020: extraído de nlp_service.py sin cambios de lógica)."""
from services.nlp._base import *  # noqa: F401,F403


class DeepSeekMixin:
    async def _generate_deepseek_reply(
        self, trigger: str, context: str, username: str,
        bot_name: str, image_description: str = "", is_fallback: bool = False,
        is_reactive: bool = False, **kwargs
    ):
        if not self.deepseek_api_key:
            return None

        active_room_users = kwargs.get("active_room_users", "")
        caller_user_id = kwargs.get("user_id")
        model_name = (os.getenv("DEEPSEEK_MODEL") or "deepseek-flash").strip()
        url = "https://api.deepseek.com/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.deepseek_api_key}",
            "Content-Type": "application/json"
        }

        lang = kwargs.get("language", "en")
        deepseek_system = self._get_system_prompt(bot_name, lang, active_room_users, kwargs.get("system_prompt_override"))

        user_msg = self._format_user_prompt_with_context(trigger, context, username, image_description, **kwargs)
        max_tokens = kwargs.get("max_tokens") or kwargs.get("max_tokens_override") or 1500

        # Determinar si activamos herramientas de osu! y herramientas nativas de Web Search / Fetch
        use_osu_tools = False
        topic = kwargs.get("topic", "general")
        if self.osu_service and topic != "other_game" and not kwargs.get("is_proactive"):
            if kwargs.get("needs_tools"):
                use_osu_tools = True
            elif any(kw in trigger.lower() for kw in OSU_TRIGGER_KEYWORDS):
                use_osu_tools = True

        use_web_tools = bool(
            not kwargs.get("is_proactive")
            and not kwargs.get("system_prompt_override")
            and not kwargs.get("shortcut_tool_data")
            and kwargs.get("enable_web_tools", True)
        )

        active_tools = []
        if use_osu_tools:
            active_tools.extend(OSU_TOOLS)
        if use_web_tools:
            active_tools.extend(WEB_TOOLS)

        # Spec-028: con imágenes, el content del usuario es una lista de bloques (texto + image_url)
        from services.nlp.vision import build_user_content
        image_data_urls = kwargs.get("image_data_urls") or []
        messages = [
            {"role": "system", "content": deepseek_system},
            {"role": "user", "content": build_user_content(user_msg, image_data_urls)}
        ]

        data = {
            "model": model_name,
            "messages": messages,
            "temperature": 0.7,
            "max_tokens": max_tokens
        }
        if active_tools:
            data["tools"] = active_tools

        t0 = time.time()
        try:
            logger.info(
                f"Llamando DeepSeek: {model_name} (osu_tools={use_osu_tools}, web_tools={use_web_tools}, "
                f"imgs={len(image_data_urls)}, fallback={is_fallback})"
            )
            response = await self._http_client.post(url, headers=headers, json=data, timeout=10.0)

            if response.status_code == 429:
                logger.warning(f"DeepSeek 429 Rate Limit. Circuit Breaker abierto por 30s.")
                self._deepseek_cooldown_until = time.time() + 30
                self.telemetry["deepseek"]["errors"] += 1
                return None

            if response.status_code != 200:
                logger.error(f"DeepSeek error HTTP {response.status_code}: {response.text}")
                self.telemetry["deepseek"]["errors"] += 1
                return None

            result = response.json()
            choice = result['choices'][0]
            choice_msg = choice['message']
            usage = result.get("usage", {})
            p_tokens = usage.get("prompt_tokens") or (len(user_msg) // 4)
            c_tokens = usage.get("completion_tokens") or 0

            # Caso A: DeepSeek solicitó ejecutar una herramienta (Function Calling)
            if choice_msg.get("tool_calls"):
                tool_calls = choice_msg["tool_calls"]
                messages.append(choice_msg)

                for tc in tool_calls:
                    fn_name = tc.get("function", {}).get("name", "")
                    fn_args_raw = tc.get("function", {}).get("arguments", "{}")
                    try:
                        fn_args = json.loads(fn_args_raw)
                    except Exception:
                        fn_args = {}

                    if fn_name == "web_search" and isinstance(fn_args, dict):
                        fn_args.setdefault("ori_question", trigger[:128])

                    logger.info(f"DeepSeek Tool Call: '{fn_name}' con args: {fn_args}")
                    tool_output = await self._execute_osu_tool(fn_name, fn_args, user_id=caller_user_id)

                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc.get("id"),
                        "content": tool_output
                    })

                # Segunda llamada con los datos obtenidos para que redacte con su personalidad
                data_step2 = {
                    "model": model_name,
                    "messages": messages,
                    "temperature": 0.7,
                    "max_tokens": max_tokens
                }
                resp2 = await self._http_client.post(url, headers=headers, json=data_step2, timeout=10.0)
                if resp2.status_code == 200:
                    result2 = resp2.json()
                    raw_text = result2['choices'][0]['message']['content'] or ""
                    usage2 = result2.get("usage", {})
                    p_tokens += usage2.get("prompt_tokens") or 0
                    c_tokens += usage2.get("completion_tokens") or 0
                else:
                    logger.warning(f"Error en paso 2 de DeepSeek Tools: HTTP {resp2.status_code}")
                    raw_text = ""
            # Caso B: DeepSeek emitió llamadas a herramientas en formato pseudo-XML dentro de 'content'
            elif (xml_tools := self._extract_xml_tool_calls(choice_msg.get("content") or "")):
                logger.info(f"DeepSeek XML Tool Call detectado en content: {xml_tools}")
                tool_results_list = []
                for fn_name, fn_args in xml_tools:
                    if fn_name == "web_search" and isinstance(fn_args, dict):
                        fn_args.setdefault("ori_question", trigger[:128])
                    tool_out = await self._execute_osu_tool(fn_name, fn_args, user_id=caller_user_id)
                    tool_results_list.append(
                        f"Herramienta: {fn_name}\n"
                        f"Argumentos: {json.dumps(fn_args, ensure_ascii=False)}\n"
                        f"Resultado:\n{tool_out}"
                    )

                tool_context_msg = (
                    "[Herramientas del sistema ejecutadas con éxito]:\n\n"
                    + "\n\n---\n\n".join(tool_results_list)
                    + "\n\nInstrucción: Utiliza la información anterior para responder al usuario con tu personalidad habitual. "
                    "NO menciones nombres de funciones ni uses etiquetas XML en tu respuesta final."
                )

                messages.append({"role": "assistant", "content": choice_msg.get("content") or ""})
                messages.append({"role": "user", "content": tool_context_msg})

                data_step2 = {
                    "model": model_name,
                    "messages": messages,
                    "temperature": 0.7,
                    "max_tokens": max_tokens
                }
                resp2 = await self._http_client.post(url, headers=headers, json=data_step2, timeout=10.0)
                if resp2.status_code == 200:
                    result2 = resp2.json()
                    raw_text = result2['choices'][0]['message']['content'] or ""
                    usage2 = result2.get("usage", {})
                    p_tokens += usage2.get("prompt_tokens") or 0
                    c_tokens += usage2.get("completion_tokens") or 0
                else:
                    logger.warning(f"Error en paso 2 de DeepSeek XML Tools: HTTP {resp2.status_code}")
                    raw_text = ""
            else:
                raw_text = choice_msg.get("content") or ""

            preserve_rx = bool(kwargs.get("allow_reactions") or kwargs.get("is_proactive"))
            reply_text = self._clean_reply_text(raw_text, bot_name, preserve_reaction=preserve_rx)
            latency_ms = int((time.time() - t0) * 1000)

            c_tokens = c_tokens or (len(reply_text) // 4)
            cost_delta = round((p_tokens * 0.00000014) + (c_tokens * 0.00000028), 6)

            self.telemetry["deepseek"]["requests"] += 1
            self.telemetry["deepseek"]["prompt_tokens"] += p_tokens
            self.telemetry["deepseek"]["completion_tokens"] += c_tokens
            self.telemetry["deepseek"]["latencies_ms"].append(latency_ms)
            if len(self.telemetry["deepseek"]["latencies_ms"]) > 50:
                self.telemetry["deepseek"]["latencies_ms"].pop(0)

            asyncio.create_task(self._record_telemetry_delta("deepseek", 1, p_tokens, c_tokens, cost_delta))

            # Spec-025: servidor y extracto para el feed del Dashboard
            self.telemetry["recent_interactions"].append({
                "provider": "DeepSeek",
                "model": model_name,
                "user": username,
                "trigger": trigger[:50] + ("..." if len(trigger) > 50 else ""),
                **self._feed_extras(reply_text),
                "latency_ms": latency_ms,
                "prompt_tokens": p_tokens,
                "completion_tokens": c_tokens,
                "timestamp": time.strftime("%H:%M:%S")
            })
            if len(self.telemetry["recent_interactions"]) > 30:
                self.telemetry["recent_interactions"].pop(0)

            return reply_text

        except asyncio.TimeoutError:
            logger.warning(f"Timeout en DeepSeek {model_name}. Intentando siguiente proveedor...")
            self.telemetry["deepseek"]["errors"] += 1
            return None
        except Exception as e:
            logger.warning(f"DeepSeek excepción: {e}. Probando siguiente proveedor...")
            self.telemetry["deepseek"]["errors"] += 1
            return None
