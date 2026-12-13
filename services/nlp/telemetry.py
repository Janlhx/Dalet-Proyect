"""Telemetría de tokens/costos por proveedor (Spec-020: extraído de nlp_service.py sin cambios de lógica)."""
from services.nlp._base import *  # noqa: F401,F403


class TelemetryMixin:
    def _load_file_telemetry(self):
        """Carga métricas acumuladas desde data/ai_telemetry.json si existe."""
        if os.path.exists(TELEMETRY_BACKUP_PATH):
            try:
                with open(TELEMETRY_BACKUP_PATH, "r", encoding="utf-8") as f:
                    saved = json.load(f)
                    for prov in ("deepseek", "gemini", "groq", "openrouter"):
                        if prov in saved:
                            self.telemetry[prov]["requests"] = int(saved[prov].get("requests", 0))
                            self.telemetry[prov]["prompt_tokens"] = int(saved[prov].get("prompt_tokens", 0))
                            self.telemetry[prov]["completion_tokens"] = int(saved[prov].get("completion_tokens", 0))
                            self.telemetry[prov]["errors"] = int(saved[prov].get("errors", 0))
                logger.info(f"Telemetría cargada desde {TELEMETRY_BACKUP_PATH}")
            except Exception as e:
                logger.warning(f"No se pudo cargar telemetría desde JSON: {e}")

    def _save_telemetry_file(self):
        """Guarda un snapshot de los totales acumulados en data/ai_telemetry.json."""
        try:
            os.makedirs(os.path.dirname(TELEMETRY_BACKUP_PATH), exist_ok=True)
            dump_data = {
                prov: {
                    "requests": self.telemetry[prov]["requests"],
                    "prompt_tokens": self.telemetry[prov]["prompt_tokens"],
                    "completion_tokens": self.telemetry[prov]["completion_tokens"],
                    "errors": self.telemetry[prov]["errors"]
                }
                for prov in ("deepseek", "gemini", "groq", "openrouter")
            }
            with open(TELEMETRY_BACKUP_PATH, "w", encoding="utf-8") as f:
                json.dump(dump_data, f, indent=2)
        except Exception as e:
            logger.warning(f"Error guardando backup de telemetría: {e}")

    async def _sync_persisted_telemetry(self):
        """Sincroniza totales con SQLite y actualiza la copia JSON local."""
        try:
            db_totals = await SQLiteManager.get_ai_telemetry_totals()
            updated = False
            for prov, vals in db_totals.items():
                if prov in self.telemetry:
                    cur_r = self.telemetry[prov]["requests"]
                    cur_p = self.telemetry[prov]["prompt_tokens"]
                    cur_c = self.telemetry[prov]["completion_tokens"]

                    db_r = vals.get("requests", 0)
                    db_p = vals.get("prompt_tokens", 0)
                    db_c = vals.get("completion_tokens", 0)

                    if db_r > cur_r or db_p > cur_p or db_c > cur_c:
                        self.telemetry[prov]["requests"] = max(cur_r, db_r)
                        self.telemetry[prov]["prompt_tokens"] = max(cur_p, db_p)
                        self.telemetry[prov]["completion_tokens"] = max(cur_c, db_c)
                        updated = True
                    elif cur_r > db_r or cur_p > db_p or cur_c > db_c:
                        cost = (cur_p * 0.00000014) + (cur_c * 0.00000028) if prov == "deepseek" else 0.0
                        await SQLiteManager.update_ai_telemetry_delta(
                            prov,
                            cur_r - db_r,
                            cur_p - db_p,
                            cur_c - db_c,
                            cost
                        )

            self._db_synced = True
            if updated:
                self._save_telemetry_file()
                logger.info("Telemetría acumulada sincronizada exitosamente con SQLite.")
        except Exception as e:
            logger.warning(f"No se pudo sincronizar telemetría con SQLite: {e}")

    async def _record_telemetry_delta(
        self, provider: str, requests: int, prompt_tokens: int, completion_tokens: int, cost_usd: float = 0.0
    ):
        """Guarda el delta en SQLite y actualiza el archivo JSON en background."""
        try:
            # Spec-017: atribuir el consumo al servidor/usuario del contexto actual
            from services.ai_budget import ai_budget
            ai_budget.record(int(prompt_tokens or 0) + int(completion_tokens or 0))
        except Exception as e:
            logger.debug(f"No se pudo registrar presupuesto de IA: {e}")
        try:
            self._save_telemetry_file()
            await SQLiteManager.update_ai_telemetry_delta(
                provider, requests, prompt_tokens, completion_tokens, cost_usd
            )
        except Exception as e:
            logger.error(f"Error registrando delta de telemetría para {provider}: {e}")

    def _feed_extras(self, reply_text) -> dict:
        """Spec-025: servidor y extracto de la respuesta para el feed del Dashboard."""
        try:
            from services.ai_budget import get_ai_scope
            sid = get_ai_scope().server_id
        except Exception:
            sid = None
        preview = " ".join((reply_text or "").split())
        return {"server_id": str(sid) if sid else None,
                "reply": preview[:140] + ("..." if len(preview) > 140 else "")}

    def get_telemetry(self) -> dict:
        """Devuelve un snapshot de telemetría de IA listo para el Dashboard con costo y ratios."""
        if not self._db_synced:
            try:
                loop = asyncio.get_running_loop()
                loop.create_task(self._sync_persisted_telemetry())
            except RuntimeError:
                pass

        now = time.time()
        deepseek_lat = self.telemetry["deepseek"]["latencies_ms"]
        gemini_lat = self.telemetry["gemini"]["latencies_ms"]
        groq_lat = self.telemetry["groq"]["latencies_ms"]
        openrouter_lat = self.telemetry["openrouter"]["latencies_ms"]

        avg_deepseek = round(sum(deepseek_lat[-20:]) / len(deepseek_lat[-20:])) if deepseek_lat else 0
        avg_gemini = round(sum(gemini_lat[-20:]) / len(gemini_lat[-20:])) if gemini_lat else 0
        avg_groq = round(sum(groq_lat[-20:]) / len(groq_lat[-20:])) if groq_lat else 0
        avg_openrouter = round(sum(openrouter_lat[-20:]) / len(openrouter_lat[-20:])) if openrouter_lat else 0

        # Cálculo de costo acumulado DeepSeek ($0.15/1M prompt, $0.60/1M completion para V4.1-Flash)
        ds_p = self.telemetry["deepseek"]["prompt_tokens"]
        ds_c = self.telemetry["deepseek"]["completion_tokens"]
        deepseek_cost = round((ds_p * 0.00000015) + (ds_c * 0.00000060), 6)

        total_prompt = (
            self.telemetry["deepseek"]["prompt_tokens"]
            + self.telemetry["gemini"]["prompt_tokens"]
            + self.telemetry["groq"]["prompt_tokens"]
            + self.telemetry["openrouter"]["prompt_tokens"]
        )
        total_completion = (
            self.telemetry["deepseek"]["completion_tokens"]
            + self.telemetry["gemini"]["completion_tokens"]
            + self.telemetry["groq"]["completion_tokens"]
            + self.telemetry["openrouter"]["completion_tokens"]
        )
        ratio_eff = round(total_prompt / max(1, total_completion), 1)

        raw_credit = os.getenv("DEEPSEEK_CREDIT_BALANCE", "").strip()
        credit_balance = float(raw_credit) if raw_credit else None

        return {
            "routing_mode": self.routing_mode,
            "uptime_seconds": int(now - self.telemetry["start_time"]),
            "estimated_cost_usd": deepseek_cost,
            "credit_balance": credit_balance,
            "prompt_ratio": ratio_eff,
            "deepseek": {
                "model": (os.getenv("DEEPSEEK_MODEL") or "deepseek-flash").strip(),
                "healthy": self._is_deepseek_healthy(),
                "cooldown_remaining": max(0, int(self._deepseek_cooldown_until - now)),
                "requests": self.telemetry["deepseek"]["requests"],
                "prompt_tokens": ds_p,
                "completion_tokens": ds_c,
                "total_tokens": ds_p + ds_c,
                "avg_latency_ms": avg_deepseek,
                "cost_usd": deepseek_cost,
                "errors": self.telemetry["deepseek"]["errors"]
            },
            "gemini": {
                "model": os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip(),
                "healthy": self._is_gemini_healthy(),
                "cooldown_remaining": max(0, int(self._gemini_cooldown_until - now)),
                "requests": self.telemetry["gemini"]["requests"],
                "prompt_tokens": self.telemetry["gemini"]["prompt_tokens"],
                "completion_tokens": self.telemetry["gemini"]["completion_tokens"],
                "total_tokens": self.telemetry["gemini"]["prompt_tokens"] + self.telemetry["gemini"]["completion_tokens"],
                "avg_latency_ms": avg_gemini,
                "errors": self.telemetry["gemini"]["errors"]
            },
            "groq": {
                "model": (os.getenv("GROQ_MODEL") or "openai/gpt-oss-120b").strip(),
                "fallback_model": (os.getenv("GROQ_MODEL_FALLBACK") or "llama-3.1-8b-instant").strip(),
                "healthy": self._is_groq_healthy(),
                "cooldown_remaining": max(0, int(self._groq_cooldown_until - now)),
                "requests": self.telemetry["groq"]["requests"],
                "prompt_tokens": self.telemetry["groq"]["prompt_tokens"],
                "completion_tokens": self.telemetry["groq"]["completion_tokens"],
                "total_tokens": self.telemetry["groq"]["prompt_tokens"] + self.telemetry["groq"]["completion_tokens"],
                "avg_latency_ms": avg_groq,
                "errors": self.telemetry["groq"]["errors"]
            },
            "openrouter": {
                "model": (os.getenv("OPENROUTER_MODEL") or "openrouter/free").strip(),
                "healthy": self._is_openrouter_healthy(),
                "cooldown_remaining": max(0, int(self._openrouter_cooldown_until - now)),
                "requests": self.telemetry["openrouter"]["requests"],
                "prompt_tokens": self.telemetry["openrouter"]["prompt_tokens"],
                "completion_tokens": self.telemetry["openrouter"]["completion_tokens"],
                "total_tokens": self.telemetry["openrouter"]["prompt_tokens"] + self.telemetry["openrouter"]["completion_tokens"],
                "avg_latency_ms": avg_openrouter,
                "errors": self.telemetry["openrouter"]["errors"]
            },
            "recent_interactions": self.telemetry["recent_interactions"][-20:]
        }
