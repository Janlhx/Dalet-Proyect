"""
Spec-019: controles de privacidad.

- Opt-out por usuario: no se registran sus mensajes ni se construyen recuerdos/perfiles.
- Interruptor por servidor: un admin puede apagar el registro de mensajes y la memoria en su servidor.
- Resumen y borrado ("derecho al olvido") de los datos de un usuario.
- Retención: los mensajes locales (tabla Messages en SQLite) se purgan pasado MESSAGES_RETENTION_HOURS (por defecto 720h = 30 días,
  para no romper /lore, que busca en el historial).

Persistencia en Turso (tablas PrivacyOptOuts y ServerPrivacy) con caché en memoria, de modo que
la decisión del usuario se respeta de inmediato aunque la BD remota no esté disponible.
"""

import logging
import os
import time

from database.repositories.base_repository import BaseRepository
from database.sqlite_manager import SQLiteManager

logger = logging.getLogger("dalet.services.privacy")

# Tablas con datos personales por UserID
TURSO_USER_TABLES = ("UserMemories", "UserPersonas", "PersonaInsights")
SQLITE_USER_TABLES = ("Messages", "CommandUsage", "UserMemories", "UserPersonas")


def _count(row) -> int:
    if not row:
        return 0
    try:
        return int(row[0] or 0)
    except Exception:
        return 0


