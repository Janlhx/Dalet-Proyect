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
