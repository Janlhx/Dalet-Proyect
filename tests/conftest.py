import threading


def pytest_sessionfinish(session, exitstatus):
    """Cierra conexiones pendientes de SQLiteManager y matplotlib al finalizar pytest para evitar hilos colgados."""
    try:
        import matplotlib.pyplot as plt
        plt.close("all")
    except Exception:
        pass

    # No usar un event loop nuevo aquí: el asyncio.Lock de SQLiteManager y la conexión aiosqlite
    # quedaron atados al loop de un test que ya cerró, y `await SQLiteManager.close()` se queda
    # esperando para siempre (CI colgado tras el 100%). Se detiene el hilo de aiosqlite de forma síncrona.
    try:
        from database.sqlite_manager import SQLiteManager
        conn = getattr(SQLiteManager, "_connection", None)
        if conn is not None:
            try:
                conn.stop()  # encola close() del sqlite3 y la parada del hilo worker
                worker = getattr(conn, "_thread", None)
                if worker is not None and worker.is_alive():
                    worker.join(timeout=5)
            except Exception:
                pass
            SQLiteManager._connection = None
            SQLiteManager._initialized = False
    except Exception:
        pass

    for t in threading.enumerate():
        if t is not threading.main_thread() and t.is_alive() and not t.daemon:
            print(f"[conftest] Hilo non-daemon aún vivo al cerrar pytest: {t.name}")


import pytest


class _NullUsageRepo:
    """Repo vacío para los logros "Con Dalet": ningún test toca Turso por la telemetría de comandos."""

    async def _none(self, *a, **k):
        return None

    get_usage = set_usage = get_state = set_state = _none

    async def unlock(self, *a, **k):
        return False

    async def list_for_user(self, *a, **k):
        return []

    async def code_counts(self, *a, **k):
        return {}

    async def count_usage_keys(self, *a, **k):
        return 0

    usage_users = count_usage_keys

    async def has_bancho_link(self, *a, **k):
        return False

    has_chat_history = has_bancho_link


@pytest.fixture(autouse=True)
def _isolate_dalet_usage(monkeypatch):
    from services import dalet_usage
    monkeypatch.setattr(dalet_usage, "_shared", dalet_usage.DaletUsageService(repo=_NullUsageRepo(), milestone_repo=object()))
    yield
