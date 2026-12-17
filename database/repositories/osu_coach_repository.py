"""Spec-032 (sección 8): historial del coach, tabla OsuReplayAnalyses en Turso.

- Solo métricas, nunca el replay.
- Solo de replays propios: el nombre del replay (o el UserID del bloque de lazer) coincide con la cuenta
  de Bancho vinculada de quien lo pidió. Lo decide `services/osu_coach/service.py` antes de guardar.
- `ReplayHash` es único: el mismo replay no cuenta dos veces.
- `/privacy forget` borra las filas (`delete_user`), `/privacy me` las cuenta (`count_for_user`).

Solo `CREATE TABLE IF NOT EXISTS`: no se migra ninguna tabla existente.
"""

import json
import logging

from database.repositories.base_repository import BaseRepository

logger = logging.getLogger("dalet.repository.osu_coach")

_COLUMNS = (
    "UserID, OsuUserID, BeatmapID, BeatmapMD5, ReplayHash, Mods, ClockRate, Stars, PlayedAt, Level, Acc, "
    "Misses, UrReal, MeanError, StatsJson, EngineVersion, CreatedAt"
)
_KEYS = (
    "user_id",
    "osu_user_id",
    "beatmap_id",
    "beatmap_md5",
    "replay_hash",
    "mods",
    "clock_rate",
    "stars",
    "played_at",
    "level",
    "acc",
    "misses",
    "ur_real",
    "mean_error",
    "stats",
    "engine_version",
    "created_at",
)


def _row_to_dict(row) -> dict:
    d = {k: row[i] for i, k in enumerate(_KEYS)}
    try:
        d["stats"] = json.loads(d["stats"]) if d["stats"] else {}
    except (TypeError, ValueError):
        d["stats"] = {}
    d["bias"] = d["stats"].get("bias")
    return d


class OsuCoachRepository(BaseRepository):
    def __init__(self):
        self._schema_ready = False

    async def ensure_schema(self) -> bool:
        if self._schema_ready:
            return True
        res = await self.execute(
            "CREATE TABLE IF NOT EXISTS OsuReplayAnalyses ("
            "ID INTEGER PRIMARY KEY AUTOINCREMENT, UserID INTEGER NOT NULL, OsuUserID INTEGER, "
            "BeatmapID INTEGER, BeatmapMD5 TEXT NOT NULL, ReplayHash TEXT NOT NULL UNIQUE, Mods TEXT, "
            "ClockRate REAL, Stars REAL, PlayedAt TEXT, Level TEXT NOT NULL, Acc REAL, Misses INTEGER, "
            "UrReal REAL, MeanError REAL, StatsJson TEXT, EngineVersion TEXT, "
            "CreatedAt TEXT DEFAULT CURRENT_TIMESTAMP)"
        )
        if res is None:
            return False
        await self.execute("CREATE INDEX IF NOT EXISTS idx_osucoach_user ON OsuReplayAnalyses(UserID, CreatedAt)")
        self._schema_ready = True
        return True

    async def save(self, row: dict) -> bool:
        """True si se guardó (False si ya existía ese replay o la BD no respondió)."""
        if not await self.ensure_schema():
            return False
        dup = await self.fetch_all("SELECT 1 FROM OsuReplayAnalyses WHERE ReplayHash = ? LIMIT 1", row["replay_hash"])
        if dup:
            return False
        res = await self.execute(
            "INSERT OR IGNORE INTO OsuReplayAnalyses (UserID, OsuUserID, BeatmapID, BeatmapMD5, ReplayHash, Mods, "
            "ClockRate, Stars, PlayedAt, Level, Acc, Misses, UrReal, MeanError, StatsJson, EngineVersion) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            int(row["user_id"]),
            row.get("osu_user_id"),
            row.get("beatmap_id"),
            row["beatmap_md5"],
            row["replay_hash"],
            row.get("mods"),
            row.get("clock_rate"),
            row.get("stars"),
            row.get("played_at"),
            row["level"],
            row.get("acc"),
            row.get("misses"),
            row.get("ur_real"),
            row.get("mean_error"),
            json.dumps(row.get("stats") or {}, separators=(",", ":"))[:4000],
            row.get("engine_version"),
        )
        return res is not None

    async def history(self, user_id: int, days: int = 90, limit: int = 200) -> list[dict]:
        if not await self.ensure_schema():
            return []
        rows = await self.fetch_all(
            f"SELECT {_COLUMNS} FROM OsuReplayAnalyses WHERE UserID = ? AND CreatedAt >= datetime('now', ?) "
            "ORDER BY CreatedAt DESC LIMIT ?",
            int(user_id),
            f"-{int(days)} days",
            int(limit),
        )
        return [_row_to_dict(r) for r in rows]

    async def count_for_user(self, user_id: int) -> int:
        if not await self.ensure_schema():
            return 0
        rows = await self.fetch_all("SELECT COUNT(*) FROM OsuReplayAnalyses WHERE UserID = ?", int(user_id))
        return int(rows[0][0]) if rows else 0

    async def delete_user(self, user_id: int) -> None:
        await self.execute("DELETE FROM OsuReplayAnalyses WHERE UserID = ?", int(user_id))


osu_coach_repo = OsuCoachRepository()
