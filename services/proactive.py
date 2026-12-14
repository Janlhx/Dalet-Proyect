"""
Spec-027: reglas del modo proactivo (cuándo Dalet se mete sola en una conversación).

Este módulo no habla con Discord ni con la IA: solo decide. Así se puede probar sin bot.

Defensa por diseño (no depender de que la gente se porte bien):
- Cuenta PERSONAS, no mensajes: hace falta que al menos PROACTIVE_MIN_AUTHORS humanos distintos
  hayan escrito en los últimos PROACTIVE_ACTIVE_WINDOW_SEC segundos, y cada autor aporta como máximo
  la mitad de MIN_MESSAGES_BETWEEN_REPLIES al umbral. Una sola persona haciendo spam nunca la activa.
- Topes por canal en una ventana MÓVIL de 60 minutos: PROACTIVE_MAX_MESSAGES_PER_CHANNEL_HOUR líneas
  habladas y PROACTIVE_MAX_REACTIONS_PER_CHANNEL_HOUR reacciones. Una hora muy animada no la calla el
  resto del día: en cuanto la intervención más vieja sale de la ventana, vuelve a poder hablar.
  Viven en memoria (un reinicio los pone a cero; como mucho dura una hora). El freno total del día es
  el presupuesto proactivo en tokens, que sí es persistente (services/ai_budget.py).
- Pre-filtro barato: antes de la llamada cara se pregunta al juez de una letra (Spec-026) si un amigo
  ingenioso hablaría ahora. Solo con "Y" se hace la llamada completa.
- Observabilidad: cada decisión deja un motivo y unos contadores del día para el Dashboard.

Privacidad: el estado por canal solo guarda IDs de autor y marcas de tiempo (sin texto), en RAM,
y caduca a los PROACTIVE_ACTIVE_WINDOW_SEC segundos. El pre-filtro lee el historial del canal en el
momento (no lo guarda) y nunca usa memorias personales.
"""
import logging
import os
import random
import re
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timezone

logger = logging.getLogger("dalet.services.proactive")

# Comportamiento base (igual que antes de Spec-027)
BASE_RESPONSE_RATE = 0.30  # Probabilidad base de intervenir al cumplir el umbral
COOLDOWN_TIME = 45         # Segundos mínimos entre intervenciones por canal
MIN_MESSAGES_BETWEEN_REPLIES = 6
MAX_MESSAGES_WINDOW = 20
REACTION_COOLDOWN = 180.0  # Segundos entre reacciones con emoji por canal

# Motivos de decisión (los que llegan al log INFO y al Dashboard)
SKIP_REASONS = (
    "cooldown", "few_messages", "not_meaningful", "few_authors", "chance",
    "cap", "budget", "ratelimit", "other_bot", "prefilter_N", "pass", "error",
)

PREFILTER_LINES = 6
PREFILTER_LINE_CHARS = 160


def _env_int(name: str, default: int) -> int:
    try:
        return int((os.getenv(name) or "").strip() or default)
    except ValueError:
        return default


@dataclass(frozen=True)
class ProactiveSettings:
    min_authors: int = 2
    active_window_sec: int = 600
    max_messages_per_hour: int = 6
    max_reactions_per_hour: int = 12

    @classmethod
    def from_env(cls) -> "ProactiveSettings":
        return cls(
            min_authors=max(1, _env_int("PROACTIVE_MIN_AUTHORS", 2)),
            active_window_sec=max(30, _env_int("PROACTIVE_ACTIVE_WINDOW_SEC", 600)),
            max_messages_per_hour=max(0, _env_int("PROACTIVE_MAX_MESSAGES_PER_CHANNEL_HOUR", 6)),
            max_reactions_per_hour=max(0, _env_int("PROACTIVE_MAX_REACTIONS_PER_CHANNEL_HOUR", 12)),
        )


