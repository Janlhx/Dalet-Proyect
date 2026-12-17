"""Dial de tono adaptativo (Spec-024).

La personalidad base (services/nlp/prompts.py) es el NÚCLEO fijo de Dalet.
Este módulo calcula, por cada respuesta, un "dial" de sarcasmo a partir de:
  - familiaridad: cuánto conoce Dalet a esta persona EN ESTE servidor
  - ánimo del mensaje: lo que ya clasifica el router (casual/banter/frustrated/serious)
y lo traduce en 2-3 líneas claras para el prompt.
"""

from __future__ import annotations

import difflib
import re
import time
from collections import deque
from dataclasses import dataclass

# --- Familiaridad -----------------------------------------------------------

FAMILIARITY_NEW = "new"
FAMILIARITY_REGULAR = "regular"
FAMILIARITY_CLOSE = "close"

# Umbrales (mensajes del usuario en el servidor y días distintos activos)
REGULAR_MIN_MESSAGES = 50
REGULAR_MIN_DAYS = 3
CLOSE_MIN_MESSAGES = 500
CLOSE_MIN_DAYS = 14

_BANTER_HINTS = (
    "banter",
    "sarcasmo pesado",
    "humor ácido",
    "humor acido",
    "le gusta que lo piquen",
    "le gusta que la piquen",
    "roast",
    "heavy sarcasm",
    "trash talk",
)


def classify_familiarity(total_messages: int, days_active: int, persona_l3: str = "") -> str:
    """Devuelve new / regular / close.

    Un perfil L3 existente convierte "new" en "regular"; un L3 que diga que le gusta el banter
    convierte "regular" en "close" (nunca salta dos niveles de golpe).
    """
    total_messages = int(total_messages or 0)
    days_active = int(days_active or 0)
    if total_messages >= CLOSE_MIN_MESSAGES and days_active >= CLOSE_MIN_DAYS:
        level = FAMILIARITY_CLOSE
    elif total_messages >= REGULAR_MIN_MESSAGES and days_active >= REGULAR_MIN_DAYS:
        level = FAMILIARITY_REGULAR
    else:
        level = FAMILIARITY_NEW

    l3 = (persona_l3 or "").lower().strip()
    # Si Dalet ya tiene un perfil L3 de la persona (guardado en Turso, sobrevive a los redeploys
    # aunque la tabla Messages local se vacíe), ya no es una desconocida: mínimo "regular".
    if level == FAMILIARITY_NEW and l3:
        level = FAMILIARITY_REGULAR
    elif level == FAMILIARITY_REGULAR and any(h in l3 for h in _BANTER_HINTS):
        level = FAMILIARITY_CLOSE
    return level


# --- Dial ---------------------------------------------------------------------

_BASE_LEVEL = {FAMILIARITY_NEW: 1, FAMILIARITY_REGULAR: 2, FAMILIARITY_CLOSE: 3}
_MOOD_NUDGE = {"banter": 1, "frustrated": -1, "serious": -1, "casual": 0}


@dataclass(frozen=True)
class ToneDial:
    familiarity: str
    mood: str
    level: int  # 0 = cálida y directa ... 3 = sarcasmo completo

    def to_prompt(self, language: str = "en") -> str:
        return build_tone_block(self, language)


def compute_tone(familiarity: str, mood: str = "casual") -> ToneDial:
    base = _BASE_LEVEL.get(familiarity, 1)
    level = max(0, min(3, base + _MOOD_NUDGE.get(mood, 0)))
    return ToneDial(familiarity=familiarity, mood=mood or "casual", level=level)