class PrivacyService(BaseRepository):
    def __init__(self, cache_ttl: float = 300.0):
        self._opted_out: set[int] = set()
        self._opt_cache_until: dict[int, float] = {}
        self._server_memory: dict[int, tuple[bool, float]] = {}
        self._cache_ttl = cache_ttl
        self.retention_hours = int(os.getenv("MESSAGES_RETENTION_HOURS", "720") or 720)
        self._schema_ready = False

    async def ensure_schema(self):
        if self._schema_ready:
            return
        await self.execute(
            "CREATE TABLE IF NOT EXISTS PrivacyOptOuts (UserID INTEGER PRIMARY KEY, CreatedAt DATETIME DEFAULT CURRENT_TIMESTAMP)"
        )
        await self.execute(
            "CREATE TABLE IF NOT EXISTS ServerPrivacy (ServerID INTEGER PRIMARY KEY, MemoryEnabled BOOLEAN DEFAULT 1, UpdatedAt DATETIME DEFAULT CURRENT_TIMESTAMP)"
        )
        self._schema_ready = True

    # ---------------- opt-out de usuario ----------------
    async def is_opted_out(self, user_id: int) -> bool:
        uid = int(user_id)
        now = time.time()
        if now < self._opt_cache_until.get(uid, 0):
            return uid in self._opted_out
        row = await self.fetch_one("SELECT UserID FROM PrivacyOptOuts WHERE UserID = ?", uid)
        if row is not None:
            self._opted_out.add(uid)
        else:
            # Solo confiar en "no encontrado" si la BD respondió; si no, mantener el último valor en memoria
            from database.turso_client import TursoClient

            if TursoClient.is_available():
                self._opted_out.discard(uid)
        self._opt_cache_until[uid] = now + self._cache_ttl
        return uid in self._opted_out

    async def set_opt_out(self, user_id: int, opted_out: bool) -> None:
        uid = int(user_id)
        await self.ensure_schema()
        if opted_out:
            self._opted_out.add(uid)
            await self.execute("INSERT OR IGNORE INTO PrivacyOptOuts (UserID) VALUES (?)", uid)
        else:
            self._opted_out.discard(uid)
            await self.execute("DELETE FROM PrivacyOptOuts WHERE UserID = ?", uid)
        self._opt_cache_until[uid] = time.time() + self._cache_ttl

    # ---------------- interruptor por servidor ----------------
    async def is_server_memory_enabled(self, server_id: int | None) -> bool:
        if not server_id:
            return True
        sid = int(server_id)
        cached = self._server_memory.get(sid)
        if cached and time.time() < cached[1]:
            return cached[0]
        row = await self.fetch_one("SELECT MemoryEnabled FROM ServerPrivacy WHERE ServerID = ?", sid)
        if row is not None:
            enabled = bool(row[0])
        else:
            enabled = cached[0] if cached else True
        self._server_memory[sid] = (enabled, time.time() + self._cache_ttl)
        return enabled

    async def set_server_memory(self, server_id: int, enabled: bool) -> None:
        sid = int(server_id)
        await self.ensure_schema()
        self._server_memory[sid] = (bool(enabled), time.time() + self._cache_ttl)
        await self.execute(
            "INSERT INTO ServerPrivacy (ServerID, MemoryEnabled, UpdatedAt) VALUES (?, ?, CURRENT_TIMESTAMP) "
            "ON CONFLICT(ServerID) DO UPDATE SET MemoryEnabled = excluded.MemoryEnabled, UpdatedAt = CURRENT_TIMESTAMP",
            sid,
            1 if enabled else 0,
        )

    async def can_store(self, user_id: int | None, server_id: int | None) -> bool:
        """True si se permite registrar mensajes / construir memoria para este usuario en este servidor."""
        try:
            if user_id and await self.is_opted_out(user_id):
                return False
            if server_id and not await self.is_server_memory_enabled(server_id):
                return False
        except Exception as e:
            logger.debug(f"can_store falló, se asume permitido: {e}")
        return True

    # ---------------- resumen y borrado ----------------
    async def summarize_user(self, user_id: int) -> dict:
        uid = int(user_id)
        msgs = await SQLiteManager.fetch_one("SELECT COUNT(*) FROM Messages WHERE UserID = ?", uid)
        mems = await self.fetch_one("SELECT COUNT(*) FROM UserMemories WHERE UserID = ?", uid)
        persona = await self.fetch_one("SELECT UserID FROM UserPersonas WHERE UserID = ?", uid)
        insights = await self.fetch_one("SELECT COUNT(*) FROM PersonaInsights WHERE UserID = ?", uid)
        osu = await self.fetch_one("SELECT COUNT(*) FROM OsuServerLinks WHERE UserID = ?", uid)
        osu_main = await self.fetch_one("SELECT COUNT(*) FROM OsuAccounts WHERE UserID = ?", uid)
        milestones = 0
        try:
            from database.repositories.osu_milestone_repository import osu_milestones

            milestones = await osu_milestones.count_for_user(uid)
        except Exception:
            pass
        achievements = 0
        try:
            from database.repositories.osu_achievement_repository import osu_achievements

            achievements = await osu_achievements.count_for_user(uid)
        except Exception:
            pass
        coach = 0
        try:
            from database.repositories.osu_coach_repository import osu_coach_repo

            coach = await osu_coach_repo.count_for_user(uid)
        except Exception:
            pass
        moments = opinions = 0
        try:
            from database.repositories.moments_repository import moments_repo

            moments = await moments_repo.count_user_moments(uid)
            opinions = await moments_repo.count_user_opinions(uid)
        except Exception:
            pass
        supporter = False
        try:
            from services.ai_budget import ai_budget

            supporter = ai_budget.is_supporter(uid)
        except Exception:
            pass
        return {
            "supporter": supporter,
            "moments": moments,
            "opinions": opinions,
            "osu_milestones": milestones,
            "osu_achievements": achievements,
            "osu_coach": coach,
            "messages": _count(msgs),
            "memories": _count(mems),
            "has_persona": persona is not None,
            "insights": _count(insights),
            "osu_linked": (_count(osu) + _count(osu_main)) > 0,
            "opted_out": await self.is_opted_out(uid),
            "retention_hours": self.retention_hours,
        }

    async def forget_user(self, user_id: int, user_repo=None, unlink_osu: bool = False) -> None:
        """Borra mensajes, recuerdos, perfil e insights del usuario (y opcionalmente su vínculo de osu!)."""
        uid = int(user_id)
        for table in TURSO_USER_TABLES:
            await self.execute(f"DELETE FROM {table} WHERE UserID = ?", uid)
        for table in SQLITE_USER_TABLES:
            try:
                await SQLiteManager.execute(f"DELETE FROM {table} WHERE UserID = ?", uid)
            except Exception:
                pass
        # Spec-029: hitos de osu! (la tabla se crea si aún no existe)
        try:
            from database.repositories.osu_milestone_repository import osu_milestones

            if await osu_milestones.ensure_schema():
                await osu_milestones.delete_user(uid)
        except Exception:
            pass
        # Spec-032: logros de osu! y su estado (contador de 'Casi', retroactivo hecho)
        try:
            from database.repositories.osu_achievement_repository import osu_achievements

            if await osu_achievements.ensure_schema():
                await osu_achievements.delete_user(uid)
        except Exception:
            pass
        # Spec-032: historial del coach (métricas de sus replays, nunca el replay)
        try:
            from database.repositories.osu_coach_repository import osu_coach_repo

            if await osu_coach_repo.ensure_schema():
                await osu_coach_repo.delete_user(uid)
        except Exception:
            pass
        # Spec-030: bromas internas en las que aparece y opiniones formadas con sus preguntas
        try:
            from database.repositories.moments_repository import moments_repo

            if await moments_repo.ensure_schema():
                await moments_repo.delete_user(uid)
        except Exception:
            pass
        # Spec-017: contadores diarios de IA del usuario (la tabla se crea si aún no existe)
        try:
            from services.ai_budget_store import AiBudgetStore

            if await AiBudgetStore().ensure_schema():
                await self.execute(
                    "DELETE FROM AiUsageDaily WHERE Kind IN ('user', 'img_user', 'osu_user', 'coach_user') AND EntityID = ?",
                    uid,
                )
        except Exception:
            pass
        # Spec-031: estado de supporter (si sigue con el rol de Ko-fi, se vuelve a detectar al verificar)
        try:
            from services.supporters import supporters

            await supporters.forget(uid)
        except Exception:
            pass
        # Contadores de d.stats (UserActivity, Turso)
        try:
            from services.user_activity_store import UserActivityStore

            if await UserActivityStore().ensure_schema():
                await self.execute("DELETE FROM UserActivity WHERE UserID = ?", uid)
        except Exception:
            pass
        if unlink_osu:
            await self.execute("DELETE FROM OsuServerLinks WHERE UserID = ?", uid)
            await self.execute("DELETE FROM OsuAccounts WHERE UserID = ?", uid)
        if user_repo is not None:
            # Quitar mensajes aún en el buffer de memoria y entradas cacheadas del usuario
            try:
                user_repo._log_buffer[:] = [l for l in user_repo._log_buffer if l[0] != uid]
                user_repo.activity.forget(uid)
            except Exception:
                pass
            try:
                for key in [k for k in list(user_repo._cache.keys()) if str(uid) in str(k) or k == "persona_insights"]:
                    user_repo._cache.pop(key, None)
            except Exception:
                pass
        logger.info(f"Datos del usuario {uid} borrados (unlink_osu={unlink_osu}).")

    async def purge_expired_messages(self) -> None:
        """Retención: borra mensajes locales más viejos que retention_hours."""
        if self.retention_hours <= 0:
            return
        await SQLiteManager.execute(
            "DELETE FROM Messages WHERE Timestamp < datetime('now', ?)", f"-{self.retention_hours} hours"
        )


privacy = PrivacyService()
