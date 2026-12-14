"""
Spec-017: presupuesto diario de IA por servidor y por usuario + límite de respuestas por canal.

- El "scope" (servidor/usuario/canal) de cada petición viaja en un ContextVar que se fija al
  invocar un comando (before_invoke / interaction_check) o al procesar un mensaje de chat.
  asyncio.create_task copia el contexto, así que la telemetría registrada en background
  se atribuye al servidor correcto.
- Los contadores viven en memoria (las comprobaciones no tocan la BD) y se reinician a las 00:00 UTC.
  Para que sobrevivan reinicios y deploys, cada uso queda también como "pendiente" y
  services/ai_budget_store.py lo guarda en la tabla AiUsageDaily cada minuto; al arrancar se
  cargan los totales del día.
- Variables de entorno (0 = sin límite):
    AI_DAILY_TOKENS_PER_SERVER (default 2000000)
    AI_DAILY_TOKENS_PER_USER   (default 250000, total del usuario sumando todos los servidores)
    AI_REPLIES_PER_CHANNEL_PER_MINUTE (default 8)
    AI_UNLIMITED_SERVERS       (IDs separados por coma, sin límites)
    PROACTIVE_BUDGET_SHARE     (default 0.2) Spec-027: parte máxima del presupuesto diario del
                               servidor que puede gastar el modo proactivo (0 = sin tope propio)
- Spec-027: un turno proactivo usa un scope con `proactive=True` y SIN usuario: su costo va al
  servidor (y a su "rebanada" proactiva), nunca a la persona que escribió el mensaje. Cuando la
  rebanada se agota, `check()` devuelve "proactive" solo para turnos proactivos; las menciones
  siguen funcionando con el resto del presupuesto del servidor (patrón bulkhead).
- Cada respuesta del chat cuesta varios miles de tokens (persona + memoria + historial + análisis de
  memoria en segundo plano), así que los límites se miden pensando en ~5-8k tokens por mensaje.
"""
import os
import time
from collections import defaultdict, deque
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass(frozen=True)
class AiScope:
    server_id: int | None = None
    user_id: int | None = None
    channel_id: int | None = None
    proactive: bool = False  # Spec-027: turno autónomo, se cobra al servidor y a su rebanada proactiva


_current_scope: ContextVar[AiScope] = ContextVar("dalet_ai_scope", default=AiScope())


def set_ai_scope(server_id=None, user_id=None, channel_id=None, proactive: bool = False) -> None:
    _current_scope.set(AiScope(
        int(server_id) if server_id else None,
        int(user_id) if user_id else None,
        int(channel_id) if channel_id else None,
        bool(proactive),
    ))


def set_proactive_scope(server_id, channel_id) -> None:
    """Spec-027: scope de un turno proactivo. Sin usuario: el costo es del servidor, no de quien escribió."""
    set_ai_scope(server_id, None, channel_id, proactive=True)


def get_ai_scope() -> AiScope:
    return _current_scope.get()


def _env_int(name: str, default: int) -> int:
    try:
        return int((os.getenv(name) or "").strip() or default)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float((os.getenv(name) or "").strip() or default)
    except ValueError:
        return default


