"""
Persistencia del presupuesto de IA (Spec-017): los contadores del día sobreviven reinicios y deploys.

Por qué así:
- Las comprobaciones (`ai_budget.check`) siguen siendo en memoria, sin tocar la BD en cada mensaje.
- Cada minuto se guarda solo lo que cambió (`drain_pending`) con un UPSERT que SUMA
  (`Tokens = Tokens + excluded.Tokens`), así nunca se pisa un total con otro.
- Al arrancar se cargan los totales de hoy ANTES del primer guardado, para no contar dos veces.
- Se usa Turso (no el SQLite local) porque el disco de Render se borra en cada deploy.
- Si la BD falla, lo pendiente se conserva y se reintenta al minuto siguiente.
"""
import logging
from datetime import datetime, timedelta, timezone

from database.repositories.base_repository import BaseRepository

logger = logging.getLogger("dalet.services.ai_budget_store")

KEEP_DAYS = 30


def _db_available() -> bool:
    from database.turso_client import TursoClient
    return TursoClient.is_available()


class AiBudgetStore(BaseRepository):
    def __init__(self, is_available=_db_available):
        self._is_available = is_available
        self._schema_ready = False

    async def ensure_schema(self) -> bool:
        if self._schema_ready:
            return True
        res = await self.execute(
            "CREATE TABLE IF NOT EXISTS AiUsageDaily ("
            "Day TEXT NOT NULL, Kind TEXT NOT NULL, EntityID INTEGER NOT NULL, "
            "Tokens INTEGER NOT NULL DEFAULT 0, Requests INTEGER NOT NULL DEFAULT 0, "
            "PRIMARY KEY (Day, Kind, EntityID))"
        )
        self._schema_ready = res is not None
        return self._schema_ready

    async def load_today(self, budget) -> bool:
        """Carga los totales guardados de hoy en memoria. Devuelve False si la BD no respondió."""
        if not self._is_available() or not await self.ensure_schema():
            return False
        day = budget.day
        rows = await self.fetch_all(
            "SELECT Kind, EntityID, Tokens, Requests FROM AiUsageDaily WHERE Day = ?", day
        )
        budget.load(day, rows)
        logger.info(f"Presupuesto de IA: cargadas {len(rows)} filas de uso de hoy ({day}).")
        return True

    async def flush(self, budget) -> int:
        """Guarda el uso pendiente. Devuelve cuántas filas se guardaron."""
        rows = budget.drain_pending()
        if not rows:
            return 0
        if not self._is_available() or not await self.ensure_schema():
            budget.restore_pending(rows)
            return 0
        failed = []
        for row in rows:
            res = await self.execute(
                "INSERT INTO AiUsageDaily (Day, Kind, EntityID, Tokens, Requests) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(Day, Kind, EntityID) DO UPDATE SET "
                "Tokens = Tokens + excluded.Tokens, Requests = Requests + excluded.Requests",
                *row,
            )
            if res is None:
                failed.append(row)
        if failed:
            budget.restore_pending(failed)
        return len(rows) - len(failed)

    async def prune(self, keep_days: int = KEEP_DAYS) -> None:
        """Borra el historial de más de `keep_days` días."""
        if not self._is_available():
            return
        cutoff = (datetime.now(timezone.utc) - timedelta(days=keep_days)).strftime("%Y-%m-%d")
        await self.execute("DELETE FROM AiUsageDaily WHERE Day < ?", cutoff)
