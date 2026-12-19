"""Spec-030 (parte A): momentos, la base de los chistes internos.

Un momento nace SOLO cuando varias personas distintas se ríen de algo que Dalet dijo.
Nadie puede pedirle "acuérdate de esto", y la persona de la que trata el chiste no puede
ser la única que se ríe.

Piezas:
- `LaughTracker` (RAM): sus mensajes recientes y quién se rió de cada uno. Sin texto de nadie más.
- `moment_threshold()`: 2 personas en servidores chicos, 3 en el resto, nunca 1 (decisión de jan).
- `MomentService`: guarda (con un resumen barato de IA que puede decir SKIP), elige callbacks
  con reglas de $0 y aplica los topes.
"""

import logging
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

from cachetools import TTLCache

logger = logging.getLogger("dalet.services.persona.moments")

LAUGH_WINDOW_SEC = 15 * 60
_LAUGH_EMOJI = {"😂", "🤣", "💀", "😭", "😹"}
_LAUGH_NAME_PARTS = ("laugh", "lol", "kek", "xd", "jaja", "lmao", "rofl")
_LAUGH_TEXT_RE = re.compile(
    r"^(?:[\s!.?]*(?:j+a+(?:j+a+)+|j+s+(?:j+s*)+|a?ja(?:ja)+|xd+|lol+|lmao+|lmfao+|k{3,}|ha(?:ha)+|jeje(?:je)*|rofl|💀|😂|🤣|😭)[\s!.?]*)+$",
    re.IGNORECASE,
)


def _env_int(name: str, default: int) -> int:
    try:
        return int((os.getenv(name) or "").strip() or default)
    except ValueError:
        return default


def enabled() -> bool:
    return (os.getenv("INSIDE_JOKES_ENABLED", "1") or "1").strip().lower() not in ("0", "false", "no", "off")


def is_laugh_text(text: str | None) -> bool:
    """True si el mensaje es SOLO risa ("jajaja", "xd", "💀💀", "LMAO")."""
    if not text:
        return False
    clean = re.sub(r"<a?:\w+:\d+>", " ", text).strip()
    return bool(clean) and len(clean) <= 60 and bool(_LAUGH_TEXT_RE.match(clean))


def is_laugh_reaction(emoji) -> bool:
    """Acepta un str (unicode) o un PartialEmoji/Emoji con .name."""
    name = getattr(emoji, "name", None)
    raw = str(emoji) if name is None else name
    if raw in _LAUGH_EMOJI:
        return True
    low = (raw or "").lower()
    return getattr(emoji, "id", None) is not None and any(p in low for p in _LAUGH_NAME_PARTS)


def moment_threshold(active_people_7d: int | None, log_age_days: float | None) -> int:
    """2 en servidores chicos (< MOMENT_SMALL_SERVER_ACTIVE activos en 7 días), 3 si no. Nunca 1.

    El log local se borra en cada deploy: si tiene menos de 3 días no se confía en el conteo.
    """
    big = max(2, _env_int("MOMENT_MIN_PEOPLE", 3))
    small_limit = _env_int("MOMENT_SMALL_SERVER_ACTIVE", 15)
    if active_people_7d is None or log_age_days is None or log_age_days < 3:
        return big
    return 2 if active_people_7d < small_limit else big


@dataclass
class TrackedLine:
    server_id: int
    channel_id: int
    text: str
    addressed_user_id: int | None
    context: str
    created_at: float
    milestone_id: int | None = None
    laughers: set = field(default_factory=set)
    promoted: bool = False


class LaughTracker:
    """Sus mensajes de los últimos 15 min y quién se rió (solo IDs)."""

    def __init__(self):
        self._lines: TTLCache = TTLCache(maxsize=500, ttl=LAUGH_WINDOW_SEC)

    def register(
        self,
        message_id: int,
        server_id: int,
        channel_id: int,
        text: str,
        addressed_user_id: int | None,
        context: str = "",
        milestone_id: int | None = None,
        now: float | None = None,
    ) -> None:
        if not enabled() or not message_id or not server_id:
            return
        self._lines[int(message_id)] = TrackedLine(
            int(server_id),
            int(channel_id),
            (text or "")[:200],
            addressed_user_id,
            (context or "")[:200],
            time.time() if now is None else now,
            milestone_id,
        )

    def get(self, message_id: int) -> TrackedLine | None:
        return self._lines.get(int(message_id)) if message_id else None

    def add_laugher(self, message_id: int, user_id: int, now: float | None = None) -> TrackedLine | None:
        """Suma a alguien que se rió. Devuelve la línea (para comprobar el umbral) o None si no aplica."""
        line = self.get(message_id)
        if line is None or line.promoted:
            return None
        now = time.time() if now is None else now
        if now - line.created_at > LAUGH_WINDOW_SEC:
            return None
        line.laughers.add(int(user_id))
        return line


