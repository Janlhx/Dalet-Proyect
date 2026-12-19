"""Salud del bot: muestreo periódico, estado de proveedores y uptime (Spec-034 fase 4: DashboardService partido en mixins)."""

import asyncio

from database.turso_client import TursoClient
from services.dashboard.common import logger
from services.health_history import health_history


class DashboardHealth:
    @classmethod
    def register_bot(cls, bot):
        """Registra la instancia activa de Discord Bot y arranca el muestreo de salud (Spec-025)."""
        cls._bot_ref = bot
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return  # sin event loop (tests): no hay muestreo en segundo plano
        if cls._sampler_task is None or cls._sampler_task.done():
            cls._sampler_task = loop.create_task(cls._sampler_loop())

    @classmethod
    async def _sampler_loop(cls, interval: int = 60):
        """Cada `interval` segundos anota el estado de cada servicio en health_history."""
        while True:
            try:
                cls.sample_health()
            except Exception as e:
                logger.debug(f"Muestreo de salud falló: {e}")
            await asyncio.sleep(interval)

    @staticmethod
    def provider_state(p: dict) -> str | None:
        """
        Traduce los campos del proveedor a un estado simple:
        up = disponible, degraded = en cooldown tras un error/429, off = sin API key, None = sin datos.
        """
        healthy = p.get("healthy")
        if healthy is None:
            return None
        if healthy:
            return "up"
        return "degraded" if (p.get("cooldown_remaining") or 0) > 0 else "off"

    @classmethod
    def sample_health(cls, now: float | None = None) -> None:
        """Toma una muestra del estado actual. Solo muestrea si el bot está registrado."""
        bot = cls._bot_ref
        if not bot:
            return
        health_history.record("discord", "up" if bot.is_ready() else "down", now)
        health_history.record("turso", "up" if TursoClient.is_available() else "degraded", now)
        nlp = getattr(bot, "nlp_service", None)
        if nlp:
            ai = nlp.get_telemetry()
            total = 0
            for key, _ in cls.PROVIDERS:
                p = ai.get(key, {})
                state = cls.provider_state(p)
                if state:
                    health_history.record(key, state, now)
                total += int(p.get("total_tokens") or 0)
            health_history.record_tokens(total, now)

    @staticmethod
    def _discord_http_snapshot() -> dict:
        try:
            from services.discord_http_stats import snapshot

            return snapshot()
        except Exception:
            return {}

    @staticmethod
    def _format_uptime(seconds: int) -> str:
        """Formatea segundos en una cadena legible d h m s."""
        d = seconds // 86400
        h = (seconds % 86400) // 3600
        m = (seconds % 3600) // 60
        s = seconds % 60
        parts = []
        if d > 0:
            parts.append(f"{d}d")
        if h > 0:
            parts.append(f"{h}h")
        if m > 0:
            parts.append(f"{m}m")
        parts.append(f"{s}s")
        return " ".join(parts)
