import asyncio
import hmac
import logging
import os
import signal
import sys
from datetime import timedelta
from functools import wraps
from threading import Thread
from urllib.parse import urlparse

import discord
from discord.ext import commands
from dotenv import load_dotenv
from flask import Flask, Response, jsonify, redirect, request, session

import config
from database.sqlite_manager import SQLiteManager
from database.turso_client import TursoClient
from services import dashboard_auth
from services.dashboard_service import DashboardService

# --- Configuración de Logging ---
file_handler = logging.FileHandler("dalet.log", encoding='utf-8')
stream_handler = logging.StreamHandler(sys.stdout)

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[stream_handler, file_handler],
)
# httpx registra cada URL de petición en INFO; subirlo a WARNING evita que se filtren
# parámetros sensibles en los logs (defensa en profundidad: las claves ya van en headers).
for _noisy in ("httpx", "httpcore"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)
logger = logging.getLogger("dalet.main")

# --- Carga de Configuración ---
load_dotenv()

DISCORD_TOKEN = config.get_discord_token()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
DASHBOARD_SECRET = (os.getenv("DASHBOARD_SECRET") or "").strip()


def validate_environment() -> None:
    """Valida la presencia de credenciales críticas en el inicio (fail-fast)."""
    missing = []
    if not config.get_discord_token():
        missing.append(config.token_env_name())
    if config.IS_DEV and not config.get_dev_guild_id():
        logger.warning(
            "[DEV] DEV_GUILD_ID no definido: los slash commands se sincronizarán globalmente (puede tardar)."
        )
    if not os.getenv("GEMINI_API_KEY") and not os.getenv("OPENROUTER_API_KEY"):
        missing.append("GEMINI_API_KEY o OPENROUTER_API_KEY")

    if missing:
        logger.critical(f"[FAIL-FAST] No se puede iniciar Dalet. Variables críticas ausentes: {', '.join(missing)}")
        sys.exit(1)


def _check_secret_constant_time(candidate: str, expected: str) -> bool:
    """Compara dos secretos en tiempo constante usando hmac.compare_digest."""
    return dashboard_auth.constant_time_equals(candidate, expected)


def _dev_open() -> bool:
    return os.getenv("DALET_DEV_MODE", "").strip() == "1"


def _has_valid_session() -> bool:
    """La cookie firmada vale solo si se creó con la contraseña actual."""
    secret = (DASHBOARD_SECRET or "").strip()
    if not secret or not session.get("dash_ok"):
        return False
    expected = dashboard_auth.secret_fingerprint(app.secret_key, secret)
    return hmac.compare_digest(str(session.get("dash_fp", "")), expected)


def _has_valid_header(secret: str) -> bool:
    """Para scripts (curl): la clave va en una cabecera, nunca en la URL."""
    auth_header = request.headers.get("Authorization", "").strip()
    if auth_header.startswith("Bearer ") and _check_secret_constant_time(auth_header.split(" ", 1)[1].strip(), secret):
        return True
    return _check_secret_constant_time(request.headers.get("X-Dashboard-Secret", "").strip(), secret)


def require_dashboard_auth(f):
    """
    Protege los endpoints /api del Dashboard. Permite acceso si:
    - DASHBOARD_SECRET no está configurado y DALET_DEV_MODE=1 (solo desarrollo local).
    - Hay una sesión válida (cookie creada en /login).
    - Se envía 'Authorization: Bearer <secret>' o 'X-Dashboard-Secret: <secret>'.
    El parámetro '?key=' ya NO se acepta: filtraba la clave en historial y logs.
    """

    @wraps(f)
    def decorated_function(*args, **kwargs):
        active_secret = (DASHBOARD_SECRET or "").strip()
        if not active_secret:
            if _dev_open():
                return f(*args, **kwargs)
            return jsonify(
                {
                    "error": "Service Unavailable",
                    "message": "DASHBOARD_SECRET no configurado. Endpoint deshabilitado por seguridad (usa DALET_DEV_MODE=1 solo en desarrollo local).",
                }
            ), 503

        if _has_valid_session() or _has_valid_header(active_secret):
            return f(*args, **kwargs)

        return jsonify({"error": "Unauthorized", "message": "Acceso restringido. Inicia sesión en /login."}), 401

    return decorated_function


