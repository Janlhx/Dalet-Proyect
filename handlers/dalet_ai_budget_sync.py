"""
Spec-017: sincroniza el presupuesto de IA con la BD cada minuto (ver services/ai_budget_store.py).
Al arrancar carga el uso de hoy; si el bot se reinicia, nadie recupera su cupo gratis.
"""

import logging

from discord.ext import commands, tasks

from services.ai_budget import ai_budget
from services.ai_budget_store import AiBudgetStore

logger = logging.getLogger("dalet.handlers.ai_budget_sync")


class AiBudgetSync(commands.Cog):
    def __init__(self, bot, store: AiBudgetStore | None = None):
        self.bot = bot
        self.store = store or AiBudgetStore()
        self._loaded = False
        self._pruned_day = None

    async def cog_load(self):
        self.sync_loop.start()

    async def cog_unload(self):
        self.sync_loop.cancel()
        try:
            await self.store.flush(ai_budget)
        except Exception as e:
            logger.warning(f"No se pudo guardar el presupuesto de IA al apagar: {e}")

    async def sync_once(self):
        # Primero cargar lo guardado; hasta entonces no se guarda nada (evita contar dos veces)
        if not self._loaded:
            self._loaded = await self.store.load_today(ai_budget)
            if not self._loaded:
                return
        if self._pruned_day != ai_budget.day:
            await self.store.prune()
            self._pruned_day = ai_budget.day
        await self.store.flush(ai_budget)

    @tasks.loop(seconds=60)
    async def sync_loop(self):
        await self.sync_once()

    @sync_loop.error
    async def sync_loop_error(self, error):
        logger.error(f"Error sincronizando el presupuesto de IA: {error}", exc_info=error)
        if not self.sync_loop.is_running():
            self.sync_loop.restart()


async def setup(bot):
    await bot.add_cog(AiBudgetSync(bot))
