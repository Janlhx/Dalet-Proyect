"""Lecturas de base de datos para el dashboard: resumen, memorias, moderación y feedback (Spec-034 fase 4: DashboardService partido en mixins)."""

import asyncio
import os
import sqlite3
import time

from database.turso_client import TursoClient
from services.dashboard.common import BASE_DIR, logger


class DashboardData:
    @classmethod
    def _execute_query(cls, query: str, args: tuple = ()) -> list[dict]:
        """
        Ejecuta una consulta SELECT tanto en Turso (si está disponible vía async loop del bot)
        como en SQLite local (fallback thread-safe). Devuelve una lista de diccionarios.
        """
        bot = cls._bot_ref
        # 1. Intentar Turso si está disponible y el loop de bot está corriendo
        if TursoClient.is_available() and bot and getattr(bot, "loop", None) and bot.loop.is_running():
            try:

                async def _turso_fetch():
                    client = TursoClient.get_client()
                    if client:
                        res = await client.execute(query, args)
                        rows = []
                        if res and hasattr(res, "columns") and hasattr(res, "rows"):
                            cols = list(res.columns)
                            for r in res.rows:
                                if isinstance(r, dict):
                                    rows.append(r)
                                else:
                                    rows.append({cols[i]: r[i] for i in range(len(cols))})
                        elif res and hasattr(res, "rows"):
                            for r in res.rows:
                                rows.append(dict(r) if hasattr(r, "keys") else dict(enumerate(r)))
                        return rows
                    return None

                future = asyncio.run_coroutine_threadsafe(_turso_fetch(), bot.loop)
                res = future.result(timeout=4.0)
                if res is not None:
                    return res
            except Exception as e:
                logger.debug(f"Turso query fallback to SQLite: {e}")

        # 2. SQLite local fallback
        db_path = os.path.join(BASE_DIR, "dalet_local.db")
        if os.path.exists(db_path):
            try:
                conn = sqlite3.connect(db_path, timeout=3.0)
                conn.row_factory = sqlite3.Row
                cursor = conn.cursor()
                cursor.execute(query, args)
                rows = [dict(row) for row in cursor.fetchall()]
                conn.close()
                return rows
            except Exception as e:
                logger.debug(f"SQLite local query error: {e}")

        return []

    @classmethod
    def get_database_overview(cls) -> dict:
        """Obtiene métricas y conteo de filas de todas las tablas de la base de datos."""
        tables = [
            ("Users", "Usuarios registrados e historial de interacción", "users"),
            ("UserPersonas", "Pirámide Semántica: Perfiles Persona (L3) y Escenarios Activos (L2)", "personas"),
            ("UserMemories", "Pirámide Semántica: Átomos cognitivos y pensamientos (L1)", "memories"),
            ("Messages", "Historial de mensajes de chat registrados (L0)", "messages"),
            ("OsuHistory", "Snapshots históricos de PP y Rank en osu! para /progress", "osu_history"),
            ("ModerationConfig", "Configuraciones de moderación activa por servidor", "moderation_config"),
            ("ModActions", "Auditoría de infracciones y acciones automáticas", "mod_actions"),
            ("Feedbacks", "Buzón de sugerencias y comentarios de la comunidad", "feedbacks"),
            ("PersonaInsights", "Reglas de auto-calibración de personalidad aprendidas por Dalet", "insights"),
        ]

        table_stats = []
        total_rows = 0
        for table_name, description, slug in tables:
            if table_name not in cls.ALLOWED_DASHBOARD_TABLES:
                continue
            count = 0
            try:
                res = cls._execute_query(f"SELECT COUNT(*) as cnt FROM {table_name}")
                if res:
                    count = res[0].get("cnt", 0)
                    total_rows += count
            except Exception:
                count = 0
            table_stats.append({"table": table_name, "description": description, "slug": slug, "row_count": count})

        bot = cls._bot_ref
        cache_size = len(getattr(bot.user_repo, "_cache", {})) if (bot and hasattr(bot, "user_repo")) else 0
        buffer_size = len(getattr(bot.user_repo, "_log_buffer", [])) if (bot and hasattr(bot, "user_repo")) else 0

        turso_online = TursoClient.is_available()
        return {
            "tables": table_stats,
            "total_rows": total_rows,
            "engine": "Turso Cloud (libSQL HTTPS)" if turso_online else "SQLite Local (WAL Fallback)",
            "turso_available": turso_online,
            "cache_items": cache_size,
            "log_buffer_size": buffer_size,
            "timestamp": int(time.time()),
        }

    @classmethod
    def get_memories(cls, search: str = "", limit: int = 50, offset: int = 0) -> dict:
        """Obtiene la Pirámide Semántica (UserPersonas L3/L2 y UserMemories L1) con filtro de búsqueda."""
        limit = min(max(1, limit), 100)
        offset = max(0, offset)
        search = (search or "").strip()[:100]

        where_clause = ""
        params: list = []
        if search:
            where_clause = "WHERE Topic LIKE ? OR Content LIKE ? OR UserMessage LIKE ? OR DaletThought LIKE ? OR CAST(UserID as TEXT) LIKE ?"
            like_term = f"%{search}%"
            params = [like_term, like_term, like_term, like_term, like_term]

        count_query = f"SELECT COUNT(*) as total FROM UserMemories {where_clause}"
        total_res = cls._execute_query(count_query, tuple(params))
        total = total_res[0].get("total", 0) if total_res else 0

        data_query = f"""
            SELECT MemoryID, UserID, Topic, Content, UserMessage, DaletThought, Timestamp
            FROM UserMemories
            {where_clause}
            ORDER BY Timestamp DESC
            LIMIT ? OFFSET ?
        """
        rows = cls._execute_query(data_query, tuple(params + [limit, offset]))

        memories = []
        for r in rows:
            memories.append(
                {
                    "id": r.get("MemoryID"),
                    "user_id": str(r.get("UserID", "")),
                    "topic": r.get("Topic") or "general",
                    "content": r.get("Content") or "",
                    "user_message": r.get("UserMessage") or "",
                    "dalet_thought": r.get("DaletThought") or "",
                    "timestamp": str(r.get("Timestamp") or ""),
                }
            )

        # Consultar también UserPersonas (L3 Persona & L2 Scenario)
        personas = []
        try:
            p_where = ""
            p_params: list = []
            if search:
                p_where = (
                    "WHERE UserName LIKE ? OR PersonaL3 LIKE ? OR ScenarioL2 LIKE ? OR CAST(UserID as TEXT) LIKE ?"
                )
                like_term = f"%{search}%"
                p_params = [like_term, like_term, like_term, like_term]
            p_query = f"""
                SELECT UserID, UserName, PersonaL3, ScenarioL2, MemoryCount, UpdatedAt
                FROM UserPersonas
                {p_where}
                ORDER BY UpdatedAt DESC
                LIMIT 30
            """
            p_rows = cls._execute_query(p_query, tuple(p_params))
            for pr in p_rows:
                personas.append(
                    {
                        "user_id": str(pr.get("UserID", "")),
                        "user_name": pr.get("UserName") or "Usuario",
                        "persona_l3": pr.get("PersonaL3") or "",
                        "scenario_l2": pr.get("ScenarioL2") or "",
                        "memory_count": pr.get("MemoryCount") or 0,
                        "updated_at": str(pr.get("UpdatedAt") or ""),
                    }
                )
        except Exception as e:
            logger.debug(f"UserPersonas query fallback: {e}")

        # Consultar también PersonaInsights (Auto-entrenamiento de personalidad)
        insights = []
        try:
            i_where = ""
            i_params: list = []
            if search:
                i_where = "WHERE UserName LIKE ? OR StyleRule LIKE ? OR Critique LIKE ? OR UserMessage LIKE ?"
                like_term = f"%{search}%"
                i_params = [like_term, like_term, like_term, like_term]
            i_query = f"""
                SELECT InsightID, UserID, UserName, UserMessage, DaletReply, Critique, StyleRule, CreatedAt
                FROM PersonaInsights
                {i_where}
                ORDER BY CreatedAt DESC, InsightID DESC
                LIMIT 15
            """
            i_rows = cls._execute_query(i_query, tuple(i_params))
            for ir in i_rows:
                insights.append(
                    {
                        "id": ir.get("InsightID"),
                        "user_id": str(ir.get("UserID", "")),
                        "user_name": ir.get("UserName") or "Usuario",
                        "user_message": ir.get("UserMessage") or "",
                        "dalet_reply": ir.get("DaletReply") or "",
                        "critique": ir.get("Critique") or "",
                        "style_rule": ir.get("StyleRule") or "",
                        "created_at": str(ir.get("CreatedAt") or ""),
                    }
                )
        except Exception as e:
            logger.debug(f"PersonaInsights query fallback: {e}")

        return {
            "total": total,
            "limit": limit,
            "offset": offset,
            "insights": insights,
            "personas": personas,
            "memories": memories,
        }

    @classmethod
    def get_mod_actions(cls, limit: int = 50) -> dict:
        """Obtiene las últimas acciones de moderación registradas."""
        limit = min(max(1, limit), 100)
        query = """
            SELECT ActionID, ServerID, ChannelID, UserID, UserName, Severity, Method, Reason, ActionTaken, OccurredAt
            FROM ModActions
            ORDER BY OccurredAt DESC
            LIMIT ?
        """
        rows = cls._execute_query(query, (limit,))
        actions = []
        for r in rows:
            actions.append(
                {
                    "id": r.get("ActionID"),
                    "server_id": str(r.get("ServerID", "")),
                    "channel_id": str(r.get("ChannelID", "")),
                    "user_id": str(r.get("UserID", "")),
                    "user_name": r.get("UserName") or "Desconocido",
                    "severity": r.get("Severity") or "LOW",
                    "method": r.get("Method") or "rule",
                    "reason": r.get("Reason") or "",
                    "action_taken": r.get("ActionTaken") or "notify",
                    "occurred_at": str(r.get("OccurredAt") or ""),
                }
            )
        return {"total": len(actions), "actions": actions}

    @classmethod
    def get_feedbacks(cls, limit: int = 50) -> dict:
        """Obtiene feedbacks recibidos de la comunidad."""
        limit = min(max(1, limit), 100)
        query = """
            SELECT FeedbackID, UserID, UserName, UserAvatar, ServerID, ServerName, ChannelID, ChannelName, Content, CreatedAt
            FROM Feedbacks
            ORDER BY CreatedAt DESC
            LIMIT ?
        """
        rows = cls._execute_query(query, (limit,))
        feedbacks = []
        for r in rows:
            feedbacks.append(
                {
                    "id": r.get("FeedbackID"),
                    "user_id": str(r.get("UserID", "")),
                    "user_name": r.get("UserName") or "Anónimo",
                    "user_avatar": r.get("UserAvatar") or "",
                    "server_id": str(r.get("ServerID", "")),
                    "server_name": r.get("ServerName") or "Direct Message",
                    "channel_id": str(r.get("ChannelID", "")),
                    "channel_name": r.get("ChannelName") or "DM",
                    "content": r.get("Content") or "",
                    "created_at": str(r.get("CreatedAt") or ""),
                }
            )
        return {"feedbacks": feedbacks, "total": len(feedbacks)}
