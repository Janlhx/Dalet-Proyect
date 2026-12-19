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
    AI_DAILY_IMAGES_PER_USER   (default 10, Spec-028: imágenes que Dalet lee por usuario al día)
    AI_DAILY_IMAGES_PER_SERVER (default 40, Spec-028: imágenes que Dalet lee por servidor al día)
    AI_DAILY_OSU_LINES_PER_USER   (default 15, Spec-029: líneas de IA en tarjetas de osu! por usuario al día)
    AI_DAILY_OSU_LINES_PER_SERVER (default 120, Spec-029: líneas de IA en tarjetas de osu! por servidor al día)
    SUPPORTER_TOKEN_MULTIPLIER (default 2, Spec-031: supporters de Ko-fi tienen el tope de charla x2)
    SUPPORTER_IMAGE_MULTIPLIER (default 2, Spec-031: supporters ven el doble de imágenes al día)
    SUPPORTER_POOL_DAILY_TOKENS (default 2000000, Spec-031: techo global del EXTRA de todos los supporters)
- Spec-031: lo que un supporter gasta por encima del tope gratis NO cuenta para el servidor; va a una
  "bolsa" global aparte (Kind 'supporter_pool' en AiUsageDaily) con su propio techo diario. Si la bolsa
  se llena, el supporter vuelve al tope gratis ese día. Los beneficios son multiplicadores del tope
  gratis: si algún día sube AI_DAILY_TOKENS_PER_USER, el de supporter sube solo.
    COACH_DAILY_PER_USER   (default 5, Spec-032: replays analizados por /coach por usuario al día)
    COACH_DAILY_PER_SERVER (default 50, Spec-032: replays analizados por /coach por servidor al día)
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
    _current_scope.set(
        AiScope(
            int(server_id) if server_id else None,
            int(user_id) if user_id else None,
            int(channel_id) if channel_id else None,
        )
    )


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
        self.image_user_limit = _env_int("AI_DAILY_IMAGES_PER_USER", 10)
        self.image_server_limit = _env_int("AI_DAILY_IMAGES_PER_SERVER", 40)
        self.osu_user_limit = _env_int("AI_DAILY_OSU_LINES_PER_USER", 15)
        self.osu_server_limit = _env_int("AI_DAILY_OSU_LINES_PER_SERVER", 120)
        # Spec-031: supporters de Ko-fi (los IDs activos los mantiene services/supporters.py)
        self.supporter_token_mult = max(1, _env_int("SUPPORTER_TOKEN_MULTIPLIER", 2))
        self.supporter_image_mult = max(1, _env_int("SUPPORTER_IMAGE_MULTIPLIER", 2))
        self.supporter_pool_limit = _env_int("SUPPORTER_POOL_DAILY_TOKENS", 2_000_000)
        self.supporters: set[int] = set()
        self.supporter_pool_tokens = 0
        self.supporter_pool_images = 0
        self.coach_user_limit = _env_int("COACH_DAILY_PER_USER", 5)
        self.coach_server_limit = _env_int("COACH_DAILY_PER_SERVER", 50)
        # Sin tope diario de coach: el dueño del bot (OWNER_ID) y el bot de pruebas (DALET_ENV=dev)
        owner = (os.getenv("OWNER_ID") or "").strip()
        self.coach_exempt_users = {int(owner)} if owner.isdigit() else set()
        self.coach_unlimited = (os.getenv("DALET_ENV") or "prod").strip().lower() == "dev"
        raw = os.getenv("AI_UNLIMITED_SERVERS") or ""
        self.unlimited_servers = {int(x) for x in raw.replace(" ", "").split(",") if x.isdigit()}
        self._day = self._today()
        self.server_tokens: dict[int, int] = defaultdict(int)
        # Global por usuario (suma todos los servidores): controla el costo por persona
        self.user_tokens: dict[int, int] = defaultdict(int)
        self.server_requests: dict[int, int] = defaultdict(int)
        self.user_requests: dict[int, int] = defaultdict(int)
        # Spec-028: imágenes leídas hoy (se guardan en AiUsageDaily como Kind 'img_server' / 'img_user')
        self.server_images: dict[int, int] = defaultdict(int)
        self.user_images: dict[int, int] = defaultdict(int)
        # Spec-029: líneas de IA en tarjetas de osu! (Kind 'osu_server' / 'osu_user' en AiUsageDaily)
        self.server_osu_lines: dict[int, int] = defaultdict(int)
        self.user_osu_lines: dict[int, int] = defaultdict(int)
        # Spec-032: replays analizados por el coach (Kind 'coach_server' / 'coach_user' en AiUsageDaily)
        self.server_coach: dict[int, int] = defaultdict(int)
        self.user_coach: dict[int, int] = defaultdict(int)
        # Uso aún no guardado en la BD: (día, "server"|"user", id) -> [tokens, peticiones]
        self._pending: dict[tuple[str, str, int], list[int]] = {}
        self._channel_hits: dict[int, deque] = defaultdict(deque)
        # Resumen diario de salud: peticiones de IA frenadas por el presupuesto, por motivo
        self.blocks: dict[str, int] = defaultdict(int)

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
            self.server_images.clear()
            self.user_images.clear()
            self.server_osu_lines.clear()
            self.user_osu_lines.clear()
            self.server_coach.clear()
            self.user_coach.clear()
            self.supporter_pool_tokens = 0
            self.supporter_pool_images = 0

    # -- Spec-031: supporters ----------------------------------------------
    def set_supporter(self, user_id: int, active: bool) -> None:
        if active:
            self.supporters.add(int(user_id))
        else:
            self.supporters.discard(int(user_id))

    def is_supporter(self, user_id: int | None) -> bool:
        return bool(user_id) and int(user_id) in self.supporters

    def pool_open(self) -> bool:
        """True si la bolsa global del extra de supporters aún tiene espacio hoy."""
        self._roll_day()
        return self.supporter_pool_limit <= 0 or self.supporter_pool_tokens < self.supporter_pool_limit

    def user_limit_for(self, user_id: int | None) -> int:
        """Tope de tokens de hoy para esta persona (x multiplicador si es supporter y la bolsa tiene espacio)."""
        if self.user_limit > 0 and self.is_supporter(user_id) and self.pool_open():
            return self.user_limit * self.supporter_token_mult
        return self.user_limit

    def image_limit_for(self, user_id: int | None) -> int:
        if self.image_user_limit > 0 and self.is_supporter(user_id) and self.pool_open():
            return self.image_user_limit * self.supporter_image_mult
        return self.image_user_limit

    def supporter_stats(self) -> dict:
        """Para el dashboard y /supporter: cuántos supporters hay y cuánto de la bolsa se usó hoy."""
        self._roll_day()
        return {
            "active": len(self.supporters),
            "pool_tokens": self.supporter_pool_tokens,
            "pool_limit": self.supporter_pool_limit,
            "pool_images": self.supporter_pool_images,
        }

    @property
    def day(self) -> str:
        self._roll_day()
        return self._day

    def check(
        self, scope: AiScope | None = None, count_channel_reply: bool = False, now: float | None = None
    ) -> str | None:
        """
        Devuelve None si la petición puede continuar, o el motivo ("server", "user", "channel").
        Si count_channel_reply=True y pasa, registra la respuesta en la ventana del canal.
        """
        reason = self._check(scope, count_channel_reply, now)
        if reason:
            self.blocks[reason] += 1
        return reason

    def take_blocks(self) -> dict[str, int]:
        blocks, self.blocks = dict(self.blocks), defaultdict(int)
        return blocks

    def _check(self, scope: AiScope | None, count_channel_reply: bool, now: float | None) -> str | None:
        scope = scope or get_ai_scope()
        self._roll_day()
        if scope.server_id and scope.server_id in self.unlimited_servers:
            return None
        if (
            scope.server_id
            and self.server_limit > 0
            and self.server_tokens.get(scope.server_id, 0) >= self.server_limit
        ):
            return "server"
        if (
            scope.user_id
            and self.user_limit > 0
            and self.user_tokens.get(scope.user_id, 0) >= self.user_limit_for(scope.user_id)
        ):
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
        # Spec-031: la parte que pasa del tope gratis de un supporter va a la bolsa, no al servidor
        server_part = tokens
        if scope.user_id and self.is_supporter(scope.user_id) and self.user_limit > 0:
            free_left = max(0, self.user_limit - self.user_tokens.get(scope.user_id, 0))
            server_part = min(tokens, free_left)
            extra = tokens - server_part
            if extra:
                self.supporter_pool_tokens += extra
                self._add_pending(self._day, "supporter_pool", 0, extra, 1)
        if scope.server_id:
            self.server_tokens[scope.server_id] += server_part
            self.server_requests[scope.server_id] += 1
            self._add_pending(self._day, "server", scope.server_id, tokens, 1)
        if scope.user_id:
            self.user_tokens[scope.user_id] += tokens
            self.user_requests[scope.user_id] += 1
            self._add_pending(self._day, "user", scope.user_id, tokens, 1)

    # -- Spec-028: imágenes ------------------------------------------------
    def images_allowed(self, wanted: int, scope: AiScope | None = None) -> int:
        """Cuántas de las `wanted` imágenes se pueden leer hoy sin pasar los topes diarios."""
        scope = scope or get_ai_scope()
        self._roll_day()
        wanted = max(0, int(wanted or 0))
        if scope.server_id and scope.server_id in self.unlimited_servers:
            return wanted
        used = self.user_images.get(scope.user_id, 0) if scope.user_id else 0
        allowed = wanted
        if scope.user_id and self.image_user_limit > 0:
            allowed = min(allowed, max(0, self.image_user_limit - used))
        if scope.server_id and self.image_server_limit > 0:
            allowed = min(allowed, max(0, self.image_server_limit - self.server_images.get(scope.server_id, 0)))
        # Spec-031: cuando un supporter ya usó sus imágenes gratis, las extra no cuentan para el servidor
        if scope.user_id and self.image_user_limit > 0 and allowed < wanted and used + allowed >= self.image_user_limit:
            extra_left = max(0, self.image_limit_for(scope.user_id) - max(used, self.image_user_limit))
            allowed += min(wanted - allowed, extra_left)
        return allowed

    def record_images(self, count: int, scope: AiScope | None = None) -> None:
        """Suma imágenes leídas (solo cuando el proveedor respondió de verdad con ellas)."""
        scope = scope or get_ai_scope()
        self._roll_day()
        count = max(0, int(count or 0))
        if not count:
            return
        server_count = count
        if scope.user_id and self.is_supporter(scope.user_id) and self.image_user_limit > 0:
            free_left = max(0, self.image_user_limit - self.user_images.get(scope.user_id, 0))
            server_count = min(count, free_left)
            extra = count - server_count
            if extra:
                self.supporter_pool_images += extra
                self._add_pending(self._day, "supporter_img", 0, 0, extra)
        if scope.server_id and server_count:
            self.server_images[scope.server_id] += server_count
            self._add_pending(self._day, "img_server", scope.server_id, 0, server_count)
        if scope.user_id:
            self.user_images[scope.user_id] += count
            self._add_pending(self._day, "img_user", scope.user_id, 0, count)

    # -- Spec-029: líneas de osu! ------------------------------------------
    def osu_line_allowed(self, scope: AiScope | None = None) -> bool:
        """True si hoy aún se puede pedir una línea de IA para una tarjeta de osu!."""
        scope = scope or get_ai_scope()
        self._roll_day()
        if scope.server_id and scope.server_id in self.unlimited_servers:
            return True
        if (
            scope.user_id
            and self.osu_user_limit > 0
            and self.user_osu_lines.get(scope.user_id, 0) >= self.osu_user_limit
        ):
            return False
        if (
            scope.server_id
            and self.osu_server_limit > 0
            and self.server_osu_lines.get(scope.server_id, 0) >= self.osu_server_limit
        ):
            return False
        return True

    def record_osu_line(self, scope: AiScope | None = None) -> None:
        """Cuenta una línea de IA de osu! (solo cuando el proveedor respondió de verdad)."""
        scope = scope or get_ai_scope()
        self._roll_day()
        if scope.server_id:
            self.server_osu_lines[scope.server_id] += 1
            self._add_pending(self._day, "osu_server", scope.server_id, 0, 1)
        if scope.user_id:
            self.user_osu_lines[scope.user_id] += 1
            self._add_pending(self._day, "osu_user", scope.user_id, 0, 1)

    # -- Spec-032: análisis del coach -----------------------------------------
    def coach_block(self, scope: AiScope | None = None, exempt: bool = False) -> str | None:
        """None si hoy se puede analizar otro replay; si no, "user" o "server" (qué tope se alcanzó).

        `exempt=True` (el dueño del bot) o DALET_ENV=dev: sin tope diario. El cooldown no se toca aquí."""
        scope = scope or get_ai_scope()
        self._roll_day()
        if exempt or self.coach_unlimited or (scope.user_id and scope.user_id in self.coach_exempt_users):
            return None
        if scope.server_id and scope.server_id in self.unlimited_servers:
            return None
        if (
            scope.user_id
            and self.coach_user_limit > 0
            and self.user_coach.get(scope.user_id, 0) >= self.coach_user_limit
        ):
            return "user"
        if (
            scope.server_id
            and self.coach_server_limit > 0
            and self.server_coach.get(scope.server_id, 0) >= self.coach_server_limit
        ):
            return "server"
        return None

    def record_coach(self, scope: AiScope | None = None) -> None:
        """Cuenta un análisis hecho (no los que salen de la caché ni los rechazados)."""
        scope = scope or get_ai_scope()
        self._roll_day()
        if scope.server_id:
            self.server_coach[scope.server_id] += 1
            self._add_pending(self._day, "coach_server", scope.server_id, 0, 1)
        if scope.user_id:
            self.user_coach[scope.user_id] += 1
            self._add_pending(self._day, "coach_user", scope.user_id, 0, 1)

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
            elif kind == "img_server":
                self.server_images[entity_id] += requests
            elif kind == "img_user":
                self.user_images[entity_id] += requests
            elif kind == "osu_server":
                self.server_osu_lines[entity_id] += requests
            elif kind == "osu_user":
                self.user_osu_lines[entity_id] += requests
            elif kind == "supporter_pool":
                self.supporter_pool_tokens += tokens
            elif kind == "supporter_img":
                self.supporter_pool_images += requests
            elif kind == "coach_server":
                self.server_coach[entity_id] += requests
            elif kind == "coach_user":
                self.user_coach[entity_id] += requests

    def top_users(self, limit: int = 10) -> list[dict]:
        self._roll_day()
        rows = sorted(self.user_tokens.items(), key=lambda kv: kv[1], reverse=True)[:limit]
        return [
            {
                "user_id": str(uid),
                "tokens": tok,
                "requests": self.user_requests.get(uid, 0),
                "limit": self.user_limit_for(uid),
            }
            for uid, tok in rows
        ]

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