_LEVEL_TEXT_EN = {
    0: "Tone right now: warm and direct. Keep your voice, but no jabs at the person; help first, one light dry remark at most.",
    1: "Tone right now: dry and playful. Aim the wit at the situation, not at the person. No insults, no teasing about their skill or intelligence.",
    2: "Tone right now: your normal sarcastic self. Light teasing of the person is fine if it is clearly friendly.",
    3: "Tone right now: full banter. You know this person well; give it right back, sharper than usual, still never cruel.",
}
_LEVEL_TEXT_ES = {
    0: "Tono ahora: cálida y directa. Mantén tu voz, pero sin pullas a la persona; primero ayuda, como mucho un comentario seco.",
    1: "Tono ahora: seca y juguetona. Apunta el ingenio a la situación, no a la persona. Sin insultos ni burlas sobre su nivel o inteligencia.",
    2: "Tono ahora: tu sarcasmo normal. Puedes picar un poco a la persona si es claramente amistoso.",
    3: "Tono ahora: banter completo. Conoces bien a esta persona; devuélvele el golpe, más afilada de lo normal, pero nunca cruel.",
}
_FAMILIARITY_TEXT_EN = {
    FAMILIARITY_NEW: "You barely know this person yet.",
    FAMILIARITY_REGULAR: "This person is a regular here.",
    FAMILIARITY_CLOSE: "This person is one of the regulars you joke with a lot.",
}
_FAMILIARITY_TEXT_ES = {
    FAMILIARITY_NEW: "Apenas conoces a esta persona.",
    FAMILIARITY_REGULAR: "Esta persona es habitual en el server.",
    FAMILIARITY_CLOSE: "Esta persona es de las habituales con las que bromeas mucho.",
}


def build_tone_block(dial: ToneDial, language: str = "en", calibration: str = "") -> str:
    is_es = str(language).lower().strip() == "es"
    fam = (_FAMILIARITY_TEXT_ES if is_es else _FAMILIARITY_TEXT_EN).get(dial.familiarity, "")
    lvl = (_LEVEL_TEXT_ES if is_es else _LEVEL_TEXT_EN)[dial.level]
    header = "[DIAL DE TONO]" if is_es else "[TONE DIAL]"
    lines = [header, f"{fam} {lvl}".strip()]
    if calibration:
        label = (
            "Lo que sabes de esta persona (úsalo para el tono, no lo saques a colación)"
            if is_es
            else "What you know about this person (use it to set your tone, don't bring it up)"
        )
        lines.append(f"{label}: {calibration.strip()[:240]}")
    return "\n".join(lines)


# --- Anti-repetición ------------------------------------------------------------

SIMILARITY_THRESHOLD = 0.75
OPENING_WORDS = 4
_WORD_RE = re.compile(r"\w+", re.UNICODE)


def _normalize(text: str) -> str:
    text = re.sub(r"\[(?:REACTION|CUSTOM_EMOJI):[^\]]*\]", "", text or "", flags=re.I)
    return " ".join(_WORD_RE.findall(text.lower()))


def is_too_similar(candidate: str, previous: list[str] | deque, threshold: float = SIMILARITY_THRESHOLD) -> bool:
    """True si `candidate` repite casi igual una respuesta reciente (o arranca con las mismas 4 palabras)."""
    cand = _normalize(candidate)
    if not cand:
        return False
    cand_open = cand.split()[:OPENING_WORDS]
    for prev in previous:
        p = _normalize(prev)
        if not p:
            continue
        if cand == p:
            return True
        if len(cand_open) == OPENING_WORDS and p.split()[:OPENING_WORDS] == cand_open:
            return True
        if difflib.SequenceMatcher(None, cand, p).ratio() >= threshold:
            return True
    return False


class RecentReplies:
    """Últimas N respuestas de Dalet por canal (en memoria, se pierde al reiniciar: es a propósito)."""

    def __init__(self, per_channel: int = 8, max_channels: int = 2000):
        self.per_channel = per_channel
        self.max_channels = max_channels
        self._data: dict[int, deque] = {}

    def get(self, channel_id: int) -> deque:
        return self._data.get(channel_id, deque())

    def add(self, channel_id: int, reply: str) -> None:
        if not reply:
            return
        if channel_id not in self._data and len(self._data) >= self.max_channels:
            self._data.pop(next(iter(self._data)))
        self._data.setdefault(channel_id, deque(maxlen=self.per_channel)).append(reply)


def pick_non_repeating(options: list[str], last: str | None) -> str:
    """Elige una opción distinta de la última enviada (rotación sin repetir)."""
    pool = [o for o in options if o != last] or list(options)
    idx = int(time.time() * 1000) % len(pool)
    return pool[idx]
