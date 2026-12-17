"""Spec-032: logros de osu! (tabla OsuAchievements en Turso) y su pequeño estado (OsuAchievementState).

- `OsuAchievements`: un logro desbloqueado por fila, permanente. Clave (UserID, Mode, Code): no se
  puede desbloquear dos veces. `UnlockedAt` = fecha del puntaje; `Evidence` = JSON con el porqué.
- `OsuAchievementState`: contadores y banderas por usuario/modo (contador de 'Casi', retroactivo hecho).
- `DaletUsageStats`: logros "Con Dalet". Por usuario y clave ('any', 'chat', 'cmd:<comando>') guarda
  días distintos, racha actual, mejor racha y último día UTC. Vive en Turso porque CommandUsage es
  SQLite local y se borra en cada deploy de Render. Los logros de uso se guardan con Mode = 'dalet'.

Solo `CREATE TABLE IF NOT EXISTS`: no se migra ninguna tabla existente.
"""

import json
import logging

from database.repositories.base_repository import BaseRepository

logger = logging.getLogger("dalet.repository.osu_achievements")

_COLUMNS = "UserID, Mode, Code, Value, Evidence, Source, ServerID, UnlockedAt"
_KEYS = ("user_id", "mode", "code", "value", "evidence", "source", "server_id", "unlocked_at")
SOURCES = ("api", "replay", "retro", "usage")
USAGE_MODE = "dalet"  # pseudo-modo de los logros "Con Dalet" (no dependen del modo de juego)


def _row_to_dict(row) -> dict:
    d = {k: row[i] for i, k in enumerate(_KEYS)}
    try:
        d["evidence"] = json.loads(d["evidence"]) if d["evidence"] else {}
    except (TypeError, ValueError):
        d["evidence"] = {}
    return d


