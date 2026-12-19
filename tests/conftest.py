import asyncio
import threading


def _stop_aiosqlite(conn):
    """Detiene de forma síncrona el hilo worker de una conexión aiosqlite (sin event loop)."""
    if conn is None:
        return
    try:
        conn.stop()  # encola close() del sqlite3 y la parada del hilo worker
        worker = getattr(conn, "_thread", None)
        if worker is not None and worker.is_alive():
            worker.join(timeout=5)
    except Exception:
        pass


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

        _stop_aiosqlite(getattr(SQLiteManager, "_connection", None))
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

    monkeypatch.setattr(
        dalet_usage, "_shared", dalet_usage.DaletUsageService(repo=_NullUsageRepo(), milestone_repo=object())
    )
    yield


@pytest.fixture(scope="session")
def _sqlite_test_dir(tmp_path_factory):
    return tmp_path_factory.mktemp("sqlite")


@pytest.fixture(autouse=True)
def _isolate_sqlite_manager(monkeypatch, _sqlite_test_dir, request):
    """Cada test arranca con un SQLiteManager limpio, sobre una base temporal.

    SQLiteManager guarda en la clase una conexión aiosqlite y un asyncio.Lock. Los tests usan
    asyncio.run(), que crea y cierra un event loop distinto por test, así que sin esto un test
    heredaba la conexión y el lock que otro test dejó atados a un loop ya cerrado (y además
    escribía en el dalet_local.db real). Si ese lock quedaba tomado, el siguiente
    `async with SQLiteManager._lock` esperaba para siempre: el CI colgado sin error.
    """
    from database import sqlite_manager as sm

    S = sm.SQLiteManager
    monkeypatch.setattr(sm, "DB_PATH", str(_sqlite_test_dir / f"t{abs(hash(request.node.nodeid))}.db"))
    monkeypatch.setattr(S, "_connection", None)
    monkeypatch.setattr(S, "_initialized", False)
    monkeypatch.setattr(S, "_lock", asyncio.Lock())
    yield
    _stop_aiosqlite(S._connection)
