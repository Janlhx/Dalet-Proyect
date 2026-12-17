"""
Contadores de actividad social por usuario y servidor (d.stats / /stats) en Turso.

Por qué así:
- Antes d.stats contaba filas de la tabla Messages del SQLite local, que Render borra en
  cada deploy (y que además se purga a los 30 días), así que los números volvían a cero.
- Ahora se guardan tres contadores por (servidor, usuario): mensajes, letras y días activos.
- No se escribe en cada mensaje: el UserRepository ya junta los mensajes y los vuelca cada
  60 s; en ese mismo volcado se suman aquí y se guardan con UN solo UPSERT de varias filas
  (una petición a Turso por minuto como mucho, y solo si alguien habló).
- El UPSERT SUMA (`Messages = Messages + excluded.Messages`) para no pisar totales.
- Si Turso falla, lo pendiente se conserva y se reintenta en el siguiente volcado.
- Los mensajes ya pasan por privacy.can_store() antes de entrar al buffer, y
  PrivacyService.forget_user() borra estas filas.
"""

import logging
from datetime import datetime, timezone

from database.repositories.base_repository import BaseRepository

logger = logging.getLogger("dalet.services.user_activity_store")

# Tope de filas por sentencia, para no armar un SQL gigante si se acumuló mucho.
MAX_ROWS_PER_UPSERT = 200


def _db_available() -> bool:
    from database.turso_client import TursoClient

    return TursoClient.is_available()


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


class UserActivityStore(BaseRepository):
    def __init__(self, is_available=_db_available):
        self._is_available = is_available
        self._schema_ready = False
        # (server_id, user_id) -> [mensajes, letras, último día visto]
        self._pending: dict[tuple[int, int], list] = {}

    async def ensure_schema(self) -> bool:
        if self._schema_ready:
            return True
        res = await self.execute(
            "CREATE TABLE IF NOT EXISTS UserActivity ("
            "ServerID INTEGER NOT NULL, UserID INTEGER NOT NULL, "
            "Messages INTEGER NOT NULL DEFAULT 0, Chars INTEGER NOT NULL DEFAULT 0, "
            "DaysActive INTEGER NOT NULL DEFAULT 0, LastDay TEXT, "
            "PRIMARY KEY (ServerID, UserID))"
        )
        self._schema_ready = res is not None
        return self._schema_ready

    def record(self, logs, day: str | None = None) -> None:
        """Suma en memoria los mensajes recién volcados (tuplas del buffer de UserRepository)."""
        day = day or _today()
        for log in logs:
            user_id, server_id, content = log[0], log[2], log[6]
            if server_id is None:
                continue
            entry = self._pending.setdefault((int(server_id), int(user_id)), [0, 0, day])
            entry[0] += 1
            entry[1] += len(content or "")
            entry[2] = day

    def pending_for(self, user_id: int, server_id: int) -> tuple[int, int]:
        entry = self._pending.get((int(server_id), int(user_id)))
        return (entry[0], entry[1]) if entry else (0, 0)

    def forget(self, user_id: int) -> None:
        for key in [k for k in self._pending if k[1] == int(user_id)]:
            self._pending.pop(key, None)

    async def flush(self) -> int:
        """Guarda lo pendiente en Turso. Devuelve cuántas filas se guardaron."""
        if not self._pending:
            return 0
        if not self._is_available() or not await self.ensure_schema():
            return 0
        items = list(self._pending.items())[:MAX_ROWS_PER_UPSERT]
        placeholders = ", ".join(["(?, ?, ?, ?, 1, ?)"] * len(items))
        args = []
        for (server_id, user_id), (msgs, chars, day) in items:
            args.extend([server_id, user_id, msgs, chars, day])
        res = await self.execute(
            "INSERT INTO UserActivity (ServerID, UserID, Messages, Chars, DaysActive, LastDay) "
            f"VALUES {placeholders} "
            "ON CONFLICT(ServerID, UserID) DO UPDATE SET "
            "Messages = Messages + excluded.Messages, "
            "Chars = Chars + excluded.Chars, "
            "DaysActive = DaysActive + CASE WHEN LastDay = excluded.LastDay THEN 0 ELSE 1 END, "
            "LastDay = excluded.LastDay",
            *args,
        )
        if res is None:
            return 0
        for key, _ in items:
            self._pending.pop(key, None)
        return len(items)

    async def get_stats(self, user_id: int, server_id: int) -> dict | None:
        """Totales guardados + lo que aún no se volcó. None si Turso no está disponible."""
        if not self._is_available() or not await self.ensure_schema():
            return None
        row = await self.fetch_one(
            "SELECT Messages, Chars, DaysActive, LastDay FROM UserActivity WHERE ServerID = ? AND UserID = ?",
            int(server_id),
            int(user_id),
        )
        msgs, chars, days, last_day = (row[0], row[1], row[2], row[3]) if row else (0, 0, 0, None)
        p_msgs, p_chars = self.pending_for(user_id, server_id)
        if p_msgs and last_day != _today():
            days += 1
        msgs += p_msgs
        chars += p_chars
        return {
            "total_messages": msgs,
            "days_active": days,
            "avg_len": round(chars / msgs, 1) if msgs else 0.0,
        }