def is_meaningful(content: str) -> bool:
    """¿El mensaje tiene sustancia conversacional? (descarta monosílabos, risas sueltas o links puros)."""
    if not content:
        return False
    cleaned = re.sub(r"<@!?\d+>|<a?:[a-zA-Z0-9_]+:\d+>|https?://\S+", "", content).strip()
    if len(cleaned) < 12:
        return False
    words = [w for w in cleaned.split() if len(w) > 1]
    if len(words) < 3:
        return False
    filler_pattern = r"^(?:(?:ja)+|(?:je)+|xd+|lol+|lmao+|ok+|si+|sí+|no+|wtf+|\?+|!+|\s+)+$"
    if re.match(filler_pattern, cleaned, flags=re.IGNORECASE):
        return False
    return True


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def new_channel_state() -> dict:
    """Estado nuevo de un canal. last_reply_time empieza en 0: un canal nuevo NO hereda el cooldown
    de otro canal (antes copiaba el last_reply_time global del cog)."""
    return {
        "count": 0,               # mensajes vistos desde la última intervención (todas las personas)
        "carry": 0,               # crédito que queda tras un [PASS] para no esperar el umbral completo
        "per_author": {},         # author_id -> mensajes desde la última intervención
        "authors": deque(),       # (timestamp, author_id) de la ventana activa
        "last_reply_time": 0.0,
    }


