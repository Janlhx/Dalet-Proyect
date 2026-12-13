"""
Spec-017: presupuesto diario de IA por servidor y por usuario + límite de respuestas por canal.

- El "scope" (servidor/usuario/canal) de cada petición viaja en un ContextVar que se fija al
  invocar un comando (before_invoke / interaction_check) o al procesar un mensaje de chat.
  asyncio.create_task copia el contexto, así que la telemetría registrada en background
  se atribuye al servidor correcto.
- Los contadores viven en memoria y se reinician a las 00:00 UTC (o al reiniciar el bot).
- Variables de entorno (0 = sin límite):
    AI_DAILY_TOKENS_PER_SERVER (default 2000000)
    AI_DAILY_TOKENS_PER_USER   (default 250000, total del usuario sumando todos los servidores)
    AI_REPLIES_PER_CHANNEL_PER_MINUTE (default 8)
    AI_UNLIMITED_SERVERS       (IDs separados por coma, sin límites)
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


_current_scope: ContextVar[AiScope] = ContextVar("dalet_ai_scope", default=AiScope())


def set_ai_scope(server_id=None, user_id=None, channel_id=None) -> None:
    _current_scope.set(AiScope(
        int(server_id) if server_id else None,
        int(user_id) if user_id else None,
        int(channel_id) if channel_id else None,
    ))


def get_ai_scope() -> AiScope:
    return _current_scope.get()


def _env_int(name: str, default: int) -> int:
    try:
        return int((os.getenv(name) or "").strip() or default)
    except ValueError:
        return default


class AiBudget:
    def __init__(self):
        self.server_limit = _env_int("AI_DAILY_TOKENS_PER_SERVER", 2_000_000)
        self.user_limit = _env_int("AI_DAILY_TOKENS_PER_USER", 250_000)
        self.channel_rpm = _env_int("AI_REPLIES_PER_CHANNEL_PER_MINUTE", 8)
        raw = os.getenv("AI_UNLIMITED_SERVERS") or ""
        self.unlimited_servers = {int(x) for x in raw.replace(" ", "").split(",") if x.isdigit()}
        self._day = self._today()
        self.server_tokens: dict[int, int] = defaultdict(int)
        # Global por usuario (suma todos los servidores): controla el costo por persona
        self.user_tokens: dict[int, int] = defaultdict(int)
        self.server_requests: dict[int, int] = defaultdict(int)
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

    def check(self, scope: AiScope | None = None, count_channel_reply: bool = False, now: float | None = None) -> str | None:
        """
        Devuelve None si la petición puede continuar, o el motivo ("server", "user", "channel").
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
        if scope.user_id:
            self.user_tokens[scope.user_id] += tokens

    def today_totals(self) -> dict:
        """Spec-025: totales de hoy (UTC) de todos los servidores, para el Dashboard."""
        self._roll_day()
        return {
            "tokens": sum(self.server_tokens.values()),
            "requests": sum(self.server_requests.values()),
            "servers": len(self.server_tokens),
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
