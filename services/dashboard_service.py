import asyncio
import json
import logging
import math
import os
import sqlite3
import time

import config
from database.turso_client import TursoClient
from services.health_history import health_history

logger = logging.getLogger("dalet.services.dashboard")

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class DashboardService:
    """
    Servicio de Dashboard y Telemetría en tiempo real para Dalet.
    Proporciona endpoints JSON y sirve la interfaz web desacoplada en ui/templates/dashboard.html.
    """

    _bot_ref = None
    _start_time = time.time()
    _html_cache: str | None = None
    _sampler_task = None

    # Proveedores de IA en el orden de prioridad del ruteo.
    PROVIDERS = (
        ("deepseek", "DeepSeek"),
        ("groq", "Groq"),
        ("gemini", "Gemini"),
        ("openrouter", "OpenRouter"),
    )

    @classmethod
    def register_bot(cls, bot):
        """Registra la instancia activa de Discord Bot y arranca el muestreo de salud (Spec-025)."""
        cls._bot_ref = bot
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return  # sin event loop (tests): no hay muestreo en segundo plano
        if cls._sampler_task is None or cls._sampler_task.done():
            cls._sampler_task = loop.create_task(cls._sampler_loop())

    @classmethod
    async def _sampler_loop(cls, interval: int = 60):
        """Cada `interval` segundos anota el estado de cada servicio en health_history."""
        while True:
            try:
                cls.sample_health()
            except Exception as e:
                logger.debug(f"Muestreo de salud falló: {e}")
            await asyncio.sleep(interval)

    @staticmethod
    def provider_state(p: dict) -> str | None:
        """
        Traduce los campos del proveedor a un estado simple:
        up = disponible, degraded = en cooldown tras un error/429, off = sin API key, None = sin datos.
        """
        healthy = p.get("healthy")
        if healthy is None:
            return None
        if healthy:
            return "up"
        return "degraded" if (p.get("cooldown_remaining") or 0) > 0 else "off"

    @classmethod
    def sample_health(cls, now: float | None = None) -> None:
        """Toma una muestra del estado actual. Solo muestrea si el bot está registrado."""
        bot = cls._bot_ref
        if not bot:
            return
        health_history.record("discord", "up" if bot.is_ready() else "down", now)
        health_history.record("turso", "up" if TursoClient.is_available() else "degraded", now)
        nlp = getattr(bot, "nlp_service", None)
        if nlp:
            ai = nlp.get_telemetry()
            total = 0
            for key, _ in cls.PROVIDERS:
                p = ai.get(key, {})
                state = cls.provider_state(p)
                if state:
                    health_history.record(key, state, now)
                total += int(p.get("total_tokens") or 0)
            health_history.record_tokens(total, now)

    @classmethod
    def get_full_telemetry(cls) -> dict:
        """Recopila todas las métricas del sistema para la API JSON."""
        bot = cls._bot_ref
        now = time.time()
        uptime_seconds = int(now - cls._start_time)

        # 1. Discord Bot Telemetry
        raw_lat = getattr(bot, "latency", None) if bot else None
        latency_ms = round(raw_lat * 1000) if (raw_lat is not None and math.isfinite(raw_lat)) else 0

        discord_stats = {
            "online": bool(bot and bot.is_ready()),
            "latency_ms": latency_ms,
            "guilds": len(bot.guilds) if bot else 0,
            "users": sum((g.member_count or 0) for g in bot.guilds) if bot else 0,
            "uptime_formatted": cls._format_uptime(uptime_seconds),
            "uptime_seconds": uptime_seconds,
            "shard_id": getattr(bot, "shard_id", 0) or 0,
        }

        # 2. AI & Token Telemetry (desde NLPService o fallback persistente)
        ai_stats = {}
        if bot and hasattr(bot, "nlp_service") and bot.nlp_service:
            ai_stats = bot.nlp_service.get_telemetry()
        else:
            # Fallback a archivo de telemetría persistida si existe
            persisted = {}
            json_path = os.path.join(BASE_DIR, "data", "ai_telemetry.json")
            if os.path.exists(json_path):
                try:
                    with open(json_path, "r", encoding="utf-8") as f:
                        persisted = json.load(f)
                except Exception:
                    pass

            ds_data = persisted.get("deepseek", {})
            ds_p = ds_data.get("prompt_tokens", 0)
            ds_c = ds_data.get("completion_tokens", 0)
            ds_cost = round((ds_p * 0.00000015) + (ds_c * 0.00000060), 6)

            gem_data = persisted.get("gemini", {})
            groq_data = persisted.get("groq", {})
            op_data = persisted.get("openrouter", {})

            raw_credit = os.getenv("DEEPSEEK_CREDIT_BALANCE", "").strip()
            credit_balance = float(raw_credit) if raw_credit else None

            total_prompt = (
                ds_p
                + gem_data.get("prompt_tokens", 0)
                + groq_data.get("prompt_tokens", 0)
                + op_data.get("prompt_tokens", 0)
            )
            total_compl = (
                ds_c
                + gem_data.get("completion_tokens", 0)
                + groq_data.get("completion_tokens", 0)
                + op_data.get("completion_tokens", 0)
            )

            ai_stats = {
                "routing_mode": os.getenv("AI_ROUTING_MODE", "auto"),
                "uptime_seconds": uptime_seconds,
                "estimated_cost_usd": ds_cost,
                "credit_balance": credit_balance,
                "prompt_ratio": round(total_prompt / max(1, total_compl), 1),
                "deepseek": {
                    "model": (os.getenv("DEEPSEEK_MODEL") or "deepseek-flash").strip(),
                    "healthy": None,
                    "cooldown_remaining": 0,
                    "requests": ds_data.get("requests", 0),
                    "prompt_tokens": ds_p,
                    "completion_tokens": ds_c,
                    "total_tokens": ds_p + ds_c,
                    "avg_latency_ms": None,
                    "cost_usd": ds_cost,
                    "errors": ds_data.get("errors", 0),
                },
                "gemini": {
                    "model": os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip(),
                    "healthy": None,
                    "cooldown_remaining": 0,
                    "requests": gem_data.get("requests", 0),
                    "prompt_tokens": gem_data.get("prompt_tokens", 0),
                    "completion_tokens": gem_data.get("completion_tokens", 0),
                    "total_tokens": gem_data.get("prompt_tokens", 0) + gem_data.get("completion_tokens", 0),
                    "avg_latency_ms": None,
                    "errors": gem_data.get("errors", 0),
                },
                "groq": {
                    "model": (os.getenv("GROQ_MODEL") or "openai/gpt-oss-120b").strip(),
                    "fallback_model": (os.getenv("GROQ_MODEL_FALLBACK") or "openai/gpt-oss-20b").strip(),
                    "healthy": None,
                    "cooldown_remaining": 0,
                    "requests": groq_data.get("requests", 0),
                    "prompt_tokens": groq_data.get("prompt_tokens", 0),
                    "completion_tokens": groq_data.get("completion_tokens", 0),
                    "total_tokens": groq_data.get("prompt_tokens", 0) + groq_data.get("completion_tokens", 0),
                    "avg_latency_ms": None,
                    "errors": groq_data.get("errors", 0),
                },
                "openrouter": {
                    "model": (os.getenv("OPENROUTER_MODEL") or "openrouter/free").strip(),
                    "healthy": None,
                    "cooldown_remaining": 0,
                    "requests": op_data.get("requests", 0),
                    "prompt_tokens": op_data.get("prompt_tokens", 0),
                    "completion_tokens": op_data.get("completion_tokens", 0),
                    "total_tokens": op_data.get("prompt_tokens", 0) + op_data.get("completion_tokens", 0),
                    "avg_latency_ms": None,
                    "errors": op_data.get("errors", 0),
                },
                "recent_interactions": [],
            }

        # Spec-017: consumo de IA por servidor (hoy, UTC)
        try:
            from services.ai_budget import ai_budget

            names = {g.id: g.name for g in (bot.guilds if bot else [])}
            top = ai_budget.top_servers(10)
            for row in top:
                row["name"] = names.get(int(row["server_id"]), row["server_id"])
            ai_stats = dict(ai_stats or {})
            ai_stats["top_servers_today"] = top
            top_users = ai_budget.top_users(10)
            for row in top_users:
                u = bot.get_user(int(row["user_id"])) if bot else None
                row["name"] = (u.display_name if u else None) or row["user_id"]
            ai_stats["top_users_today"] = top_users
            ai_stats["budget_day"] = ai_budget.day
            ai_stats["supporters"] = ai_budget.supporter_stats()  # Spec-031
        except Exception:
            pass

        # Spec-025: datos de hoy, nombres de servidor en el feed y si los datos son en vivo
        ai_stats = dict(ai_stats or {})
        ai_stats["live"] = bool(bot and getattr(bot, "nlp_service", None))
        try:
            from services.ai_budget import ai_budget

            ai_stats["today"] = ai_budget.today_totals()
        except Exception:
            ai_stats["today"] = None
        names = {str(g.id): g.name for g in (bot.guilds if bot else [])}
        feed = []
        for item in ai_stats.get("recent_interactions") or []:
            item = dict(item)
            sid = item.get("server_id")
            item["server"] = names.get(str(sid)) if sid else None
            item.pop("server_id", None)
            feed.append(item)
        ai_stats["recent_interactions"] = feed

        # 3. Database & Memory Telemetry
        turso_online = TursoClient.is_available()
        cache_size = 0
        buffer_size = 0
        if bot and hasattr(bot, "user_repo") and bot.user_repo:
            cache_size = len(getattr(bot.user_repo, "_cache", {}))
            buffer_size = len(getattr(bot.user_repo, "_log_buffer", []))

        db_stats = {
            "turso_online": turso_online,
            "turso_status": (
                "DEV LOCAL (dalet_dev.db, Turso sin tocar)"
                if not __import__("config").turso_enabled()
                else ("ONLINE (libSQL HTTP Pipeline)" if turso_online else "STANDBY (Fallback Activo)")
            ),
            "sqlite_status": "OPERATIONAL (WAL Mode)",
            "cache_items": cache_size,
            "log_buffer_size": buffer_size,
            "log_buffer_max": 20,
        }

        # Spec-025: estado actual + historial de 24 h de cada servicio, en el orden en que se muestran
        bot_user = getattr(bot, "user", None) if bot else None
        discord_stats["name"] = getattr(bot_user, "display_name", None) or "Dalet"
        try:
            discord_stats["avatar_url"] = str(bot_user.display_avatar.url) if bot_user else None
        except Exception:
            discord_stats["avatar_url"] = None

        status = [
            {
                "key": "discord",
                "name": "Discord gateway",
                "state": ("up" if discord_stats["online"] else "down") if bot else None,
                "detail": f"{latency_ms} ms" if discord_stats["online"] else "offline",
            },
            {
                "key": "turso",
                "name": "Turso",
                "state": None
                if not bot
                else ("up" if turso_online else ("off" if not config.turso_enabled() else "degraded")),
                "detail": "local SQLite (dev)"
                if not config.turso_enabled()
                else ("online" if turso_online else "fallback to SQLite"),
            },
        ]
        for key, label in cls.PROVIDERS:
            p = ai_stats.get(key) or {}
            state = cls.provider_state(p)
            if state == "degraded":
                detail = f"cooling down {int(p.get('cooldown_remaining') or 0)}s"
            elif state == "off":
                detail = "no API key"
            elif p.get("avg_latency_ms"):
                detail = f"{p['avg_latency_ms']} ms avg"
            else:
                detail = "ready" if state == "up" else "no data"
            status.append({"key": key, "name": label, "state": state, "detail": detail})
        for row in status:
            row["history"] = health_history.strip(row["key"], now)

        return {
            "timestamp": int(now),
            "env": "dev" if config.IS_DEV else "prod",
            "discord": discord_stats,
            "ai": ai_stats,
            "db": db_stats,
            "status": status,
            "tokens_per_hour": health_history.tokens_per_hour(now),
            "commands": cls.get_command_usage(days=7, limit=10),
            "discord_http": cls._discord_http_snapshot(),
        }

    @staticmethod
    def _discord_http_snapshot() -> dict:
        try:
            from services.discord_http_stats import snapshot

            return snapshot()
        except Exception:
            return {}

    @classmethod
    def _command_usage_from_turso(cls, days: int, limit: int) -> dict | None:
        """Comandos más usados desde CommandStatsDaily (Turso). None si no hay Turso o no hay datos."""
        if not TursoClient.is_available():
            return None
        since = f"-{int(days)} days"
        try:
            rows = cls._execute_query(
                "SELECT CommandName AS name, SUM(Uses) AS uses, SUM(Failures) AS failed "
                "FROM CommandStatsDaily WHERE Day >= date('now', ?) GROUP BY CommandName ORDER BY uses DESC",
                (since,),
            )
        except Exception as e:
            logger.debug(f"No se pudo leer CommandStatsDaily: {e}")
            return None
        if not rows:
            return None
        top = [
            {"name": r.get("name"), "uses": int(r.get("uses") or 0), "failed": int(r.get("failed") or 0), "users": None}
            for r in rows
        ]
        return {
            "days": days,
            "total": sum(r["uses"] for r in top),
            "failed": sum(r["failed"] for r in top),
            "top": top[: int(limit)],
            "source": "turso",
        }

    @classmethod
    def get_command_usage(cls, days: int = 7, limit: int = 10) -> dict:
        """
        Spec-026: comandos más usados en los últimos `days` días (tabla local CommandUsage).

        CommandUsage vive solo en SQLite local (no en Turso), así que se consulta directo
        el archivo de este entorno (dalet_local.db en prod, dalet_dev.db en dev).
        """
        from database.sqlite_manager import DB_PATH

        # Spec-034 fase 3: primero el resumen diario de Turso (sobrevive a los deploys).
        persisted = cls._command_usage_from_turso(days, limit)
        if persisted:
            return persisted

        empty = {"days": days, "total": 0, "failed": 0, "top": []}
        if not os.path.exists(DB_PATH):
            return empty
        since = f"-{int(days)} days"
        try:
            conn = sqlite3.connect(DB_PATH, timeout=3.0)
            try:
                conn.row_factory = sqlite3.Row
                cur = conn.cursor()
                cur.execute(
                    "SELECT COUNT(*) AS total, COALESCE(SUM(CASE WHEN Success = 0 THEN 1 ELSE 0 END), 0) AS failed "
                    "FROM CommandUsage WHERE ExecutedAt >= datetime('now', ?)",
                    (since,),
                )
                head = cur.fetchone()
                cur.execute(
                    "SELECT CommandName AS name, COUNT(*) AS uses, "
                    "SUM(CASE WHEN Success = 0 THEN 1 ELSE 0 END) AS failed, "
                    "COUNT(DISTINCT CASE WHEN UserID != 0 THEN UserID END) AS users "
                    "FROM CommandUsage WHERE ExecutedAt >= datetime('now', ?) "
                    "GROUP BY CommandName ORDER BY uses DESC LIMIT ?",
                    (since, int(limit)),
                )
                top = [dict(r) for r in cur.fetchall()]
            finally:
                conn.close()
        except Exception as e:
            logger.debug(f"No se pudo leer CommandUsage: {e}")
            return empty
        return {
            "days": days,
            "total": int(head["total"] or 0) if head else 0,
            "failed": int(head["failed"] or 0) if head else 0,
            "top": top,
        }

    @staticmethod
    def _format_uptime(seconds: int) -> str:
        """Formatea segundos en una cadena legible d h m s."""
        d = seconds // 86400
        h = (seconds % 86400) // 3600
        m = (seconds % 3600) // 60
        s = seconds % 60
        parts = []
        if d > 0:
            parts.append(f"{d}d")
        if h > 0:
            parts.append(f"{h}h")
        if m > 0:
            parts.append(f"{m}m")
        parts.append(f"{s}s")
        return " ".join(parts)

    @classmethod
    def get_dashboard_html(cls) -> str:
        """Retorna el contenido HTML del Dashboard desde su plantilla estática ui/templates/dashboard.html."""
        # En modo local/desarrollo siempre recarga el HTML si fue modificado
        template_path = os.path.join(BASE_DIR, "ui", "templates", "dashboard.html")
        static_dir = os.path.join(BASE_DIR, "ui", "static")
        try:
            with open(template_path, "r", encoding="utf-8") as f:
                html = f.read()
            # Spec-025: CSS y JS viven en ui/static/ para que los diffs sean legibles, pero se
            # incrustan aquí para servir una sola respuesta (sin rutas estáticas nuevas en Flask).
            with open(os.path.join(static_dir, "dashboard.css"), "r", encoding="utf-8") as f:
                html = html.replace("/*__DASHBOARD_CSS__*/", f.read())
            with open(os.path.join(static_dir, "dashboard.js"), "r", encoding="utf-8") as f:
                html = html.replace("/*__DASHBOARD_JS__*/", f.read())
            cls._html_cache = html
            return html
        except Exception as e:
            logger.error(f"Error cargando plantilla de Dashboard en {template_path}: {e}")
            if cls._html_cache:
                return cls._html_cache
            return "<h1>Error 500: No se pudo cargar el Dashboard</h1>"

    @classmethod
    def get_login_html(cls, message: str = "") -> str:
        """Página de acceso (Spec-033). El mensaje se escapa: puede incluir texto del servidor."""
        import html as html_lib

        template_path = os.path.join(BASE_DIR, "ui", "templates", "dashboard_login.html")
        try:
            with open(template_path, "r", encoding="utf-8") as f:
                page = f.read()
        except Exception as e:
            logger.error(f"Error cargando plantilla de login en {template_path}: {e}", exc_info=e)
            page = (
                '<!DOCTYPE html><html><body><form method="post" action="/login">'
                '<p>__MESSAGE__</p><input type="password" name="password" required>'
                '<button type="submit">Log in</button></form></body></html>'
            )
        msg = f'<p class="msg" role="alert">{html_lib.escape(message)}</p>' if message else ""
        return page.replace("__MESSAGE__", msg)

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

    ALLOWED_DASHBOARD_TABLES = frozenset(
        {
            "Users",
            "UserPersonas",
            "UserMemories",
            "Messages",
            "ModerationConfig",
            "ModActions",
            "Feedbacks",
            "PersonaInsights",
            "OsuAccounts",
            "OsuServerLinks",
            "OsuHistory",
        }
    )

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
