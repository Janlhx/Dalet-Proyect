import asyncio
import logging
import os
import time

import libsql_client
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger("dalet.database.turso")

class TursoClient:
    _client = None
    _db_available = False
    _retry_after = 0.0

    @classmethod
    def get_client(cls):
        """
        Devuelve el cliente de Turso. Si la BD no está disponible, devuelve None.
        NUNCA lanza excepciones — el bot sigue funcionando sin BD.
        """
        # Si el cliente ya existe y está disponible, devolverlo
        if cls._client is not None and cls._db_available:
            return cls._client

        # Si estamos en periodo de espera por error previo, no intentar
        if time.time() < cls._retry_after:
            return None

        # Spec-015: en DALET_ENV=dev no se toca la BD de producción. En su lugar, los repositorios
        # usan un archivo SQLite local (dalet_dev.db) con el mismo esquema, para que memoria,
        # vínculos de osu!, privacidad, etc. funcionen igual que en producción.
        import config
        if not config.turso_enabled():
            try:
                from libsql_client.sqlite3_utils import Sqlite3Client
                path = config.dev_db_path()
                _init_dev_schema(path)
                cls._client = Sqlite3Client(path)
                cls._db_available = True
                logger.info(f"[DEV] Turso desactivado: usando base local {path}")
            except Exception as e:
                cls._client = None
                cls._db_available = False
                cls._retry_after = time.time() + 3600
                logger.error(f"[DEV] No se pudo abrir la base local de desarrollo: {e}")
            return cls._client

        # Obtener variables de entorno (soporta varios nombres comunes)
        turso_url = (
            os.getenv("TURSO_URL") or 
            os.getenv("TURSO_DATABASE_URL") or 
            os.getenv("LIBSQL_URL")
        )
        turso_token = (
            os.getenv("TURSO_AUTH_TOKEN") or 
            os.getenv("TURSO_TOKEN") or 
            os.getenv("LIBSQL_AUTH_TOKEN")
        )

        if not turso_url:
            cls._client = None
            cls._db_available = False
            cls._retry_after = time.time() + 60
            logger.error("No se encontró TURSO_URL en las variables de entorno. El bot funcionará en modo offline.")
            return None

        # Convertir libsql:// a https:// para usar el API HTTP de Turso en lugar de WebSockets (evita WSS 400 Bad Request)
        if turso_url.startswith("libsql://"):
            turso_url = turso_url.replace("libsql://", "https://", 1)

        try:
            # Si el cliente existe pero no está disponible (ej. conexión perdida), cerrarlo primero
            if cls._client is not None:
                cls.close()

            logger.info(f"Initializing Turso client ({turso_url})...")
            cls._client = libsql_client.create_client(
                url=turso_url,
                auth_token=turso_token
            )
            cls._db_available = True
            logger.info("Turso client initialized successfully.")
        except Exception as e:
            cls._client = None
            cls._db_available = False
            cls._retry_after = time.time() + 120
            logger.error(f"Failed to initialize Turso client: {e}. Bot in OFFLINE mode for 2 min.")

        return cls._client

    @classmethod
    def is_available(cls):
        """Devuelve True si la BD está conectada y disponible."""
        return cls._db_available and cls._client is not None

    @classmethod
    def close(cls):
        if cls._client:
            try:
                res = cls._client.close()
                if asyncio.iscoroutine(res):
                    try:
                        loop = asyncio.get_running_loop()
                        loop.create_task(res)
                    except RuntimeError:
                        asyncio.run(res)
            except Exception:
                pass
            cls._client = None
            cls._db_available = False
            logger.info("Turso client closed.")

    @classmethod
    async def aclose(cls):
        if cls._client:
            try:
                res = cls._client.close()
                if asyncio.iscoroutine(res):
                    await res
            except Exception:
                pass
            cls._client = None
            cls._db_available = False
            logger.info("Turso client closed.")

def _init_dev_schema(path: str) -> None:
    """Crea en la base local de desarrollo las tablas que en producción viven en Turso."""
    import glob
    import sqlite3
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    conn = sqlite3.connect(path, timeout=10)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        for script in sorted(glob.glob(os.path.join(base, "sql", "turso", "*.sql"))):
            with open(script, "r", encoding="utf-8") as f:
                for stmt in f.read().split(";"):
                    if stmt.strip():
                        try:
                            conn.execute(stmt)
                        except sqlite3.Error:
                            pass
        conn.commit()
    finally:
        conn.close()


async def get_db():
    """Devuelve el cliente. Puede devolver None si la BD no está disponible."""
    # Envolver en corutina para mantener compatibilidad con las partes asíncronas
    return TursoClient.get_client()
