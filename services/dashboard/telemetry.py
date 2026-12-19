"""Telemetría completa para /api/telemetry y uso de comandos (Spec-034 fase 4: DashboardService partido en mixins)."""

import json
import math
import os
import sqlite3
import time

import config
from database.turso_client import TursoClient
from services.dashboard.common import BASE_DIR, logger
from services.health_history import health_history


class DashboardTelemetry:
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
