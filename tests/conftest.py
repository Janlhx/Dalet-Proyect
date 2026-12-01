import asyncio
import threading


def pytest_sessionfinish(session, exitstatus):
    """Cierra conexiones pendientes de SQLiteManager y matplotlib al finalizar pytest para evitar hilos colgados."""
    try:
        import matplotlib.pyplot as plt
        plt.close("all")
    except Exception:
        pass

    try:
        from database.sqlite_manager import SQLiteManager
        conn = getattr(SQLiteManager, "_connection", None)
        if conn is not None:
            try:
                loop = asyncio.new_event_loop()
                loop.run_until_complete(SQLiteManager.close())
                loop.close()
            except Exception:
                # Si el loop original ya cerró y aiosqlite quedó huérfano, marcar hilo como daemon / limpiar referencia
                SQLiteManager._connection = None
                SQLiteManager._initialized = False
    except Exception:
        pass

    for t in threading.enumerate():
        if t is not threading.main_thread() and not t.daemon:
            # Solo diagnóstico si aún queda algún hilo non-daemon (ej. aiosqlite)
            try:
                t.daemon = True
            except RuntimeError:
                pass
