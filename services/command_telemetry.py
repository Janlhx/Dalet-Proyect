"""
Spec-026: telemetría de uso de comandos.

Registra cada comando (slash `/x` y prefijo `d.x`) en la tabla local CommandUsage
para saber qué se usa de verdad. Es "fire-and-forget": el registro corre en una
tarea aparte, nunca hace esperar al comando y cualquier error se traga aquí.

Privacidad: si el usuario hizo optout (o el servidor apagó la memoria), se guarda
la fila sin identidad (UserID = 0, UserName = NULL). Solo queda "alguien usó /x".
"""
import asyncio
import logging

logger = logging.getLogger("dalet.services.command_telemetry")

# Referencias fuertes a las tareas en vuelo: asyncio solo guarda referencias débiles,
# y una tarea sin referencia puede ser recolectada antes de terminar.
_pending: set[asyncio.Task] = set()


def slash_name(command) -> str | None:
    name = getattr(command, "qualified_name", None)
    return f"/{name}" if name else None


def prefix_name(command) -> str | None:
    name = getattr(command, "qualified_name", None)
    return f"d.{name}" if name else None


async def record_command(
    analytics_repo,
    command_name: str,
    user,
    server_id: int | None,
    channel_id: int | None,
    success: bool,
) -> None:
    """Escribe una fila en CommandUsage respetando la privacidad del usuario."""
    from services.privacy_service import privacy

    user_id = int(getattr(user, "id", 0) or 0)
    user_name = str(user) if user is not None else None
    try:
        allowed = await privacy.can_store(user_id, server_id)
    except Exception:
        allowed = True
    if not allowed:
        user_id, user_name = 0, None

    await analytics_repo.log_command(
        command_name=command_name,
        user_id=user_id,
        user_name=user_name,
        server_id=int(server_id or 0),
        channel_id=int(channel_id or 0),
        success=success,
    )


def track_command(bot, command_name: str | None, user, server_id, channel_id, success: bool = True) -> None:
    """Agenda el registro sin esperar. Nunca lanza excepciones al comando que lo llama."""
    repo = getattr(bot, "analytics_repo", None)
    if not command_name or repo is None:
        return

    async def _run():
        try:
            await record_command(repo, command_name, user, server_id, channel_id, success)
        except Exception as e:
            logger.debug(f"No se pudo registrar el uso de {command_name}: {e}")

    try:
        task = asyncio.get_running_loop().create_task(_run())
    except RuntimeError:
        return  # sin loop activo (p. ej. en un contexto síncrono): no registrar
    _pending.add(task)
    task.add_done_callback(_pending.discard)