# --- Servidor Web (Dashboard & Health Check) ---
app = Flask(__name__)
app.secret_key = dashboard_auth.session_signing_key(DASHBOARD_SECRET)
app.config.update(
    SESSION_COOKIE_NAME=dashboard_auth.SESSION_COOKIE_NAME,
    SESSION_COOKIE_HTTPONLY=True,  # el JavaScript de la página no puede leerla
    SESSION_COOKIE_SAMESITE="Strict",  # otros sitios no pueden usarla
    # Solo por HTTPS. En local (http://localhost) se puede apagar con DALET_DEV_MODE=1.
    SESSION_COOKIE_SECURE=not _dev_open(),
    PERMANENT_SESSION_LIFETIME=timedelta(hours=dashboard_auth.SESSION_HOURS),
)
# Werkzeug escribe cada petición con su URL completa en INFO; lo bajamos a WARNING
# para que ninguna URL antigua con ?key= termine en los logs de Render.
logging.getLogger("werkzeug").setLevel(logging.WARNING)


@app.after_request
def apply_security_headers(response):
    """Inyecta cabeceras HTTP de seguridad estándar (OWASP) en todas las respuestas."""
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    # same-origin: el Referer/Origin solo viaja dentro de este sitio (nunca a otros), y así el
    # navegador manda un Origin real en el POST de /login en vez de "null".
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["X-Permitted-Cross-Domain-Policies"] = "none"
    if request.path.startswith("/api/") or request.path in ("/", "/dashboard", "/login"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return response


@app.before_request
def drop_legacy_key_param():
    """Marcadores viejos con ?key=: se ignora la clave y se manda al login sin ella en la URL."""
    if "key" in request.args and not request.path.startswith("/api/"):
        return redirect("/login", code=302)
    return None


def _same_origin_post() -> bool:
    """Si el navegador manda Origin, tiene que ser este mismo sitio (anti-CSRF básico)."""
    origin = request.headers.get("Origin")
    if origin == "null":
        # Con Referrer-Policy estricta, algunos navegadores mandan "Origin: null" incluso en un POST
        # del propio sitio. Ahí manda Sec-Fetch-Site, que el navegador fija y una web ajena no puede falsear.
        return request.headers.get("Sec-Fetch-Site") == "same-origin"
    if not origin:
        return True
    return urlparse(origin).netloc == request.host


def _login_page(message: str = "", status: int = 200):
    return Response(DashboardService.get_login_html(message), status=status, mimetype="text/html")


@app.route('/login', methods=["GET", "POST"])
def login():
    """Formulario de acceso: la contraseña viaja en el cuerpo del POST, no en la URL."""
    secret = (DASHBOARD_SECRET or "").strip()
    if request.method == "GET":
        if not secret:
            return _login_page("DASHBOARD_SECRET no está configurado en el servidor: el login está desactivado.", 503)
        if _has_valid_session():
            return redirect("/dashboard", code=302)
        return _login_page()

    if not _same_origin_post():
        return _login_page("Petición rechazada.", 403)
    if not secret:
        return _login_page("DASHBOARD_SECRET no está configurado en el servidor: el login está desactivado.", 503)

    ip = dashboard_auth.client_ip(request.remote_addr, request.headers.get("X-Forwarded-For"))
    wait = dashboard_auth.login_limiter.retry_after(ip)
    if wait:
        resp = _login_page(f"Demasiados intentos. Prueba otra vez en {max(1, wait // 60)} min.", 429)
        resp.headers["Retry-After"] = str(wait)
        return resp

    password = request.form.get("password", "")
    if not _check_secret_constant_time(password.strip(), secret):
        dashboard_auth.login_limiter.record_failure(ip)
        logger.warning("[Dashboard] Login fallido desde %s", ip)  # nunca se registra la clave
        return _login_page("Contraseña incorrecta.", 401)

    dashboard_auth.login_limiter.record_success(ip)
    session.clear()  # sesión nueva tras el login (evita fijación de sesión)
    session.permanent = True
    session["dash_ok"] = True
    session["dash_fp"] = dashboard_auth.secret_fingerprint(app.secret_key, secret)
    return redirect("/dashboard", code=303)


@app.route('/logout', methods=["POST"])
def logout():
    """Cierra la sesión borrando la cookie."""
    if not _same_origin_post():
        return Response("Forbidden", status=403)
    session.clear()
    return redirect("/login", code=303)


@app.route('/')
@app.route('/dashboard')
def home():
    """Sirve la interfaz web del Dashboard; sin sesión manda al login."""
    secret = (DASHBOARD_SECRET or "").strip()
    if secret and not _has_valid_session():
        return redirect("/login", code=302)
    return Response(DashboardService.get_dashboard_html(), mimetype='text/html')


@app.route('/api/telemetry')
@require_dashboard_auth
def api_telemetry():
    """Devuelve métricas en tiempo real en formato JSON."""
    return jsonify(DashboardService.get_full_telemetry())


@app.route('/api/feedbacks')
@require_dashboard_auth
def api_feedbacks():
    """Devuelve los feedbacks enviados por usuarios en formato JSON."""
    return jsonify(DashboardService.get_feedbacks())


@app.route('/api/database/overview')
@require_dashboard_auth
def api_database_overview():
    """Devuelve métricas y conteo de filas de todas las tablas en la base de datos."""
    return jsonify(DashboardService.get_database_overview())


@app.route('/api/database/memories')
@require_dashboard_auth
def api_database_memories():
    """Devuelve recuerdos cognitivos registrados con filtro de búsqueda y paginación."""
    search = request.args.get("q", "").strip()
    try:
        limit = int(request.args.get("limit", 50))
    except ValueError:
        limit = 50
    try:
        offset = int(request.args.get("offset", 0))
    except ValueError:
        offset = 0
    return jsonify(DashboardService.get_memories(search=search, limit=limit, offset=offset))


@app.route('/api/database/mod_actions')
@require_dashboard_auth
def api_database_mod_actions():
    """Devuelve las últimas acciones de moderación registradas."""
    try:
        limit = int(request.args.get("limit", 50))
    except ValueError:
        limit = 50
    return jsonify(DashboardService.get_mod_actions(limit=limit))


@app.route('/health')
@app.route('/ping')
def health():
    """Health check simple para Render."""
    return "OK", 200


@app.route('/terms')
@app.route('/tos')
def terms():
    """Términos de servicio para verificación en Discord."""
    import html as html_lib

    terms_path = os.path.join(os.path.dirname(__file__), "docs", "TERMS_OF_SERVICE.md")
    content = "Terms of Service"
    if os.path.exists(terms_path):
        with open(terms_path, "r", encoding="utf-8") as f:
            content = f.read()
    html = f"""<!DOCTYPE html>
<html lang="es">
<head><meta charset="utf-8"><title>Terms of Service — Dalet</title>
<style>body{{font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background: #121214; color: #e4e4e7; line-height: 1.6; padding: 40px 20px; max-width: 800px; margin: 0 auto;}} pre{{white-space: pre-wrap; font-family: inherit;}} a{{color: #ff69b4;}}</style>
</head><body><pre>{html_lib.escape(content)}</pre></body></html>"""
    return Response(html, mimetype='text/html')


@app.route('/privacy')
def privacy():
    """Política de privacidad para verificación en Discord."""
    import html as html_lib

    privacy_path = os.path.join(os.path.dirname(__file__), "docs", "PRIVACY_POLICY.md")
    content = "Privacy Policy"
    if os.path.exists(privacy_path):
        with open(privacy_path, "r", encoding="utf-8") as f:
            content = f.read()
    html = f"""<!DOCTYPE html>
<html lang="es">
<head><meta charset="utf-8"><title>Privacy Policy — Dalet</title>
<style>body{{font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background: #121214; color: #e4e4e7; line-height: 1.6; padding: 40px 20px; max-width: 800px; margin: 0 auto;}} pre{{white-space: pre-wrap; font-family: inherit;}} a{{color: #ff69b4;}}</style>
</head><body><pre>{html_lib.escape(content)}</pre></body></html>"""
    return Response(html, mimetype='text/html')


def run_flask():
    try:
        port = int(os.getenv("PORT", 8080))
        app.run(host='0.0.0.0', port=port, debug=False, use_reloader=False)
    except Exception as e:
        logger.error(f"Error iniciando Flask: {e}")
        os._exit(1)


def keep_alive():
    t = Thread(target=run_flask, daemon=True)
    t.start()


# --- Carga de Extensiones (Cogs) ---
async def load_extensions(bot):
    logger.info("<<< INICIANDO CARGA DE MÓDULOS >>>")
    script_dir = os.path.dirname(os.path.abspath(__file__))
    handlers_path = os.path.join(script_dir, "handlers")

    if not os.path.exists(handlers_path):
        logger.error("ERROR GRAVE: La carpeta 'handlers' no existe.")
        return

    for filename in os.listdir(handlers_path):
        if filename.endswith(".py") and not filename.startswith("__"):
            module_name = f"handlers.{filename[:-3]}"
            try:
                await bot.load_extension(module_name)
                logger.info(f"[OK] Cargado: {module_name}")
            except Exception as e:
                logger.error(f"[ERROR] Fallo cargando {module_name}: {e}")


# --- Spec-022: espera ante 429 en el login ---
def _login_429_wait(e: "discord.HTTPException", attempt: int) -> float:
    """
    Calcula cuánto esperar tras un 429 al iniciar sesión y deja trazas útiles en el log.

    discord.py ya reintenta por sí mismo los 429 normales de Discord (JSON con retry_after).
    Si un 429 llega hasta aquí en el login, casi siempre es un bloqueo de Cloudflare a la IP
    (error 1015, respuesta HTML), típico en IPs compartidas como las de Render. En ese caso
    reintentar cada pocos minutos solo mantiene la IP "ruidosa": esperamos mucho más.
    """
    import random

    resp = getattr(e, "response", None)
    headers = getattr(resp, "headers", None) or {}
    body = str(getattr(e, "text", "") or "")
    body_low = body.lower()

    retry_after = 0.0
    try:
        retry_after = float(headers.get("Retry-After") or 0)
    except (TypeError, ValueError):
        retry_after = 0.0

    is_cloudflare = (
        "1015" in body or "cloudflare" in body_low or "<html" in body_low or "X-RateLimit-Scope" not in headers
    )

    if is_cloudflare:
        # 15 min, 30 min, 60 min (tope), con 0-20% de jitter extra
        base = min(900 * (2 ** (attempt - 1)), 3600)
        tipo = "Cloudflare/IP bloqueada"
    else:
        # 429 propio de Discord: respetar Retry-After; sin header, 60s por intento con tope de 5 min
        base = retry_after if retry_after > 0 else min(60 * attempt, 300)
        tipo = f"Discord (scope={headers.get('X-RateLimit-Scope')})"

    wait = max(base, retry_after) * random.uniform(1.0, 1.2)
    logger.error(
        f"Rate Limit 429 en login [{tipo}]. Retry-After={headers.get('Retry-After')} "
        f"CF-Ray={headers.get('CF-Ray')} Cuerpo={body[:200]!r}. "
        f"Reintentando en {int(wait)}s (intento {attempt})..."
    )
    return wait


# --- Punto de Entrada Principal ---
async def main():
    # Validación fail-fast temprana antes de levantar servicios
    validate_environment()
    # Spec-018: alertas de errores a Discord (si ALERT_WEBHOOK_URL está definido)
    from services.alerts import install_alerts

    install_alerts(config.DALET_ENV.upper())
    logger.info(
        f"Entorno: {config.DALET_ENV.upper()} | prefijos {list(config.COMMAND_PREFIXES)} | "
        f"Turso {'activo' if config.turso_enabled() else 'desactivado (solo SQLite local)'}"
    )

    # Abrir Flask primero (Render necesita ver el puerto)
    keep_alive()
    logger.info("Health Check iniciado en puerto 8080.")

    retry_count = 0
    while True:
        try:
            # Inicializar Turso client
            TursoClient.get_client()

            from database.repositories.admin_repository import AdminRepository
            from database.repositories.analytics_repository import AnalyticsRepository
            from database.repositories.osu_repository import OsuRepository
            from database.repositories.user_repository import UserRepository
            from services.memory_service import MemoryService
            from services.nlp_service import NLPService
            from services.osu_service import OsuService

            # Gateway Intents optimizados: activamos solo lo necesario y omitimos 'presences'
            # para reducir drásticamente el consumo de RAM y tráfico de WebSocket innecesario
            intents = discord.Intents.default()
            intents.messages = True
            intents.message_content = True
            intents.guilds = True
            intents.members = True

            bot = commands.Bot(command_prefix=list(config.COMMAND_PREFIXES), intents=intents, case_insensitive=True)

            # Contadores globales de rate limit
            bot.global_error_cooldown = 0
            bot.global_consecutive_429s = 0

            # Contador de peticiones HTTP a Discord por ruta y resultado (log cada minuto + dashboard)
            from services.discord_http_stats import install as install_discord_http_stats

            install_discord_http_stats(bot)

            # Semáforo global: máx 6 respuestas de IA generándose en paralelo
            # Evita bursts descontrolados pero permite interacción simultánea en múltiples servidores
            bot.discord_semaphore = asyncio.Semaphore(6)

            # Inyección de dependencias
            bot.user_repo = UserRepository()
            bot.osu_repo = OsuRepository()
            bot.admin_repo = AdminRepository()
            bot.analytics_repo = AnalyticsRepository()

            bot.osu_service = OsuService(
                client_id=int(os.getenv("OSU_CLIENT_ID", 0)), client_secret=os.getenv("OSU_CLIENT_SECRET", "")
            )
            bot.nlp_service = NLPService(
                GEMINI_API_KEY, user_repo=bot.user_repo, osu_service=bot.osu_service, osu_repo=bot.osu_repo
            )
            bot.nlp_service.bot = bot  # para generar sus capacidades desde los comandos reales
            bot.memory_service = MemoryService(bot.user_repo)

            # Registrar referencia de bot para telemetría en tiempo real del Dashboard
            DashboardService.register_bot(bot)

            # flush_task para los logs batch de UserRepo
            flush_task = asyncio.create_task(bot.user_repo._periodic_flush())

            # Check global: bloqueo de canales
            @bot.check
            async def global_block_check(ctx):
                # Pausa global por bloqueo de IP: ningún comando con prefijo responde (silencioso)
                from services.discord_guard import is_paused

                if is_paused(bot):
                    return False

                allowed = ["unlock", "cs", "channelstatus", "status"]
                if ctx.command and ctx.command.name in allowed:
                    return True

                if not TursoClient.is_available():
                    return True  # Sin BD, permitir todo

                try:
                    return not await bot.admin_repo.is_channel_locked(ctx.channel.id)
                except Exception:
                    return True

            # Spec-017: atribuir el consumo de IA de cada comando a su servidor/usuario
            @bot.before_invoke
            async def _set_ai_scope(ctx):
                from services.ai_budget import set_ai_scope

                set_ai_scope(ctx.guild.id if ctx.guild else None, ctx.author.id, ctx.channel.id)

            # --- Manejo de Cierre Elegante ---
            stop_event = asyncio.Event()

            def signal_handler():
                logger.info("Señal de apagado recibida.")
                stop_event.set()

            for sig in (signal.SIGINT, signal.SIGTERM):
                try:
                    asyncio.get_event_loop().add_signal_handler(sig, signal_handler)
                except NotImplementedError:
                    pass  # Windows no soporta add_signal_handler plenamente

            async with bot:
                await load_extensions(bot)

                bot_task = asyncio.create_task(bot.start(DISCORD_TOKEN))
                stop_task = asyncio.create_task(stop_event.wait())

                done, pending = await asyncio.wait([bot_task, stop_task], return_when=asyncio.FIRST_COMPLETED)

                if stop_event.is_set():
                    logger.info("Cerrando sesión de Discord...")
                    await bot.close()
                else:
                    stop_task.cancel()
                    if bot_task.exception():
                        raise bot_task.exception()

                flush_task.cancel()

                # Flush final del buffer de logs antes de cerrar y liberar recursos
                await bot.user_repo.flush_logs()
                # Spec-017: guardar el uso de IA pendiente para que el cupo del día sobreviva al reinicio
                try:
                    from services.ai_budget import ai_budget
                    from services.ai_budget_store import AiBudgetStore

                    await AiBudgetStore().flush(ai_budget)
                except Exception as e:
                    logger.warning(f"No se pudo guardar el presupuesto de IA al apagar: {e}")
                if hasattr(bot, "nlp_service") and bot.nlp_service:
                    await bot.nlp_service.close()
                if hasattr(bot, "osu_service") and bot.osu_service:
                    await bot.osu_service.close()
                await SQLiteManager.close()
                await asyncio.sleep(0.25)  # Permite al conector SSL de aiohttp/discord cerrarse limpiamente
                break  # Fin normal

        except discord.HTTPException as e:
            # Spec-022: si el bot llegó a conectarse, este fallo no es consecutivo -> reiniciar contador
            if 'bot' in locals() and getattr(bot, "user", None) is not None:
                retry_count = 0
            try:
                if 'bot' in locals() and not bot.is_closed():
                    await bot.close()
            except Exception:
                pass

            if e.status == 429:
                retry_count += 1
                wait = _login_429_wait(e, retry_count)
                await asyncio.sleep(wait)
            else:
                logger.error(f"Error de Discord HTTP: {e}")
                break

        except Exception as e:
            logger.error(f"Error inesperado: {e}", exc_info=True)
            if 'bot' in locals() and getattr(bot, "user", None) is not None:
                retry_count = 0
            await asyncio.sleep(10)
            retry_count += 1
            if retry_count > 5:
                logger.critical("Demasiados errores consecutivos. Deteniendo.")
                break

        finally:
            logger.info("Cerrando pools de base de datos...")
            await TursoClient.aclose()
            await SQLiteManager.close()
            logger.info("Apagado completo.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
