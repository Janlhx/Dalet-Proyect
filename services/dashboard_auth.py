"""Login del Dashboard con cookie de sesión (Spec-033).

Antes la clave viajaba en la URL (?key=...), que queda en el historial del navegador,
en los logs de Render/proxies y en el Referer. Ahora:
  - /login recibe la clave por POST (cuerpo del formulario, nunca en la URL).
  - Si es correcta, Flask guarda una cookie firmada (HttpOnly, Secure, SameSite=Strict).
  - La comparación es en tiempo constante (hmac.compare_digest).
  - Los intentos fallidos se limitan por IP y en total.

Aquí solo vive la lógica pura (limitador, huella, IP del cliente) para poder testearla
sin levantar Discord; las rutas están en dalet_main.py.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import threading
import time
from collections import deque

SESSION_COOKIE_NAME = "dalet_dash"
SESSION_HOURS = 12

# Por IP: 5 fallos en 15 min bloquean esa IP 15 min.
PER_IP_MAX_FAILS = 5
# En total: 30 fallos en 15 min bloquean el login para todos (por si rotan IPs).
GLOBAL_MAX_FAILS = 30
WINDOW_SECONDS = 15 * 60


def constant_time_equals(candidate: str, expected: str) -> bool:
    """True solo si ambos existen y son iguales, sin filtrar por tiempo cuántos caracteres coinciden."""
    if not candidate or not expected:
        return False
    return hmac.compare_digest(candidate.encode("utf-8"), expected.encode("utf-8"))


def session_signing_key(dashboard_secret: str) -> bytes:
    """Clave con la que Flask firma la cookie.

    Lo ideal es DASHBOARD_SESSION_KEY (valor aleatorio largo, distinto de la contraseña).
    Si no está, se deriva de DASHBOARD_SECRET para que el login funcione igual; y si
    tampoco hay contraseña, una clave aleatoria (las sesiones se pierden al reiniciar).
    """
    explicit = (os.getenv("DASHBOARD_SESSION_KEY") or "").strip()
    if explicit:
        return explicit.encode("utf-8")
    if dashboard_secret:
        return hmac.new(b"dalet-dashboard-session-v1", dashboard_secret.encode("utf-8"), hashlib.sha256).digest()
    return os.urandom(32)


def secret_fingerprint(signing_key: bytes, dashboard_secret: str) -> str:
    """Huella de la contraseña guardada en la sesión: si cambias DASHBOARD_SECRET,
    todas las sesiones abiertas dejan de valer. Va con HMAC para que la cookie
    (firmada pero legible) no sirva para adivinar la contraseña offline."""
    return hmac.new(signing_key, dashboard_secret.encode("utf-8"), hashlib.sha256).hexdigest()[:32]


def client_ip(remote_addr: str | None, forwarded_for: str | None) -> str:
    """IP del visitante. En Render llega en X-Forwarded-For; el último valor lo pone el
    proxy de Render, los anteriores los puede inventar el cliente, así que usamos el último."""
    if forwarded_for:
        parts = [p.strip() for p in forwarded_for.split(",") if p.strip()]
        if parts:
            return parts[-1]
    return remote_addr or "unknown"


class LoginRateLimiter:
    """Cuenta fallos recientes en memoria (se reinicia con el proceso, suficiente aquí)."""

    def __init__(self, per_ip: int = PER_IP_MAX_FAILS, total: int = GLOBAL_MAX_FAILS,
                 window: float = WINDOW_SECONDS):
        self.per_ip = per_ip
        self.total = total
        self.window = window
        self._by_ip: dict[str, deque] = {}
        self._all: deque = deque()
        self._lock = threading.Lock()

    def _prune(self, q: deque, now: float) -> None:
        while q and now - q[0] > self.window:
            q.popleft()

    def retry_after(self, ip: str, now: float | None = None) -> int:
        """Segundos que faltan para poder intentar otra vez (0 = puede intentar)."""
        now = time.time() if now is None else now
        with self._lock:
            self._prune(self._all, now)
            waits = []
            if len(self._all) >= self.total:
                waits.append(self._all[0] + self.window - now)
            q = self._by_ip.get(ip)
            if q is not None:
                self._prune(q, now)
                if len(q) >= self.per_ip:
                    waits.append(q[0] + self.window - now)
                elif not q:
                    self._by_ip.pop(ip, None)
            return max(0, int(max(waits) + 0.999)) if waits else 0

    def record_failure(self, ip: str, now: float | None = None) -> None:
        now = time.time() if now is None else now
        with self._lock:
            self._by_ip.setdefault(ip, deque()).append(now)
            self._all.append(now)
            # Evita que miles de IPs distintas llenen la memoria.
            if len(self._by_ip) > 5000:
                for key in list(self._by_ip)[:1000]:
                    self._by_ip.pop(key, None)

    def record_success(self, ip: str) -> None:
        with self._lock:
            self._by_ip.pop(ip, None)

    def reset(self) -> None:
        with self._lock:
            self._by_ip.clear()
            self._all.clear()


login_limiter = LoginRateLimiter()