SUMMARY_SYSTEM = (
    "You file away inside jokes for Dalet, a witty Discord bot. You get what someone said, Dalet's reply, "
    "and that several people laughed. Answer with exactly one line. "
    "Answer SKIP if the joke mocks a person for something sensitive (appearance, body, health, race, gender, "
    "sexuality, religion, family, money, a real-life mistake) or contains private information. "
    "Otherwise answer: <1-3 lowercase keywords> | <neutral one-line summary of the joke, max 25 words>. "
    "Example: times new roman | Dalet said Ana's CV font had 'Word 2003 office energy' and the chat lost it"
)


def parse_summary(raw: str | None) -> tuple[str, str] | None:
    if not raw:
        return None
    line = " ".join(str(raw).strip().split())
    if not line or line.upper().startswith("SKIP") or "|" not in line or len(line) > 260:
        return None
    kw, summary = (p.strip(" \"'") for p in line.split("|", 1))
    kw_words = re.findall(r"[a-záéíóúüñ0-9]{3,}", kw.lower())[:3]
    if not kw_words or len(summary) < 8:
        return None
    return " ".join(kw_words), summary[:200]


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _age_days(ts: str | None) -> float:
    if not ts:
        return 9999.0
    try:
        dt = datetime.strptime(str(ts)[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        return max(0.0, (datetime.now(timezone.utc) - dt).total_seconds() / 86400)
    except ValueError:
        return 9999.0


class MomentService:
    def __init__(self, repo=None):
        if repo is None:
            from database.repositories.moments_repository import moments_repo

            repo = moments_repo
        self.repo = repo
        self.tracker = LaughTracker()
        self._active_cache: TTLCache = TTLCache(maxsize=2000, ttl=3600)
        self._channel_callback: dict[int, float] = {}
        self._moments_cache: TTLCache = TTLCache(maxsize=2000, ttl=300)

    # -- tamaño del servidor --------------------------------------------------
    async def server_activity(self, server_id: int, bot_id: int | None = None) -> tuple[int | None, float | None]:
        if server_id in self._active_cache:
            return self._active_cache[server_id]
        result = (None, None)
        try:
            from database.sqlite_manager import SQLiteManager

            row = await SQLiteManager.fetch_one(
                "SELECT COUNT(DISTINCT UserID), MIN(Timestamp) FROM Messages WHERE ServerID = ? AND UserID != ? "
                "AND Timestamp >= datetime('now', '-7 days')",
                int(server_id),
                int(bot_id or 0),
            )
            oldest = await SQLiteManager.fetch_one(
                "SELECT MIN(Timestamp) FROM Messages WHERE ServerID = ?", int(server_id)
            )
            if row is not None:
                count = int(row[0] or 0)
                result = (count, _age_days(oldest[0] if oldest else None) if oldest and oldest[0] else None)
        except Exception as e:
            logger.debug(f"No se pudo contar actividad del servidor {server_id}: {e}")
        self._active_cache[server_id] = result
        return result

    # -- risas ---------------------------------------------------------------
    async def on_laugh(self, message_id: int, user, nlp_service, bot_id: int | None = None) -> int | None:
        """Llamar cuando alguien reacciona con risa o responde riéndose a un mensaje de Dalet."""
        if not enabled() or getattr(user, "bot", False):
            return None
        line = self.tracker.get(message_id)
        if line is None or line.promoted:
            return None
        if not await self._counts_as_laugher(user, line.server_id):
            return None
        line = self.tracker.add_laugher(message_id, user.id)
        if line is None:
            return None
        active, age = await self.server_activity(line.server_id, bot_id)
        if len(line.laughers) < moment_threshold(active, age):
            return None
        line.promoted = True
        return await self._save(line, nlp_service)

    @staticmethod
    async def _counts_as_laugher(user, server_id: int) -> bool:
        min_days = _env_int("MOMENT_MIN_MEMBER_DAYS", 3)
        joined = getattr(user, "joined_at", None)
        if min_days > 0:
            if joined is None:
                return False
            if (datetime.now(timezone.utc) - joined).total_seconds() < min_days * 86400:
                return False
        try:
            from services.privacy_service import privacy

            return await privacy.can_store(user.id, server_id)
        except Exception:
            return False

    async def _save(self, line: TrackedLine, nlp_service) -> int | None:
        try:
            from services.privacy_service import privacy

            if not await privacy.is_server_memory_enabled(line.server_id):
                return None
            if line.addressed_user_id and not await privacy.can_store(line.addressed_user_id, line.server_id):
                return None
        except Exception:
            return None
        if await self.repo.moments_saved_today(line.server_id) >= _env_int("MOMENTS_PER_SERVER_DAY", 3):
            return None
        if nlp_service is None:
            return None
        prompt = (
            f"Someone said: {line.context or '(nothing, she spoke on her own)'}\n"
            f"Dalet replied: {line.text}\n"
            f"{len(line.laughers)} different people laughed at Dalet's reply."
        )
        from services.ai_budget import set_ai_scope

        set_ai_scope(line.server_id, None, line.channel_id)  # lo paga el servidor, no quien se rió
        try:
            raw = await nlp_service.generate_reply(
                prompt,
                "moment summary",
                "moments",
                quick_line=True,
                system_prompt_override=SUMMARY_SYSTEM,
                max_tokens_override=60,
                quick_temperature=0.2,
            )
        except Exception as e:
            logger.debug(f"Resumen de momento falló: {e}")
            return None
        parsed = parse_summary(raw)
        if not parsed:
            return None
        keywords, summary = parsed
        mid = await self.repo.add_moment(
            line.server_id,
            line.channel_id,
            keywords,
            summary,
            line.text,
            list(line.laughers),
            line.addressed_user_id,
            milestone_id=line.milestone_id,
            max_per_server=_env_int("MOMENTS_MAX_PER_SERVER", 20),
            ttl_days=_env_int("MOMENT_TTL_DAYS", 45),
        )
        self._moments_cache.pop(line.server_id, None)
        if mid:
            logger.info(f"[MOMENT] guardado en servidor {line.server_id}: {keywords} | {summary}")
        return mid

    # -- callbacks -----------------------------------------------------------
    async def _moments(self, server_id: int) -> list[dict]:
        if server_id not in self._moments_cache:
            self._moments_cache[server_id] = await self.repo.list_moments(server_id)
        return self._moments_cache[server_id]

    async def pick_callback(
        self, server_id: int, channel_id: int, words: set[str], now: float | None = None
    ) -> dict | None:
        if not enabled() or not server_id or not words:
            return None
        now = time.time() if now is None else now
        per_day = _env_int("MOMENT_CALLBACKS_PER_CHANNEL_DAY", 1)
        last = self._channel_callback.get(channel_id)
        if per_day <= 0 or (last is not None and now - last < 86400 / per_day):
            return None
        cooldown_days = _env_int("MOMENT_COOLDOWN_DAYS", 3)
        best = None
        for m in await self._moments(server_id):
            if _age_days(m.get("created_at")) < 1:
                continue
            if m.get("last_used_at") and _age_days(m["last_used_at"]) < cooldown_days:
                continue
            overlap = set((m.get("keywords") or "").split()) & words
            if overlap and (best is None or len(overlap) > best[0]):
                best = (len(overlap), m)
        if best is None:
            return None
        self._channel_callback[channel_id] = now
        moment = best[1]
        # La inyección cuenta para el cooldown aunque no lo use: no se puede "farmear" repitiendo la palabra
        moment["last_used_at"] = _now_iso()
        try:
            await self.repo.execute(
                "UPDATE ServerMoments SET LastUsedAt = ? WHERE MomentID = ?", moment["last_used_at"], int(moment["id"])
            )
        except Exception:
            pass
        return moment

    @staticmethod
    def callback_line(moment: dict) -> str:
        return (
            f"[Chiste interno del servidor] {moment['summary']}. Puedes aludirlo de pasada si encaja natural; "
            "nunca lo expliques ni lo repitas literal."
        )

    async def note_reply(self, moment: dict | None, reply: str) -> bool:
        """Si su respuesta comparte una palabra clave con el momento, cuenta como usado."""
        if not moment or not reply:
            return False
        reply_words = set(re.findall(r"[a-záéíóúüñ0-9]{3,}", reply.lower()))
        if set((moment.get("keywords") or "").split()) & reply_words:
            await self.repo.mark_moment_used(moment["id"])
            self._moments_cache.pop(moment.get("server_id"), None)
            return True
        return False


_shared: MomentService | None = None


def get_moment_service() -> MomentService:
    global _shared
    if _shared is None:
        _shared = MomentService()
    return _shared