class AiBudget:
    def __init__(self):
        self.server_limit = _env_int("AI_DAILY_TOKENS_PER_SERVER", 2_000_000)
        self.user_limit = _env_int("AI_DAILY_TOKENS_PER_USER", 250_000)
        self.channel_rpm = _env_int("AI_REPLIES_PER_CHANNEL_PER_MINUTE", 8)
        raw = os.getenv("AI_UNLIMITED_SERVERS") or ""
        self.unlimited_servers = {int(x) for x in raw.replace(" ", "").split(",") if x.isdigit()}
        self.proactive_share = min(1.0, max(0.0, _env_float("PROACTIVE_BUDGET_SHARE", 0.2)))
        self._day = self._today()
        self.server_tokens: dict[int, int] = defaultdict(int)
        # Global por usuario (suma todos los servidores): controla el costo por persona
        self.user_tokens: dict[int, int] = defaultdict(int)
        self.server_requests: dict[int, int] = defaultdict(int)
        self.user_requests: dict[int, int] = defaultdict(int)
        # Spec-027: parte del consumo del servidor que fue del modo proactivo (ya incluida en server_tokens)
        self.proactive_tokens: dict[int, int] = defaultdict(int)
        self.proactive_requests: dict[int, int] = defaultdict(int)
        # Uso aún no guardado en la BD: (día, "server"|"user", id) -> [tokens, peticiones]
        self._pending: dict[tuple[str, str, int], list[int]] = {}
        self._channel_hits: dict[int, deque] = defaultdict(deque)

    @staticmethod
    def _today() -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")

    def _roll_day(self):
        today = self._today()
        if today != self._day:
            self._day = today
            self.server_tokens.clear()
            self.user_tokens.clear()
            self.server_requests.clear()
            self.user_requests.clear()
            self.proactive_tokens.clear()
            self.proactive_requests.clear()

    @property
    def day(self) -> str:
        self._roll_day()
        return self._day

    def check(self, scope: AiScope | None = None, count_channel_reply: bool = False, now: float | None = None) -> str | None:
        """
        Devuelve None si la petición puede continuar, o el motivo ("server", "user", "proactive", "channel").
        Si count_channel_reply=True y pasa, registra la respuesta en la ventana del canal.
        """
        scope = scope or get_ai_scope()
        self._roll_day()
        if scope.server_id and scope.server_id in self.unlimited_servers:
            return None
        if scope.server_id and self.server_limit > 0 and self.server_tokens.get(scope.server_id, 0) >= self.server_limit:
            return "server"
        if scope.user_id and self.user_limit > 0 and self.user_tokens.get(scope.user_id, 0) >= self.user_limit:
            return "user"
        if scope.proactive and self.proactive_exhausted(scope.server_id):
            return "proactive"
        if count_channel_reply and scope.channel_id and self.channel_rpm > 0:
            now = time.monotonic() if now is None else now
            hits = self._channel_hits[scope.channel_id]
            while hits and now - hits[0] > 60:
                hits.popleft()
            if len(hits) >= self.channel_rpm:
                return "channel"
            hits.append(now)
        return None

    def record(self, tokens: int, scope: AiScope | None = None) -> None:
        scope = scope or get_ai_scope()
        self._roll_day()
        tokens = max(0, int(tokens or 0))
        if scope.server_id:
            self.server_tokens[scope.server_id] += tokens
            self.server_requests[scope.server_id] += 1
            self._add_pending(self._day, "server", scope.server_id, tokens, 1)
        if scope.user_id:
            self.user_tokens[scope.user_id] += tokens
            self.user_requests[scope.user_id] += 1
            self._add_pending(self._day, "user", scope.user_id, tokens, 1)
        if scope.proactive and scope.server_id:
            self.proactive_tokens[scope.server_id] += tokens
            self.proactive_requests[scope.server_id] += 1
            self._add_pending(self._day, "proactive", scope.server_id, tokens, 1)

    # -- Spec-027: rebanada proactiva ------------------------------------------
    def proactive_limit(self, server_id) -> int:
        """Tokens diarios que el modo proactivo puede gastar en el servidor (0 = sin tope propio)."""
        if not server_id or int(server_id) in self.unlimited_servers:
            return 0
        if self.server_limit <= 0 or self.proactive_share <= 0:
            return 0
        return max(1, int(self.server_limit * self.proactive_share))

    def proactive_exhausted(self, server_id) -> bool:
        self._roll_day()
        limit = self.proactive_limit(server_id)
        return bool(limit) and self.proactive_tokens.get(int(server_id), 0) >= limit

    def proactive_status(self, server_id) -> dict:
        """Uso proactivo de hoy en el servidor: tokens usados, límite (0 = sin tope) y restantes (None = sin tope)."""
        self._roll_day()
        sid = int(server_id) if server_id else 0
        used = self.proactive_tokens.get(sid, 0)
        limit = self.proactive_limit(sid)
        return {
            "tokens": used,
            "requests": self.proactive_requests.get(sid, 0),
            "limit": limit,
            "remaining": max(0, limit - used) if limit else None,
        }

    # -- persistencia (la usa services/ai_budget_store.py) -------------------
    def _add_pending(self, day: str, kind: str, entity_id: int, tokens: int, requests: int) -> None:
        row = self._pending.setdefault((day, kind, int(entity_id)), [0, 0])
        row[0] += tokens
        row[1] += requests

    def drain_pending(self) -> list[tuple[str, str, int, int, int]]:
        """Devuelve y vacía el uso pendiente de guardar: (día, tipo, id, tokens, peticiones)."""
        rows = [(d, k, i, t, r) for (d, k, i), (t, r) in self._pending.items()]
        self._pending = {}
        return rows

    def restore_pending(self, rows) -> None:
        """Si guardar falló, vuelve a dejar esas filas como pendientes para el siguiente intento."""
        for day, kind, entity_id, tokens, requests in rows:
            self._add_pending(day, kind, entity_id, tokens, requests)

    def load(self, day: str, rows) -> None:
        """Suma a memoria los totales guardados del día (se llama una vez al arrancar)."""
        self._roll_day()
        if day != self._day:
            return
        for kind, entity_id, tokens, requests in rows:
            entity_id, tokens, requests = int(entity_id), int(tokens or 0), int(requests or 0)
            if kind == "server":
                self.server_tokens[entity_id] += tokens
                self.server_requests[entity_id] += requests
            elif kind == "user":
                self.user_tokens[entity_id] += tokens
                self.user_requests[entity_id] += requests
            elif kind == "proactive":
                self.proactive_tokens[entity_id] += tokens
                self.proactive_requests[entity_id] += requests

    def top_users(self, limit: int = 10) -> list[dict]:
        self._roll_day()
        rows = sorted(self.user_tokens.items(), key=lambda kv: kv[1], reverse=True)[:limit]
        return [
            {"user_id": str(uid), "tokens": tok, "requests": self.user_requests.get(uid, 0), "limit": self.user_limit}
            for uid, tok in rows
        ]

    def today_totals(self) -> dict:
        """Spec-025: totales de hoy (UTC) de todos los servidores, para el Dashboard."""
        self._roll_day()
        return {
            "tokens": sum(self.server_tokens.values()),
            "requests": sum(self.server_requests.values()),
            "servers": len(self.server_tokens),
            "proactive_tokens": sum(self.proactive_tokens.values()),
        }

    def top_servers(self, limit: int = 10) -> list[dict]:
        self._roll_day()
        rows = sorted(self.server_tokens.items(), key=lambda kv: kv[1], reverse=True)[:limit]
        return [
            {
                "server_id": str(sid),
                "tokens": tok,
                "requests": self.server_requests.get(sid, 0),
                "limit": 0 if sid in self.unlimited_servers else self.server_limit,
            }
            for sid, tok in rows
        ]


ai_budget = AiBudget()


def over_budget_message(language: str = "en", bot_name: str = "Dalet") -> str:
    if str(language).lower().startswith("es"):
        return "ya hablé demasiado por hoy. vuelve mañana."
    return "i've talked way too much today. come back tomorrow."
