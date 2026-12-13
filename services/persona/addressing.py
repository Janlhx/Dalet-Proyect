"""¿Le están hablando a Dalet? (Spec-026, sección 7).

Antes bastaba con que la palabra "dalet" apareciera EN CUALQUIER PARTE del mensaje
(incluso dentro de otra palabra, como "daleth") para que respondiera, y además
`mentioned_in()` de discord.py devuelve True con @everyone/@here.

Ahora la decisión es una cascada: reglas baratas y deterministas primero y, solo para
los casos dudosos, un juez de IA muy pequeño. Ante la duda, NO responder: si Dalet no
contesta, la persona puede hacerle @; si contesta sin que le hablen, molesta y gasta
presupuesto.

Este módulo es lógica pura (sin Discord ni red) salvo `judge_addressing`, que recibe el
servicio NLP por parámetro para poder probarlo con un doble.
"""
from __future__ import annotations

import asyncio
import logging
import re
import unicodedata

logger = logging.getLogger("dalet.persona.addressing")

YES = "yes"
NO = "no"
AMBIGUOUS = "ambiguous"

MODE_ALL = "all"          # cascada completa (por defecto)
MODE_MENTION = "mention"  # solo @Dalet o responder a un mensaje suyo
MODE_OFF = "off"          # no responde por nombre ni mención
REPLY_MODES = (MODE_ALL, MODE_MENTION, MODE_OFF)

EDGE_TOKENS = 2           # el nombre en las 2 primeras o 2 últimas palabras cuenta como vocativo
CONTEXT_WINDOW_S = 120    # si Dalet le respondió a esta persona aquí hace <120 s, el nombre basta
MIN_CUSTOM_NAME_LEN = 3   # nombres personalizados más cortos se ignoran (demasiados falsos positivos)

_DISCORD_TOKENS = re.compile(
    r"<a?:\w+:\d+>"        # emoji personalizado
    r"|<@[!&]?\d+>"        # menciones de usuario o rol
    r"|<#\d+>"             # menciones de canal
    r"|<t:\d+(?::\w)?>"    # timestamps
    r"|@(?:everyone|here)"
)
_URL = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_WORD = re.compile(r"[^\W_]+", re.UNICODE)


def _fold(text: str) -> str:
    """Minúsculas y sin acentos ("Dálet" == "dalet")."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def tokenize(text: str) -> list[str]:
    """Palabras del mensaje, sin menciones, emojis, URLs ni puntuación."""
    cleaned = _URL.sub(" ", _DISCORD_TOKENS.sub(" ", text or ""))
    return _WORD.findall(_fold(cleaned))


def name_variants(custom_name: str | None) -> list[list[str]]:
    """Nombres a buscar como secuencia de palabras: siempre "dalet" y el personalizado si es válido."""
    variants = [["dalet"]]
    custom = tokenize(custom_name or "")
    if custom and len("".join(custom)) >= MIN_CUSTOM_NAME_LEN and custom not in variants:
        variants.append(custom)
    return variants


def find_name(tokens: list[str], variants: list[list[str]]) -> list[tuple[int, int]]:
    """Posiciones (inicio, fin exclusivo) donde aparece algún nombre como palabras completas."""
    hits = []
    for name in variants:
        n = len(name)
        for i in range(len(tokens) - n + 1):
            if tokens[i:i + n] == name:
                hits.append((i, i + n))
    return hits


def decide(
    content: str,
    *,
    custom_name: str | None = None,
    bot_mentioned: bool = False,
    reply_to_bot: bool = False,
    mention_everyone: bool = False,
    recent_conversation: bool = False,
    mode: str = MODE_ALL,
) -> str:
    """Devuelve YES, NO o AMBIGUOUS (este último solo lo resuelve el juez de IA)."""
    if mode == MODE_OFF:
        return NO
    # 1. Mención real a Dalet o respuesta a un mensaje suyo: siempre sí
    if bot_mentioned or reply_to_bot:
        return YES
    # Modo "solo mención": nada más cuenta
    if mode == MODE_MENTION:
        return NO
    # 2. @everyone/@here es un anuncio para todos, no una conversación con ella
    if mention_everyone:
        return NO

    tokens = tokenize(content)
    hits = find_name(tokens, name_variants(custom_name))
    # 6. Sin nombre como palabra completa: no (la proactividad va por separado)
    if not hits:
        return NO
    # 3. Posición: el nombre al principio o al final funciona como vocativo
    last = len(tokens)
    for start, end in hits:
        if start < EDGE_TOKENS or end > last - EDGE_TOKENS:
            return YES
    # 4. Contexto: ya estaban hablando hace un momento
    if recent_conversation:
        return YES
    # 5. Nombre en medio de la frase: puede ser A ella o SOBRE ella
    return AMBIGUOUS


def judge_prompt(content: str, bot_name: str = "Dalet") -> str:
    text = " ".join((content or "").split())[:400]
    return (
        f"Is this Discord message speaking TO {bot_name} (addressing her) "
        f"or only ABOUT her? Answer with one letter: A (to her) or B (about her).\n"
        f"Message: {text}"
    )


def parse_judge_answer(answer: str | None) -> bool:
    """True solo si el modelo contestó claramente "A"."""
    letters = re.findall(r"[A-Za-z]+", answer or "")
    return bool(letters) and letters[0].upper() == "A"


async def judge_addressing(nlp_service, content: str, bot_name: str = "Dalet", timeout: float = 3.0) -> bool:
    """Juez barato para los casos dudosos. Cualquier error, timeout o presupuesto agotado = no."""
    judge = getattr(nlp_service, "judge_short", None)
    if judge is None:
        return False
    try:
        answer = await asyncio.wait_for(judge(judge_prompt(content, bot_name), timeout=timeout), timeout=timeout + 0.5)
    except Exception as e:
        logger.debug(f"Juez de destinatario falló, se asume que no le hablan: {e}")
        return False
    return parse_judge_answer(answer)