class OsuAchievementRepository(BaseRepository):
    def __init__(self):
        self._schema_ready = False

    async def ensure_schema(self) -> bool:
        if self._schema_ready:
            return True
        res = await self.execute(
            "CREATE TABLE IF NOT EXISTS OsuAchievements ("
            "UserID INTEGER NOT NULL, Mode TEXT NOT NULL, Code TEXT NOT NULL, Value REAL, "
            "Evidence TEXT NOT NULL, Source TEXT NOT NULL, ServerID INTEGER, UnlockedAt TEXT NOT NULL, "
            "CreatedAt TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (UserID, Mode, Code))"
        )
        if res is None:
            return False
        await self.execute("CREATE INDEX IF NOT EXISTS idx_osuach_code ON OsuAchievements(Mode, Code)")
        await self.execute(
            "CREATE TABLE IF NOT EXISTS OsuAchievementState ("
            "UserID INTEGER NOT NULL, Mode TEXT NOT NULL, StateKey TEXT NOT NULL, StateValue TEXT, "
            "UpdatedAt TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (UserID, Mode, StateKey))"
        )
        await self.execute(
            "CREATE TABLE IF NOT EXISTS DaletUsageStats ("
            "UserID INTEGER NOT NULL, Key TEXT NOT NULL, Days INTEGER NOT NULL DEFAULT 0, "
            "Streak INTEGER NOT NULL DEFAULT 0, BestStreak INTEGER NOT NULL DEFAULT 0, LastDay TEXT, FirstAt TEXT, "
            "PRIMARY KEY (UserID, Key))"
        )
        self._schema_ready = True
        return True

    async def unlock(
        self,
        user_id: int,
        mode: str,
        code: str,
        value,
        evidence: dict,
        source: str,
        server_id: int | None,
        unlocked_at: str,
    ) -> bool:
        """True solo si el logro es nuevo para este usuario y modo."""
        if source not in SOURCES or not code or not await self.ensure_schema():
            return False
        uid = int(user_id)
        dup = await self.fetch_all(
            "SELECT 1 FROM OsuAchievements WHERE UserID = ? AND Mode = ? AND Code = ? LIMIT 1", uid, mode, code
        )
        if dup:
            return False
        res = await self.execute(
            "INSERT OR IGNORE INTO OsuAchievements (UserID, Mode, Code, Value, Evidence, Source, ServerID, UnlockedAt) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            uid,
            mode,
            code,
            float(value) if value is not None else None,
            json.dumps(evidence or {}, separators=(",", ":"))[:500],
            source,
            int(server_id) if server_id else None,
            str(unlocked_at)[:19],
        )
        return res is not None

    async def list_for_user(self, user_id: int, mode: str) -> list[dict]:
        if not await self.ensure_schema():
            return []
        rows = await self.fetch_all(
            f"SELECT {_COLUMNS} FROM OsuAchievements WHERE UserID = ? AND Mode = ? ORDER BY UnlockedAt DESC",
            int(user_id),
            mode,
        )
        return [_row_to_dict(r) for r in rows]

    async def recent_for_user(self, user_id: int, mode: str, limit: int = 3) -> list[dict]:
        if not await self.ensure_schema():
            return []
        rows = await self.fetch_all(
            f"SELECT {_COLUMNS} FROM OsuAchievements WHERE UserID = ? AND Mode = ? ORDER BY UnlockedAt DESC LIMIT ?",
            int(user_id),
            mode,
            int(limit),
        )
        return [_row_to_dict(r) for r in rows]

    async def count_for_user(self, user_id: int, mode: str | None = None) -> int:
        if not await self.ensure_schema():
            return 0
        if mode:
            rows = await self.fetch_all(
                "SELECT COUNT(*) FROM OsuAchievements WHERE UserID = ? AND Mode = ?", int(user_id), mode
            )
        else:
            rows = await self.fetch_all("SELECT COUNT(*) FROM OsuAchievements WHERE UserID = ?", int(user_id))
        return int(rows[0][0]) if rows else 0

    async def code_counts(self, mode: str) -> dict[str, int]:
        if not await self.ensure_schema():
            return {}
        rows = await self.fetch_all("SELECT Code, COUNT(*) FROM OsuAchievements WHERE Mode = ? GROUP BY Code", mode)
        return {str(r[0]): int(r[1]) for r in rows}

    async def linked_players(self) -> int:
        rows = await self.fetch_all("SELECT COUNT(*) FROM OsuAccounts")
        return int(rows[0][0]) if rows else 0

    async def get_state(self, user_id: int, mode: str, key: str) -> str | None:
        if not await self.ensure_schema():
            return None
        rows = await self.fetch_all(
            "SELECT StateValue FROM OsuAchievementState WHERE UserID = ? AND Mode = ? AND StateKey = ?",
            int(user_id),
            mode,
            key,
        )
        return rows[0][0] if rows else None

    async def set_state(self, user_id: int, mode: str, key: str, value: str) -> None:
        if not await self.ensure_schema():
            return
        await self.execute(
            "INSERT OR REPLACE INTO OsuAchievementState (UserID, Mode, StateKey, StateValue, UpdatedAt) "
            "VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)",
            int(user_id),
            mode,
            key,
            str(value)[:2000],
        )

    # -- "Con Dalet": DaletUsageStats -------------------------------------------------
    async def get_usage(self, user_id: int, key: str) -> dict | None:
        if not await self.ensure_schema():
            return None
        rows = await self.fetch_all(
            "SELECT Days, Streak, BestStreak, LastDay, FirstAt FROM DaletUsageStats WHERE UserID = ? AND Key = ?",
            int(user_id),
            key,
        )
        if not rows:
            return None
        r = rows[0]
        return {
            "days": int(r[0] or 0),
            "streak": int(r[1] or 0),
            "best": int(r[2] or 0),
            "last_day": r[3],
            "first_at": r[4],
        }

    async def set_usage(self, user_id: int, key: str, row: dict) -> None:
        if not await self.ensure_schema():
            return
        await self.execute(
            "INSERT OR REPLACE INTO DaletUsageStats (UserID, Key, Days, Streak, BestStreak, LastDay, FirstAt) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            int(user_id),
            key,
            int(row["days"]),
            int(row["streak"]),
            int(row["best"]),
            row["last_day"],
            row["first_at"],
        )

    async def count_usage_keys(self, user_id: int, prefix: str) -> int:
        if not await self.ensure_schema():
            return 0
        rows = await self.fetch_all(
            "SELECT COUNT(*) FROM DaletUsageStats WHERE UserID = ? AND Key LIKE ?", int(user_id), f"{prefix}%"
        )
        return int(rows[0][0]) if rows else 0

    async def usage_users(self) -> int:
        """Personas con algún uso registrado (denominador de la rareza de "Con Dalet")."""
        if not await self.ensure_schema():
            return 0
        rows = await self.fetch_all("SELECT COUNT(*) FROM DaletUsageStats WHERE Key = 'any'")
        return int(rows[0][0]) if rows else 0

    async def has_bancho_link(self, user_id: int) -> bool:
        rows = await self.fetch_all("SELECT 1 FROM OsuAccounts WHERE UserID = ? LIMIT 1", int(user_id))
        return bool(rows)

    async def has_chat_history(self, user_id: int) -> bool:
        """¿Ya habló con ella antes? (tiene perfil L2/L3 o átomos L1 guardados en Turso)."""
        for q in (
            "SELECT 1 FROM UserPersonas WHERE UserID = ? LIMIT 1",
            "SELECT 1 FROM UserMemories WHERE UserID = ? LIMIT 1",
        ):
            try:
                if await self.fetch_all(q, int(user_id)):
                    return True
            except Exception:
                continue
        return False

    async def delete_user(self, user_id: int) -> None:
        await self.execute("DELETE FROM OsuAchievements WHERE UserID = ?", int(user_id))
        await self.execute("DELETE FROM OsuAchievementState WHERE UserID = ?", int(user_id))
        await self.execute("DELETE FROM DaletUsageStats WHERE UserID = ?", int(user_id))


osu_achievements = OsuAchievementRepository()
