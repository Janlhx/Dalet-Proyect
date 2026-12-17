"""
Spec-015: configuración de entorno (prod / dev).

DALET_ENV=dev arranca un bot de pruebas separado:
- usa DISCORD_TOKEN_DEV en vez de DISCORD_TOKEN
- prefijo `dd.` (para no chocar con el bot de producción)
- sincroniza slash commands solo en DEV_GUILD_ID (instantáneo, sin sync global)
- no escribe en Turso: todo (incluida la memoria) va a SQLite local (dalet_dev.db) salvo DALET_DEV_USE_TURSO=1
"""

import os

from dotenv import load_dotenv

load_dotenv()

DALET_ENV = (os.getenv("DALET_ENV") or "prod").strip().lower()
IS_DEV = DALET_ENV == "dev"

PROD_PREFIXES = ("d.", "D.")
DEV_PREFIXES = ("dd.", "DD.", "Dd.")
COMMAND_PREFIXES = DEV_PREFIXES if IS_DEV else PROD_PREFIXES
# Prefijos que el chat y el logger deben ignorar siempre (incluye ambos entornos)
ALL_BOT_PREFIXES = DEV_PREFIXES + PROD_PREFIXES


def get_discord_token() -> str | None:
    if IS_DEV:
        return os.getenv("DISCORD_TOKEN_DEV")
    return os.getenv("DISCORD_TOKEN")


def token_env_name() -> str:
    return "DISCORD_TOKEN_DEV" if IS_DEV else "DISCORD_TOKEN"


def get_dev_guild_id() -> int | None:
    raw = (os.getenv("DEV_GUILD_ID") or "").strip()
    return int(raw) if raw.isdigit() else None


def turso_enabled() -> bool:
    """En dev, Turso queda apagado por defecto para no tocar datos de producción."""
    if IS_DEV:
        return os.getenv("DALET_DEV_USE_TURSO", "").strip() == "1"
    return True


def sqlite_filename() -> str:
    return "dalet_dev.db" if IS_DEV else "dalet_local.db"


def dev_db_path() -> str:
    """Ruta absoluta de la base local que sustituye a Turso en DALET_ENV=dev."""
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), sqlite_filename())
