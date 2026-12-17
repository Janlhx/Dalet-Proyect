"""Spec-030: bromas internas (ServerMoments) y opiniones aprendidas (DaletOpinions) en Turso.

Las bromas internas son por servidor: lo que pasó en un servidor nunca sale de él.
Las opiniones aprendidas son globales: Dalet es una sola persona y opina lo mismo en todos lados.
Solo se guarda su propia postura sobre temas generales, nunca algo propio de un servidor.
`ServerMomentPeople` existe solo para que alguien pueda borrar lo que lo incluye (/privacy forget,
/moments forget).
"""

import logging
from datetime import datetime, timezone

from database.repositories.base_repository import BaseRepository

logger = logging.getLogger("dalet.repository.moments")

_M_COLS = "MomentID, ServerID, ChannelID, Keywords, Summary, DaletLine, MilestoneID, Laughers, CreatedAt, LastUsedAt, UseCount"
_M_KEYS = (
    "id",
    "server_id",
    "channel_id",
    "keywords",
    "summary",
    "dalet_line",
    "milestone_id",
    "laughers",
    "created_at",
    "last_used_at",
    "use_count",
)
_O_COLS = "OpinionID, OriginServerID, Keywords, Stance, Strength, FormedBy, CreatedAt, LastUsedAt"
_O_KEYS = ("id", "origin_server_id", "keywords", "stance", "strength", "formed_by", "created_at", "last_used_at")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _age_days(ts: str | None) -> float:
    if not ts:
        return 0.0
    try:
        dt = datetime.strptime(str(ts)[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        return max(0.0, (datetime.now(timezone.utc) - dt).total_seconds() / 86400)
    except ValueError:
        return 0.0


def moment_score(m: dict) -> float:
    """Para decidir cuál se descarta cuando el servidor llega al tope."""
    return float(m.get("laughers") or 0) + 2 * float(m.get("use_count") or 0) - _age_days(m.get("created_at")) / 10


class MomentsRepository(BaseRepository):
    def __init__(self):
        self._schema_ready = False

    async def ensure_schema(self) -> bool:
        if self._schema_ready:
            return True
        statements = (
            "CREATE TABLE IF NOT EXISTS ServerMoments ("
            "MomentID INTEGER PRIMARY KEY AUTOINCREMENT, ServerID INTEGER NOT NULL, ChannelID INTEGER, "
            "Keywords TEXT NOT NULL, Summary TEXT NOT NULL, DaletLine TEXT, MilestoneID INTEGER, "
            "Laughers INTEGER NOT NULL, CreatedAt TEXT DEFAULT CURRENT_TIMESTAMP, LastUsedAt TEXT, "
            "UseCount INTEGER DEFAULT 0)",
            "CREATE TABLE IF NOT EXISTS ServerMomentPeople ("
            "MomentID INTEGER NOT NULL, UserID INTEGER NOT NULL, Role TEXT NOT NULL, PRIMARY KEY (MomentID, UserID))",
            "CREATE TABLE IF NOT EXISTS DaletOpinions ("
            "OpinionID INTEGER PRIMARY KEY AUTOINCREMENT, OriginServerID INTEGER, Keywords TEXT NOT NULL, "
            "Stance TEXT NOT NULL, Strength INTEGER NOT NULL DEFAULT 2, FormedBy INTEGER, "
            "CreatedAt TEXT DEFAULT CURRENT_TIMESTAMP, LastUsedAt TEXT)",
            "CREATE TABLE IF NOT EXISTS DaletOpinionPushback ("
            "OpinionID INTEGER NOT NULL, UserID INTEGER NOT NULL, ServerID INTEGER NOT NULL, Day TEXT NOT NULL, "
            "PRIMARY KEY (OpinionID, UserID, Day))",
            "CREATE INDEX IF NOT EXISTS idx_servermoments_server ON ServerMoments(ServerID)",
        )
        for sql in statements:
            if await self.execute(sql) is None:
                return False
        self._schema_ready = True
        return True

    # -- momentos -------------------------------------------------------------
    async def moments_saved_today(self, server_id: int) -> int:
        if not await self.ensure_schema():
            return 0
        rows = await self.fetch_all(
            "SELECT COUNT(*) FROM ServerMoments WHERE ServerID = ? AND substr(CreatedAt, 1, 10) = ?",
            int(server_id),
            _today(),
        )
        return int(rows[0][0]) if rows else 0

    async def add_moment(
        self,
        server_id: int,
        channel_id: int | None,
        keywords: str,
        summary: str,
        dalet_line: str,
        laughers: list[int],
        addressed_user_id: int | None,
        milestone_id: int | None = None,
        max_per_server: int = 20,
        ttl_days: int = 45,
    ) -> int | None:
        if not await self.ensure_schema():
            return None
        sid = int(server_id)
        await self.execute(
            "DELETE FROM ServerMomentPeople WHERE MomentID IN (SELECT MomentID FROM ServerMoments WHERE ServerID = ? "
            "AND COALESCE(LastUsedAt, CreatedAt) < datetime('now', ?))",
            sid,
            f"-{int(ttl_days)} days",
        )
        await self.execute(
            "DELETE FROM ServerMoments WHERE ServerID = ? AND COALESCE(LastUsedAt, CreatedAt) < datetime('now', ?)",
            sid,
            f"-{int(ttl_days)} days",
        )
        existing = await self.list_moments(sid)
        while len(existing) >= max_per_server:
            worst = min(existing, key=moment_score)
            await self.delete_moment(worst["id"])
            existing = [m for m in existing if m["id"] != worst["id"]]
        res = await self.execute(
            "INSERT INTO ServerMoments (ServerID, ChannelID, Keywords, Summary, DaletLine, MilestoneID, Laughers, CreatedAt) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            sid,
            int(channel_id) if channel_id else None,
            keywords[:80],
            summary[:200],
            (dalet_line or "")[:200],
            int(milestone_id) if milestone_id else None,
            len(set(laughers)),
            _now(),
        )
        if res is None:
            return None
        rows = await self.fetch_all("SELECT MAX(MomentID) FROM ServerMoments WHERE ServerID = ?", sid)
        mid = int(rows[0][0]) if rows and rows[0][0] is not None else None
        if mid is None:
            return None
        for uid in set(laughers):
            await self.execute(
                "INSERT OR IGNORE INTO ServerMomentPeople (MomentID, UserID, Role) VALUES (?, ?, 'laughed')",
                mid,
                int(uid),
            )
        if addressed_user_id:
            await self.execute(
                "INSERT OR IGNORE INTO ServerMomentPeople (MomentID, UserID, Role) VALUES (?, ?, 'addressed')",
                mid,
                int(addressed_user_id),
            )
        return mid

    async def list_moments(self, server_id: int) -> list[dict]:
        if not await self.ensure_schema():
            return []
        rows = await self.fetch_all(
            f"SELECT {_M_COLS} FROM ServerMoments WHERE ServerID = ? ORDER BY MomentID DESC", int(server_id)
        )
        return [{k: r[i] for i, k in enumerate(_M_KEYS)} for r in rows]

    async def get_moment(self, moment_id: int) -> dict | None:
        if not await self.ensure_schema():
            return None
        rows = await self.fetch_all(f"SELECT {_M_COLS} FROM ServerMoments WHERE MomentID = ?", int(moment_id))
        return {k: rows[0][i] for i, k in enumerate(_M_KEYS)} if rows else None

    async def is_part_of(self, moment_id: int, user_id: int) -> bool:
        rows = await self.fetch_all(
            "SELECT 1 FROM ServerMomentPeople WHERE MomentID = ? AND UserID = ?", int(moment_id), int(user_id)
        )
        return bool(rows)

    async def mark_moment_used(self, moment_id: int) -> None:
        await self.execute(
            "UPDATE ServerMoments SET UseCount = UseCount + 1, LastUsedAt = ? WHERE MomentID = ?",
            _now(),
            int(moment_id),
        )

    async def delete_moment(self, moment_id: int) -> None:
        await self.execute("DELETE FROM ServerMomentPeople WHERE MomentID = ?", int(moment_id))
        await self.execute("DELETE FROM ServerMoments WHERE MomentID = ?", int(moment_id))

    async def count_user_moments(self, user_id: int) -> int:
        if not await self.ensure_schema():
            return 0
        rows = await self.fetch_all("SELECT COUNT(*) FROM ServerMomentPeople WHERE UserID = ?", int(user_id))
        return int(rows[0][0]) if rows else 0

    # -- opiniones aprendidas (globales: una sola Dalet en todos los servidores) --
    async def list_opinions(self) -> list[dict]:
        if not await self.ensure_schema():
            return []
        rows = await self.fetch_all(f"SELECT {_O_COLS} FROM DaletOpinions ORDER BY OpinionID DESC")
        return [{k: r[i] for i, k in enumerate(_O_KEYS)} for r in rows]

    async def get_opinion(self, opinion_id: int) -> dict | None:
        if not await self.ensure_schema():
            return None
        rows = await self.fetch_all(f"SELECT {_O_COLS} FROM DaletOpinions WHERE OpinionID = ?", int(opinion_id))
        return {k: rows[0][i] for i, k in enumerate(_O_KEYS)} if rows else None

    async def add_opinion(
        self,
        origin_server_id: int | None,
        keywords: str,
        stance: str,
        formed_by: int | None,
        max_total: int = 200,
        ttl_days: int = 90,
    ) -> int | None:
        if not await self.ensure_schema():
            return None
        stale = await self.fetch_all(
            "SELECT OpinionID FROM DaletOpinions WHERE COALESCE(LastUsedAt, CreatedAt) < datetime('now', ?)",
            f"-{int(ttl_days)} days",
        )
        for r in stale:
            await self.delete_opinion(r[0])
        existing = await self.list_opinions()
        while max_total > 0 and len(existing) >= max_total:
            oldest = min(existing, key=lambda o: str(o.get("last_used_at") or o.get("created_at") or ""))
            await self.delete_opinion(oldest["id"])
            existing = [o for o in existing if o["id"] != oldest["id"]]
        res = await self.execute(
            "INSERT INTO DaletOpinions (OriginServerID, Keywords, Stance, Strength, FormedBy, CreatedAt) "
            "VALUES (?, ?, ?, 2, ?, ?)",
            int(origin_server_id) if origin_server_id else None,
            keywords[:80],
            stance[:160],
            int(formed_by) if formed_by else None,
            _now(),
        )
        if res is None:
            return None
        rows = await self.fetch_all("SELECT MAX(OpinionID) FROM DaletOpinions")
        return int(rows[0][0]) if rows and rows[0][0] is not None else None

    async def mark_opinion_used(self, opinion_id: int) -> None:
        await self.execute("UPDATE DaletOpinions SET LastUsedAt = ? WHERE OpinionID = ?", _now(), int(opinion_id))

    async def delete_opinion(self, opinion_id: int) -> None:
        await self.execute("DELETE FROM DaletOpinionPushback WHERE OpinionID = ?", int(opinion_id))
        await self.execute("DELETE FROM DaletOpinions WHERE OpinionID = ?", int(opinion_id))

    async def add_pushback(self, opinion_id: int, user_id: int, server_id: int | None, day: str | None = None) -> None:
        await self.execute(
            "INSERT OR IGNORE INTO DaletOpinionPushback (OpinionID, UserID, ServerID, Day) VALUES (?, ?, ?, ?)",
            int(opinion_id),
            int(user_id),
            int(server_id or 0),
            day or _today(),
        )

    async def pushback_stats(self, opinion_id: int) -> tuple[int, int, int]:
        """(personas distintas, días distintos, servidores distintos) desde el último cambio."""
        rows = await self.fetch_all(
            "SELECT COUNT(DISTINCT UserID), COUNT(DISTINCT Day), COUNT(DISTINCT ServerID) "
            "FROM DaletOpinionPushback WHERE OpinionID = ?",
            int(opinion_id),
        )
        return (int(rows[0][0]), int(rows[0][1]), int(rows[0][2])) if rows else (0, 0, 0)

    async def weaken_opinion(self, opinion_id: int) -> int:
        """Baja la fuerza 1 punto y reinicia el conteo. Devuelve la fuerza nueva (0 = borrada)."""
        rows = await self.fetch_all("SELECT Strength FROM DaletOpinions WHERE OpinionID = ?", int(opinion_id))
        if not rows:
            return 0
        new_strength = int(rows[0][0]) - 1
        await self.execute("DELETE FROM DaletOpinionPushback WHERE OpinionID = ?", int(opinion_id))
        if new_strength <= 0:
            await self.delete_opinion(opinion_id)
            return 0
        await self.execute("UPDATE DaletOpinions SET Strength = ? WHERE OpinionID = ?", new_strength, int(opinion_id))
        return new_strength

    async def count_user_opinions(self, user_id: int) -> int:
        if not await self.ensure_schema():
            return 0
        rows = await self.fetch_all("SELECT COUNT(*) FROM DaletOpinions WHERE FormedBy = ?", int(user_id))
        return int(rows[0][0]) if rows else 0

    # -- privacidad ----------------------------------------------------------
    async def delete_user(self, user_id: int) -> None:
        uid = int(user_id)
        rows = await self.fetch_all("SELECT MomentID FROM ServerMomentPeople WHERE UserID = ?", uid)
        for r in rows:
            await self.delete_moment(r[0])
        await self.execute("DELETE FROM DaletOpinionPushback WHERE UserID = ?", uid)
        opinions = await self.fetch_all("SELECT OpinionID FROM DaletOpinions WHERE FormedBy = ?", uid)
        for r in opinions:
            await self.delete_opinion(r[0])


moments_repo = MomentsRepository()
