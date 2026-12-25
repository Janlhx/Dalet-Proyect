"""
Spec-016: cooldowns por usuario para comandos de osu!, compartidos entre slash (/) y prefijo (d.).

Un mismo usuario no puede saltarse el cooldown alternando `/recent` y `d.rs`: ambos usan el
mismo bucket. Los comandos "pesados" (varias llamadas a la API + descargas de mapas) tienen
un cooldown más largo.
"""

import time

# Cooldown (segundos) por bucket
BUCKET_SECONDS = {
    "osu_card": 5.0,
    "osu_heavy": 30.0,
    "osu_achievements": 10.0,
    "osu_coach": 60.0,  # Spec-032: análisis de replays (CPU + mapa + IA)
    "dm": 15.0,
}

# Nombre del comando (prefijo: nombre principal; slash: nombre) -> bucket
PREFIX_COMMAND_BUCKETS = {
    # tarjetas ligeras
    "op": "osu_card",
    "opm": "osu_card",
    "opt": "osu_card",
    "opc": "osu_card",
    "orecent": "osu_card",
    "rsm": "osu_card",
    "rst": "osu_card",
    "rsc": "osu_card",
    "recentpass": "osu_card",
    "otop": "osu_card",
    "topm": "osu_card",
    "topt": "osu_card",
    "topc": "osu_card",
    "recentbest": "osu_card",
    "progress": "osu_card",
    "op1s": "osu_card",
    "m": "osu_card",
    "c": "osu_card",
    "link": "osu_card",
    # Spec-032: logros (el primer uso puede hacer el retroactivo: 2 llamadas a osu!)
    "achievements": "osu_achievements",
    # Spec-032: coach de replays
    "coach": "osu_coach",
    # pesados
    "skills": "osu_heavy",
    "rec": "osu_heavy",
    "usercompare": "osu_heavy",
    "rank": "osu_heavy",
}

SLASH_COMMAND_BUCKETS = {
    "op": "osu_card",
    "recent": "osu_card",
    "top": "osu_card",
    "map": "osu_card",
    "compare": "osu_card",
    "firsts": "osu_card",
    "progress": "osu_card",
    "link": "osu_card",
    "achievements": "osu_achievements",
    "coach": "osu_coach",
    "skills": "osu_heavy",
    "recommend": "osu_heavy",
    "usercompare": "osu_heavy",
    "rank": "osu_heavy",
    "dm": "dm",
}


class CooldownStore:
    """Almacén en memoria de (user_id, bucket) -> instante en que se libera."""

    def __init__(self, max_entries: int = 20000):
        self._until: dict[tuple[int, str], float] = {}
        self._notified: dict[tuple[int, str], float] = {}
        self._max_entries = max_entries

    def hit(self, user_id: int, bucket: str, now: float | None = None) -> float:
        """
        Registra un uso. Devuelve 0 si puede proceder, o los segundos restantes si está en cooldown
        (en ese caso NO reinicia el contador).
        """
        now = time.monotonic() if now is None else now
        key = (int(user_id), bucket)
        until = self._until.get(key, 0.0)
        if now < until:
            return until - now
        self._until[key] = now + BUCKET_SECONDS.get(bucket, 5.0)
        if len(self._until) > self._max_entries:
            self._prune(now)
        return 0.0

    def release(self, user_id: int, bucket: str) -> None:
        """Devuelve el uso (p. ej. si el comando no hizo nada: faltaba el archivo). No toca el aviso."""
        self._until.pop((int(user_id), bucket), None)

    def should_notify(self, user_id: int, bucket: str, now: float | None = None) -> bool:
        """True solo la primera vez que el usuario choca con el cooldown en esta ventana (evita spam de avisos)."""
        now = time.monotonic() if now is None else now
        key = (int(user_id), bucket)
        until = self._until.get(key, 0.0)
        if self._notified.get(key) == until:
            return False
        self._notified[key] = until
        return True

    def _prune(self, now: float):
        for k in [k for k, v in self._until.items() if v <= now]:
            self._until.pop(k, None)
            self._notified.pop(k, None)


# Instancia global compartida por ambos cogs
osu_cooldowns = CooldownStore()
