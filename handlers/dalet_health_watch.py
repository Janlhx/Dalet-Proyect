"""
Vigilancia sin supervisión (no es un comando, no tiene versión slash ni prefijo).

Cada 10 minutos:
1. Watchdog: si un loop de fondo de algún cog (tasks.loop) o la tarea que guarda los mensajes
   se detuvo por un error, lo reinicia y deja un ERROR en el log (que llega a la alerta, deduplicado).
2. Una vez al día, a la hora HEALTH_SUMMARY_HOUR_UTC (por defecto 12 UTC), envía al webhook de
   alertas un resumen: tiempo encendido, errores/avisos por tipo, cambios de proveedor de IA por 429,
   peticiones frenadas por el presupuesto y loops reiniciados.
Sin ALERT_WEBHOOK_URL el watchdog sigue funcionando y el resumen no se envía.
"""

import logging
import os
import time
from datetime import datetime, timezone

from discord.ext import commands, tasks

logger = logging.getLogger("dalet.health")


def _summary_hour() -> int:
    raw = (os.getenv("HEALTH_SUMMARY_HOUR_UTC") or "").strip()
    return int(raw) % 24 if raw.isdigit() else 12


def _fmt_duration(seconds: float) -> str:
    h = int(seconds // 3600)
    return f"{h // 24}d {h % 24}h" if h >= 24 else f"{h}h {int(seconds % 3600 // 60)}m"


def build_daily_summary(
    counts: dict[str, int],
    since: float,
    started_at: float,
    budget_blocks: dict[str, int],
    restarted: dict[str, int],
    guilds: int,
    now: float | None = None,
) -> tuple[str, bool]:
    """Texto del resumen y si hay algo que mirar (para el color)."""
    now = time.time() if now is None else now
    uptime = now - started_at
    lines = [f"Servidores: **{guilds}** · encendida desde hace **{_fmt_duration(uptime)}**"]
    if uptime < 24 * 3600:
        lines.append("Hubo un reinicio en las últimas 24 h (deploy o caída).")

    errors = {k: v for k, v in counts.items() if "|ERROR|" in k or "|CRITICAL|" in k}
    warnings = {k: v for k, v in counts.items() if k not in errors}
    failovers = {k: v for k, v in warnings.items() if "Circuit Breaker abierto" in k}
    rate_limits = sum(v for k, v in counts.items() if "429" in k and k not in failovers)

    lines.append("")
    lines.append(
        f"Errores: **{sum(errors.values())}** · avisos: **{sum(warnings.values())}** "
        f"(últimas {_fmt_duration(now - since)})"
    )
    for key, n in sorted(errors.items(), key=lambda kv: -kv[1])[:6]:
        name, _, msg = key.split("|", 2)
        lines.append(f"▸ {n}× `{name}` {msg[:110]}")

    if failovers:
        by_provider: dict[str, int] = {}
        for key, n in failovers.items():
            provider = key.split("|", 2)[2].split(" ", 1)[0] or "?"
            by_provider[provider] = by_provider.get(provider, 0) + n
        parts = ", ".join(f"{p} {n}" for p, n in sorted(by_provider.items(), key=lambda kv: -kv[1]))
        lines.append(f"Cambios de proveedor de IA por 429: {parts}")
    if rate_limits:
        lines.append(f"Otros 429 (Discord/osu!): {rate_limits}")
    if budget_blocks:
        parts = ", ".join(f"{k} {v}" for k, v in sorted(budget_blocks.items()))
        lines.append(f"Respuestas de IA frenadas por presupuesto: {parts}")
    if restarted:
        parts = ", ".join(f"{k} {v}" for k, v in restarted.items())
        lines.append(f"Loops reiniciados por el watchdog: {parts}")

    needs_look = bool(errors) or bool(restarted)
    if not needs_look:
        lines.append("Todo en orden.")
    return "\n".join(lines), needs_look


class HealthWatch(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._restarted: dict[str, int] = {}
        self._last_summary_day: str | None = None
        self.watch_loop.start()

    def cog_unload(self):
        self.watch_loop.cancel()

    # -- watchdog ---------------------------------------------------------------
    def _check_loops(self) -> None:
        for cog_name, cog in list(self.bot.cogs.items()):
            if cog is self:
                continue
            for attr in dir(type(cog)):
                loop = getattr(cog, attr, None)
                if not isinstance(loop, tasks.Loop):
                    continue
                if loop.is_running() or loop.is_being_cancelled():
                    continue
                name = f"{cog_name}.{attr}"
                self._restarted[name] = self._restarted.get(name, 0) + 1
                logger.error(f"[WATCHDOG] El loop {name} estaba detenido; reiniciándolo.")
                try:
                    loop.start()
                except RuntimeError:
                    pass  # ya se estaba iniciando

        repo = getattr(self.bot, "user_repo", None)
        task = getattr(repo, "_flush_task", None)
        if task is not None and task.done() and not task.cancelled():
            self._restarted["guardado de mensajes"] = self._restarted.get("guardado de mensajes", 0) + 1
            logger.error("[WATCHDOG] La tarea que guarda los mensajes se detuvo; reiniciándola.")
            repo._flush_task = None
            repo.start_flush_task(self.bot.loop)

    # -- resumen diario ---------------------------------------------------------
    def _maybe_send_summary(self) -> None:
        from services.alerts import get_handler

        handler = get_handler()
        now = datetime.now(timezone.utc)
        today = now.strftime("%Y-%m-%d")
        if handler is None or now.hour != _summary_hour() or self._last_summary_day == today:
            return
        self._last_summary_day = today
        counts, since = handler.take_counts()
        try:
            from services.ai_budget import ai_budget

            blocks = ai_budget.take_blocks()
        except Exception:
            blocks = {}
        restarted, self._restarted = self._restarted, {}
        text, needs_look = build_daily_summary(
            counts,
            since,
            handler.started_at,
            blocks,
            restarted,
            guilds=len(self.bot.guilds),
        )
        handler.notify("Resumen diario de salud", text, color=0xFEE75C if needs_look else 0x57F287)

    @tasks.loop(minutes=10)
    async def watch_loop(self):
        try:
            self._check_loops()
        except Exception as e:
            logger.error(f"[WATCHDOG] Falló la revisión de loops: {e}", exc_info=e)
        try:
            self._maybe_send_summary()
        except Exception as e:
            logger.error(f"[HEALTH] Falló el resumen diario: {e}", exc_info=e)

    @watch_loop.before_loop
    async def _before_watch(self):
        await self.bot.wait_until_ready()

    @watch_loop.error
    async def _watch_error(self, error):
        logger.error(f"[WATCHDOG] El propio watchdog falló: {error}", exc_info=error)
        if not self.watch_loop.is_running():
            self.watch_loop.restart()


async def setup(bot):
    await bot.add_cog(HealthWatch(bot))
