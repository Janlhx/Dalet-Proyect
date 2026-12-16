"""
Avisos del chat sin spam: cada aviso fijo (presupuesto agotado, cooldown, "no me repitas"...)
se manda UNA vez por ventana; los siguientes intentos solo reciben una reacción como mucho
cada 5 minutos, y el resto se ignora en silencio. Así un usuario que sigue hablando con Dalet
después del límite no provoca una petición a Discord por cada mensaje.

- Presupuesto del usuario: una vez por (servidor, canal, usuario) y día de presupuesto (UTC,
  el mismo reinicio que services/ai_budget.py).
- Presupuesto del servidor: una vez por (servidor, canal) y día de presupuesto.
- Resto de avisos: una vez por (canal, usuario, tipo) cada NOTICE_WINDOW_S.

Todo vive en memoria con caducidad: tras un reinicio, como mucho se repite un aviso.
"""
import time

SEND = "send"
REACT = "react"
SILENT = "silent"

NOTICE_WINDOW_S = 600.0      # avisos normales: uno cada 10 min por (canal, usuario, tipo)
REACTION_EVERY_S = 300.0     # después del aviso: como mucho una reacción cada 5 min
BUDGET_TTL_S = 26 * 3600.0   # las claves por día caducan solas aunque no cambie el día
MAX_ENTRIES = 20000

# Reacción para "ya te avisé": la equis gris de Discord (monocroma, equivalente a GLYPH_CROSS ✕,
# que no es un emoji válido para reaccionar).
NOTICE_REACTION = "✖️"


class NoticeThrottle:
    def __init__(self, window_s: float = NOTICE_WINDOW_S, reaction_every_s: float = REACTION_EVERY_S, clock=time.time):
        self.clock = clock
        self.window_s = window_s
        self.reaction_every_s = reaction_every_s
        # clave -> [expira_en, próxima_reacción_permitida]
        self._entries: dict[tuple, list[float]] = {}

    def _prune(self, now: float) -> None:
        if len(self._entries) < MAX_ENTRIES:
            return
        for k in [k for k, v in self._entries.items() if v[0] <= now]:
            del self._entries[k]
        if len(self._entries) >= MAX_ENTRIES:
            # Sigue lleno: se descartan las más antiguas (dict conserva el orden de inserción)
            for k in list(self._entries)[: len(self._entries) // 4]:
                del self._entries[k]

    def decide(self, key: tuple, ttl_s: float | None = None, now: float | None = None) -> str:
        """SEND si toca mandar el aviso, REACT si toca una reacción, SILENT si no hay que hacer nada.

        SEND y REACT ya quedan registrados: si el envío falla no se reintenta en esta ventana.
        """
        now = self.clock() if now is None else now
        entry = self._entries.get(key)
        if entry is None or entry[0] <= now:
            self._prune(now)
            # El primer intento después del aviso recibe una reacción; luego una cada reaction_every_s
            self._entries[key] = [now + (ttl_s or self.window_s), now]
            return SEND
        if now >= entry[1]:
            entry[1] = now + self.reaction_every_s
            return REACT
        return SILENT

    # -- claves ---------------------------------------------------------------
    @staticmethod
    def budget_key(reason: str, day: str, guild_id: int, channel_id: int, user_id: int) -> tuple:
        """Clave del aviso de presupuesto: por usuario (reason='user') o por canal (reason='server')."""
        if reason == "server":
            return ("budget_server", day, guild_id, channel_id)
        return ("budget_user", day, guild_id, channel_id, user_id)

    @staticmethod
    def notice_key(kind: str, channel_id: int, user_id: int) -> tuple:
        return ("notice", kind, channel_id, user_id)

    def decide_budget(self, reason: str, day: str, guild_id: int, channel_id: int, user_id: int,
                      now: float | None = None) -> str:
        return self.decide(self.budget_key(reason, day, guild_id, channel_id, user_id), BUDGET_TTL_S, now)

    def decide_notice(self, kind: str, channel_id: int, user_id: int, now: float | None = None) -> str:
        return self.decide(self.notice_key(kind, channel_id, user_id), None, now)

    def clear(self) -> None:
        self._entries.clear()
