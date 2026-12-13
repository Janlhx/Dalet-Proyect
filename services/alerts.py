"""
Spec-018: alertas de errores a un canal privado de Discord vía webhook (ALERT_WEBHOOK_URL).

- Envía todos los logs ERROR/CRITICAL y los WARNING que coinciden con patrones importantes
  (circuit breaker de proveedores de IA, 429 en el login).
- Deduplica: el mismo error (logger + primera línea) se envía como máximo una vez cada 10 min,
  y el siguiente envío indica cuántas veces se repitió.
- Tope global de alertas por hora para no inundar el canal ni el webhook.
- Envío en un hilo de fondo con `requests` para no bloquear el event loop ni el logging.
"""
import logging
import os
import queue
import threading
import time
import traceback

import requests

WARNING_PATTERNS = ("Circuit Breaker abierto", "Rate Limit 429 en login", "429 persistente")
_IGNORED_LOGGERS = ("dalet.alerts", "urllib3", "requests", "werkzeug")

_logger = logging.getLogger("dalet.alerts")


class DiscordWebhookAlertHandler(logging.Handler):
    def __init__(self, webhook_url: str, env_label: str = "PROD",
                 dedup_seconds: float = 600, max_per_hour: int = 30):
        super().__init__(level=logging.WARNING)
        self.webhook_url = webhook_url
        self.env_label = env_label
        self.dedup_seconds = dedup_seconds
        self.max_per_hour = max_per_hour
        self._last_sent: dict[str, float] = {}
        self._suppressed: dict[str, int] = {}
        self._hour_window: list[float] = []
        self._lock = threading.Lock()
        self._queue: "queue.Queue[dict]" = queue.Queue(maxsize=200)
        self._worker = threading.Thread(target=self._run, name="dalet-alerts", daemon=True)
        self._worker.start()

    # -- filtrado ---------------------------------------------------------
    def _should_consider(self, record: logging.LogRecord) -> bool:
        if record.name.startswith(_IGNORED_LOGGERS):
            return False
        if record.levelno >= logging.ERROR:
            return True
        msg = record.getMessage()
        return any(p in msg for p in WARNING_PATTERNS)

    def _key(self, record: logging.LogRecord) -> str:
        first_line = record.getMessage().splitlines()[0][:160] if record.getMessage() else ""
        return f"{record.name}|{record.levelname}|{first_line}"

    def admit(self, key: str, now: float | None = None) -> tuple[bool, int]:
        """Decide si se envía; devuelve (enviar, repeticiones suprimidas desde el último envío)."""
        now = time.time() if now is None else now
        with self._lock:
            last = self._last_sent.get(key)
            if last is not None and now - last < self.dedup_seconds:
                self._suppressed[key] = self._suppressed.get(key, 0) + 1
                return False, 0
            self._hour_window = [t for t in self._hour_window if now - t < 3600]
            if len(self._hour_window) >= self.max_per_hour:
                self._suppressed[key] = self._suppressed.get(key, 0) + 1
                return False, 0
            self._hour_window.append(now)
            self._last_sent[key] = now
            return True, self._suppressed.pop(key, 0)

    # -- logging.Handler ----------------------------------------------------
    def emit(self, record: logging.LogRecord) -> None:
        try:
            if not self._should_consider(record):
                return
            send, repeats = self.admit(self._key(record))
            if not send:
                return
            self._enqueue(self._format(record, repeats))
        except Exception:
            pass  # el logging nunca debe tumbar el bot

    def notify(self, title: str, description: str, color: int = 0x5865F2) -> None:
        """Mensaje informativo (p. ej. resumen de arranque); sin deduplicación."""
        self._enqueue({"embeds": [{
            "title": f"[{self.env_label}] {title}"[:256],
            "description": description[:3900],
            "color": color,
        }]})

    def _format(self, record: logging.LogRecord, repeats: int) -> dict:
        msg = record.getMessage()
        if record.exc_info:
            tb = "".join(traceback.format_exception(*record.exc_info))
            msg = f"{msg}\n{tb[-1500:]}"
        desc = f"```\n{msg[:3500]}\n```"
        if repeats:
            desc += f"\n(se repitió {repeats} veces más desde la última alerta)"
        color = 0xED4245 if record.levelno >= logging.ERROR else 0xFEE75C
        return {
            "allowed_mentions": {"parse": []},
            "embeds": [{
                "title": f"[{self.env_label}] {record.levelname} · {record.name}"[:256],
                "description": desc,
                "color": color,
            }],
        }

    def _enqueue(self, payload: dict) -> None:
        try:
            self._queue.put_nowait(payload)
        except queue.Full:
            pass

    def _run(self) -> None:
        while True:
            payload = self._queue.get()
            try:
                r = requests.post(self.webhook_url, json=payload, timeout=10)
                if r.status_code == 429:
                    try:
                        time.sleep(min(float(r.json().get("retry_after", 2)), 30))
                    except Exception:
                        time.sleep(5)
                    requests.post(self.webhook_url, json=payload, timeout=10)
            except Exception:
                pass


_handler: DiscordWebhookAlertHandler | None = None


def install_alerts(env_label: str = "PROD") -> DiscordWebhookAlertHandler | None:
    """Instala el handler en el root logger si ALERT_WEBHOOK_URL está definido."""
    global _handler
    url = (os.getenv("ALERT_WEBHOOK_URL") or "").strip()
    if not url or _handler is not None:
        return _handler
    if not url.startswith("https://discord.com/api/webhooks/") and not url.startswith("https://discordapp.com/api/webhooks/"):
        _logger.warning("ALERT_WEBHOOK_URL no parece un webhook de Discord; alertas desactivadas.")
        return None
    _handler = DiscordWebhookAlertHandler(url, env_label=env_label)
    logging.getLogger().addHandler(_handler)
    _logger.info("Alertas de errores activas (webhook de Discord).")
    return _handler


def notify(title: str, description: str, color: int = 0x5865F2) -> None:
    if _handler is not None:
        _handler.notify(title, description, color)