class ProactiveGate:
    def __init__(self, settings: ProactiveSettings | None = None, rng=None):
        self.settings = settings or ProactiveSettings.from_env()
        self._rng = rng or random.random
        self._day = _today()
        # channel_id -> {"spoke": deque[ts], "reacted": deque[ts]} de la última hora (ventana móvil)
        self._recent: dict[int, dict] = defaultdict(lambda: {"spoke": deque(), "reacted": deque()})
        self.counters = self._empty_counters()

    # -- día UTC -------------------------------------------------------------
    @staticmethod
    def _empty_counters() -> dict:
        return {
            "evaluated": 0, "prefilter_yes": 0, "prefilter_no": 0,
            "spoke": 0, "reacted": 0, "passed": 0,
            "skipped": {r: 0 for r in SKIP_REASONS if r not in ("prefilter_N", "pass")},
        }

    def _roll_day(self) -> None:
        today = _today()
        if today != self._day:
            self._day = today
            self.counters = self._empty_counters()

    @property
    def day(self) -> str:
        self._roll_day()
        return self._day

    # -- umbral por personas -------------------------------------------------
    @property
    def per_author_cap(self) -> int:
        return max(1, MIN_MESSAGES_BETWEEN_REPLIES // 2)

    def effective_count(self, state: dict) -> int:
        """Mensajes que cuentan para el umbral: cada autor aporta como máximo per_author_cap."""
        cap = self.per_author_cap
        return state.get("carry", 0) + sum(min(n, cap) for n in state.get("per_author", {}).values())

    def active_authors(self, state: dict, now: float) -> int:
        window = self.settings.active_window_sec
        authors = state["authors"]
        while authors and now - authors[0][0] > window:
            authors.popleft()
        return len({aid for _, aid in authors})

    def observe(self, state: dict, channel_id, author_id, content: str, now: float | None = None) -> tuple[bool, str]:
        """
        Registra un mensaje humano en el canal y decide si vale la pena evaluar una intervención.
        Devuelve (True, "ok") o (False, motivo). No llama a la IA.
        """
        now = time.time() if now is None else now
        self._roll_day()
        self.counters["evaluated"] += 1

        state["count"] = state.get("count", 0) + 1
        if author_id is not None:
            state["per_author"][author_id] = state["per_author"].get(author_id, 0) + 1
            state["authors"].append((now, author_id))
        authors_now = self.active_authors(state, now)

        if now - state.get("last_reply_time", 0.0) < COOLDOWN_TIME:
            return self._skip("cooldown")
        if self.effective_count(state) < MIN_MESSAGES_BETWEEN_REPLIES:
            return self._skip("few_messages")
        # Si el mensaje es trivial, mantener el contador y esperar el siguiente con sustancia
        if content and not is_meaningful(content):
            return self._skip("not_meaningful")
        # Estos dos cortes "consumen" la evaluación (pausa corta) para no repetir el log en cada mensaje
        if authors_now < self.settings.min_authors:
            self.pause(state, now)
            return self._skip("few_authors")
        if self.lines_capped(channel_id, now):
            self.pause(state, now)
            return self._skip("cap")

        # Al llegar al tope de la ventana, intervención garantizada sobre este mensaje con sustancia
        if state["count"] >= MAX_MESSAGES_WINDOW:
            return True, "ok"
        progress = (state["count"] - MIN_MESSAGES_BETWEEN_REPLIES) / max(
            1, MAX_MESSAGES_WINDOW - MIN_MESSAGES_BETWEEN_REPLIES
        )
        progress = max(0.0, progress)
        dynamic_prob = BASE_RESPONSE_RATE + (1.0 - BASE_RESPONSE_RATE) * (progress * 0.5)
        if self._rng() < dynamic_prob:
            return True, "ok"
        return self._skip("chance")

    def _skip(self, reason: str) -> tuple[bool, str]:
        self.counters["skipped"][reason] = self.counters["skipped"].get(reason, 0) + 1
        return False, reason

    # -- topes por hora (ventana móvil de 60 min) ----------------------------
    CAP_WINDOW_SEC = 3600

    def _window(self, channel_id, kind: str, now: float | None = None) -> deque:
        now = time.time() if now is None else now
        hits = self._recent[channel_id][kind]
        while hits and now - hits[0] >= self.CAP_WINDOW_SEC:
            hits.popleft()
        return hits

    def lines_capped(self, channel_id, now: float | None = None) -> bool:
        if channel_id is None:
            return False
        return len(self._window(channel_id, "spoke", now)) >= self.settings.max_messages_per_hour

    def reactions_capped(self, channel_id, now: float | None = None) -> bool:
        if channel_id is None:
            return False
        return len(self._window(channel_id, "reacted", now)) >= self.settings.max_reactions_per_hour

    def last_hour(self, channel_id, now: float | None = None) -> dict:
        """Líneas y reacciones del canal en los últimos 60 minutos."""
        if channel_id not in self._recent:
            return {"spoke": 0, "reacted": 0}
        return {
            "spoke": len(self._window(channel_id, "spoke", now)),
            "reacted": len(self._window(channel_id, "reacted", now)),
        }

    # -- resultado de una evaluación -----------------------------------------
    def pause(self, state: dict, now: float | None = None) -> None:
        """Tras una evaluación sin intervención ([PASS], pre-filtro N, tope...): pausa corta y medio umbral."""
        now = time.time() if now is None else now
        state["count"] = MIN_MESSAGES_BETWEEN_REPLIES // 2
        state["carry"] = MIN_MESSAGES_BETWEEN_REPLIES // 2
        state["per_author"] = {}
        state["last_reply_time"] = now - (COOLDOWN_TIME // 2)

    def record_skip(self, state: dict, channel_id, reason: str, now: float | None = None) -> None:
        """Una evaluación que pasó el umbral pero se cortó (cap, budget, ratelimit, prefilter_N, pass, error)."""
        self._roll_day()
        if reason == "prefilter_N":
            self.counters["prefilter_no"] += 1
        elif reason == "pass":
            self.counters["passed"] += 1
        else:
            self.counters["skipped"][reason] = self.counters["skipped"].get(reason, 0) + 1
        self.pause(state, now)
        log_decision(channel_id, reason)

    def record_prefilter_yes(self) -> None:
        self._roll_day()
        self.counters["prefilter_yes"] += 1

    def record_outcome(self, state: dict, channel_id, spoke: bool, reacted: bool, now: float | None = None) -> None:
        """Dalet habló y/o reaccionó: reinicia el umbral del canal y suma a los topes de la hora."""
        now = time.time() if now is None else now
        self._roll_day()
        if not (spoke or reacted):
            return self.record_skip(state, channel_id, "pass", now)
        window = self._recent[channel_id]
        if spoke:
            window["spoke"].append(now)
            self.counters["spoke"] += 1
        if reacted:
            window["reacted"].append(now)
            self.counters["reacted"] += 1
        state["count"] = 0
        state["carry"] = 0
        state["per_author"] = {}
        state["last_reply_time"] = now
        log_decision(channel_id, "spoke" if spoke else "reacted")

    def stats(self) -> dict:
        """Contadores de hoy (UTC) para el Dashboard."""
        self._roll_day()
        c = self.counters
        return {
            "day": self._day,
            "evaluated": c["evaluated"],
            "prefilter_yes": c["prefilter_yes"],
            "prefilter_no": c["prefilter_no"],
            "spoke": c["spoke"],
            "reacted": c["reacted"],
            "passed": c["passed"],
            "skipped": dict(c["skipped"]),
            "limits": {
                "min_authors": self.settings.min_authors,
                "active_window_sec": self.settings.active_window_sec,
                "max_messages_per_channel_hour": self.settings.max_messages_per_hour,
                "max_reactions_per_channel_hour": self.settings.max_reactions_per_hour,
            },
        }


def limits_text(lang: str = "en") -> str:
    """Línea localizada con los límites del modo proactivo (la usan /proactive y d.proactive add)."""
    from ui.locales import t
    from services.ai_budget import ai_budget
    st = proactive_gate.settings
    return t(
        "admin.proactive_limits", lang,
        authors=st.min_authors, lines=st.max_messages_per_hour, reactions=st.max_reactions_per_hour,
        share=int(round(ai_budget.proactive_share * 100)),
    )


def log_decision(channel_id, reason: str) -> None:
    """Una línea INFO por decisión que pasó el umbral (las de bajo nivel van a DEBUG para no inundar)."""
    if reason in ("spoke", "reacted", "pass"):
        logger.info(f"[PROACTIVE] {reason} channel={channel_id}")
    else:
        logger.info(f"[PROACTIVE] skip reason={reason} channel={channel_id}")


# -- pre-filtro barato --------------------------------------------------------
def build_prefilter_prompt(lines: list[tuple[str, str]], bot_name: str = "Dalet") -> str:
    """lines: [(autor, texto)] del más antiguo al más reciente. Sin memorias personales, texto recortado."""
    rendered = []
    for author, text in lines[-PREFILTER_LINES:]:
        text = re.sub(r"<@[!&]?\d+>", "@user", str(text or ""))
        text = re.sub(r"<a?:([a-zA-Z0-9_]+):\d+>", r":\1:", text)
        text = re.sub(r"\s+", " ", text).strip()
        if len(text) > PREFILTER_LINE_CHARS:
            text = text[:PREFILTER_LINE_CHARS] + "..."
        if text:
            rendered.append(f"{str(author)[:32]}: {text}")
    chat = "\n".join(rendered) or "(empty)"
    return (
        f"This is a group chat on Discord. {bot_name} is a witty member of the chat who was not addressed.\n"
        f"Recent messages:\n{chat}\n\n"
        "Would a witty friend naturally chime in right now? Answer Y or N."
    )


def parse_prefilter(answer) -> bool:
    """Solo un "Y" claro cuenta como sí. Vacío, error o cualquier otra cosa: no."""
    if not answer:
        return False
    first = str(answer).strip().strip("*`\"' .").upper()[:1]
    return first == "Y"


async def run_prefilter(nlp, lines: list[tuple[str, str]], bot_name: str = "Dalet", timeout: float = 3.0) -> bool:
    """Pregunta al juez barato (NLPService.judge_short). Fallo, timeout o presupuesto agotado: False."""
    judge = getattr(nlp, "judge_short", None)
    if judge is None:
        return False
    try:
        answer = await judge(build_prefilter_prompt(lines, bot_name), max_tokens=3, timeout=timeout)
    except Exception as e:
        logger.debug(f"[PROACTIVE] pre-filtro falló: {e}")
        return False
    return parse_prefilter(answer)


proactive_gate = ProactiveGate()
