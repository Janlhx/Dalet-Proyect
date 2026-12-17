"""
Spec-025: historial corto de salud y consumo para el Dashboard.

Guarda en memoria (se pierde al reiniciar el bot) dos cosas:
- El estado de cada servicio (Discord, Turso, cada proveedor de IA) en "cubetas" de 30 minutos.
  Si dentro de una cubeta el servicio estuvo mal aunque sea una vez, la cubeta queda en ese estado
  (gana el peor). Así una caída de 2 minutos no desaparece en el promedio.
- El total acumulado de tokens, para calcular tokens por hora de las últimas 24 horas.

Lo alimenta una tarea en segundo plano (DashboardService._sampler_loop) cada 60 s,
así que el historial existe aunque nadie tenga el Dashboard abierto.
"""

from __future__ import annotations

import threading
import time

# Orden de gravedad: un estado con número mayor "gana" dentro de la misma cubeta.
SEVERITY = {"off": 0, "up": 1, "degraded": 2, "down": 3}


class HealthHistory:
    def __init__(self, bucket_seconds: int = 1800, keep_buckets: int = 48):
        self.bucket_seconds = bucket_seconds
        self.keep_buckets = keep_buckets
        self._states: dict[str, dict[int, str]] = {}
        self._tokens: dict[int, int] = {}  # hora -> total acumulado visto (el máximo)
        self._lock = threading.Lock()

    def _bucket(self, now: float) -> int:
        return int(now // self.bucket_seconds)

    def record(self, name: str, state: str, now: float | None = None) -> None:
        if state not in SEVERITY:
            raise ValueError(f"Estado desconocido: {state}")
        now = time.time() if now is None else now
        b = self._bucket(now)
        with self._lock:
            buckets = self._states.setdefault(name, {})
            prev = buckets.get(b)
            if prev is None or SEVERITY[state] > SEVERITY[prev]:
                buckets[b] = state
            for old in [k for k in buckets if k <= b - self.keep_buckets]:
                del buckets[old]

    def strip(self, name: str, now: float | None = None) -> list[str | None]:
        """Lista de keep_buckets estados, del más viejo al actual. None = sin datos (bot apagado)."""
        now = time.time() if now is None else now
        b = self._bucket(now)
        with self._lock:
            buckets = dict(self._states.get(name, {}))
        return [buckets.get(i) for i in range(b - self.keep_buckets + 1, b + 1)]

    def record_tokens(self, total_tokens: int, now: float | None = None) -> None:
        now = time.time() if now is None else now
        hour = int(now // 3600)
        with self._lock:
            self._tokens[hour] = max(self._tokens.get(hour, 0), int(total_tokens or 0))
            for old in [h for h in self._tokens if h <= hour - 26]:
                del self._tokens[old]

    def tokens_per_hour(self, now: float | None = None, hours: int = 24) -> list[int | None]:
        """Tokens gastados en cada una de las últimas `hours` horas. None = sin datos para esa hora."""
        now = time.time() if now is None else now
        current = int(now // 3600)
        with self._lock:
            seen = dict(self._tokens)
        out: list[int | None] = []
        for h in range(current - hours + 1, current + 1):
            if h not in seen:
                out.append(None)
                continue
            # Comparamos con el último total conocido antes de esta hora.
            earlier = [seen[k] for k in seen if k < h]
            base = max(earlier) if earlier else None
            out.append(None if base is None else max(0, seen[h] - base))
        return out


health_history = HealthHistory()
