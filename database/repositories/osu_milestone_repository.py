"""Spec-029: hitos de osu! que Dalet recuerda (tabla OsuMilestones en Turso).

Por qué una tabla propia y no UserMemories (L1): L1 tiene tope de 20 átomos y DeepSeek la
consolida en L3; los hitos empujarían recuerdos personales o se reescribirían en resúmenes vagos.
Aquí se guardan números exactos, con su propio tope, y Spec-030 los puede leer por servidor.

Reglas al insertar (`add`):
- dedupe por (UserID, Kind, ScoreID) para los hitos de jugadas;
- como mucho un hito por tipo, usuario y día (UTC);
- como mucho 30 filas por usuario y nada de más de 60 días.
"""

import logging
from datetime import datetime, timezone

from database.repositories.base_repository import BaseRepository

logger = logging.getLogger("dalet.repository.osu_milestones")

KINDS = ("top_play", "pp_record", "rank_jump", "pp_mark", "near_miss", "achievement")  # achievement: Spec-032
MAX_PER_USER = 30
KEEP_DAYS = 60

_COLUMNS = "MilestoneID, UserID, ServerID, Mode, Kind, Value, Detail, ScoreID, CreatedAt, SurfacedAt"
_KEYS = ("id", "user_id", "server_id", "mode", "kind", "value", "detail", "score_id", "created_at", "surfaced_at")


def _row_to_dict(row) -> dict:
    return {k: row[i] for i, k in enumerate(_KEYS)}


class OsuMilestoneRepository(BaseRepository):
    def __init__(self):
        self._schema_ready = False

    async def ensure_schema(self) -> bool:
        if self._schema_ready:
            return True
        res = await self.execute(
            "CREATE TABLE IF NOT EXISTS OsuMilestones ("
            "MilestoneID INTEGER PRIMARY KEY AUTOINCREMENT, UserID INTEGER NOT NULL, ServerID INTEGER, "
            "Mode TEXT NOT NULL, Kind TEXT NOT NULL, Value REAL, Detail TEXT NOT NULL, ScoreID INTEGER, "
            "CreatedAt TEXT DEFAULT CURRENT_TIMESTAMP, SurfacedAt TEXT)"
        )
        if res is None:
            return False
        await self.execute("CREATE INDEX IF NOT EXISTS idx_osumilestones_user ON OsuMilestones(UserID, CreatedAt DESC)")
        await self.execute(
            "CREATE INDEX IF NOT EXISTS idx_osumilestones_server ON OsuMilestones(ServerID, CreatedAt DESC)"
        )
        self._schema_ready = True
        return True

    async def last_of_kind(self, user_id: int, kind: str, mode: str | None = None) -> dict | None:
        if not await self.ensure_schema():
            return None
        if mode:
            rows = await self.fetch_all(
                f"SELECT {_COLUMNS} FROM OsuMilestones WHERE UserID = ? AND Kind = ? AND Mode = ? "
                "ORDER BY MilestoneID DESC LIMIT 1",
                int(user_id),
                kind,
                mode,
            )
        else:
            rows = await self.fetch_all(
                f"SELECT {_COLUMNS} FROM OsuMilestones WHERE UserID = ? AND Kind = ? ORDER BY MilestoneID DESC LIMIT 1",
                int(user_id),
                kind,
            )
        return _row_to_dict(rows[0]) if rows else None

    async def add(
        self,
        user_id: int,
        server_id: int | None,
        mode: str,
        kind: str,
        value: float | None,
        detail: str,
        score_id: int | None = None,
    ) -> bool:
        if kind not in KINDS or not detail or not await self.ensure_schema():
            return False
        uid = int(user_id)
        if score_id:
            dup = await self.fetch_all(
                "SELECT 1 FROM OsuMilestones WHERE UserID = ? AND Kind = ? AND ScoreID = ? LIMIT 1",
                uid,
                kind,
                int(score_id),
            )
            if dup:
                return False
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        same_day = await self.fetch_all(
            "SELECT 1 FROM OsuMilestones WHERE UserID = ? AND Kind = ? AND substr(CreatedAt, 1, 10) = ? LIMIT 1",
            uid,
            kind,
            today,
        )
        if same_day:
            return False
        res = await self.execute(
            "INSERT INTO OsuMilestones (UserID, ServerID, Mode, Kind, Value, Detail, ScoreID, CreatedAt) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            uid,
            int(server_id) if server_id else None,
            mode,
            kind,
            float(value) if value is not None else None,
            detail[:200],
            int(score_id) if score_id else None,
            datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        )
        if res is None:
            return False
        await self.execute(
            "DELETE FROM OsuMilestones WHERE UserID = ? AND CreatedAt < datetime('now', ?)", uid, f"-{KEEP_DAYS} days"
        )
        await self.execute(
            "DELETE FROM OsuMilestones WHERE UserID = ? AND MilestoneID NOT IN ("
            "SELECT MilestoneID FROM OsuMilestones WHERE UserID = ? ORDER BY MilestoneID DESC LIMIT ?)",
            uid,
            uid,
            MAX_PER_USER,
        )
        logger.info(f"[OsuMilestone] {kind} guardado para {uid}: {detail}")
        return True

    async def recent_for_user(self, user_id: int, server_id: int | None, days: int = 14, limit: int = 3) -> list[dict]:
        if not await self.ensure_schema():
            return []
        rows = await self.fetch_all(
            f"SELECT {_COLUMNS} FROM OsuMilestones WHERE UserID = ? AND ServerID IS ? "
            "AND CreatedAt >= datetime('now', ?) ORDER BY MilestoneID DESC LIMIT ?",
            int(user_id),
            int(server_id) if server_id else None,
            f"-{int(days)} days",
            int(limit),
        )
        return [_row_to_dict(r) for r in rows]

    async def recent_for_server(self, server_id: int, days: int = 14, limit: int = 10) -> list[dict]:
        """Para Spec-030 (bromas internas): hitos recientes de la gente de un servidor."""
        if not await self.ensure_schema():
            return []
        rows = await self.fetch_all(
            f"SELECT {_COLUMNS} FROM OsuMilestones WHERE ServerID = ? "
            "AND CreatedAt >= datetime('now', ?) ORDER BY MilestoneID DESC LIMIT ?",
            int(server_id),
            f"-{int(days)} days",
            int(limit),
        )
        return [_row_to_dict(r) for r in rows]

    async def mark_surfaced(self, milestone_id: int) -> None:
        await self.execute(
            "UPDATE OsuMilestones SET SurfacedAt = ? WHERE MilestoneID = ?",
            datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
            int(milestone_id),
        )

    async def count_for_user(self, user_id: int) -> int:
        if not await self.ensure_schema():
            return 0
        rows = await self.fetch_all("SELECT COUNT(*) FROM OsuMilestones WHERE UserID = ?", int(user_id))
        return int(rows[0][0]) if rows else 0

    async def delete_user(self, user_id: int) -> None:
        await self.execute("DELETE FROM OsuMilestones WHERE UserID = ?", int(user_id))


osu_milestones = OsuMilestoneRepository()
