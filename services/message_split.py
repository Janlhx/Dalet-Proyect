"""
Partir respuestas largas en trozos de como mucho 2000 caracteres (límite de Discord).

Discord rechaza con 400 cualquier mensaje de más de 2000 caracteres. Antes Dalet reintentaba
el mismo texto por otro camino y volvía a fallar. Ahora se parte en orden de preferencia:
párrafo, salto de línea, espacio y, como último recurso, corte duro. Si un corte cae dentro de
un bloque de código ```, se cierra al final del trozo y se reabre (con el mismo lenguaje) al
principio del siguiente.
"""

from __future__ import annotations

DISCORD_LIMIT = 2000
_FENCE = "```"
_CLOSE = "\n```"


def _fence_state(text: str, start_lang: str | None) -> str | None:
    """Lenguaje del bloque ``` abierto al final de `text` (None si no queda ninguno abierto).
    `start_lang` es el estado al empezar ("" = bloque abierto sin lenguaje)."""
    lang = start_lang
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped.startswith(_FENCE):
            if lang is None:
                lang = stripped[3:].strip().split(" ")[0] if len(stripped) > 3 else ""
            else:
                lang = None
    return lang


def _best_cut(text: str, limit: int) -> int:
    """Posición donde cortar `text` (> 0 y <= limit)."""
    window = text[:limit]
    for sep in ("\n\n", "\n", " "):
        idx = window.rfind(sep)
        if idx > 0:
            return idx + len(sep)
    return limit


def split_message(text: str, limit: int = DISCORD_LIMIT) -> list[str]:
    """Devuelve trozos no vacíos de como mucho `limit` caracteres."""
    if not text:
        return []
    if len(text) <= limit:
        return [text]

    chunks: list[str] = []
    rest = text
    open_lang: str | None = None  # bloque ``` abierto que arrastra el trozo actual
    while rest:
        prefix = f"{_FENCE}{open_lang}\n" if open_lang is not None else ""
        budget = limit - len(prefix)
        if len(rest) <= budget:
            piece = prefix + rest
            if piece.strip():
                chunks.append(piece)
            break

        # Reservar sitio para cerrar el bloque si el corte queda dentro de uno
        cut = _best_cut(rest, budget - len(_CLOSE))
        body = rest[:cut]
        state = _fence_state(body, open_lang)
        if state is None:
            # Sin bloque abierto: aprovechar todo el presupuesto si se puede
            cut_full = _best_cut(rest, budget)
            if _fence_state(rest[:cut_full], open_lang) is None:
                cut, body = cut_full, rest[:cut_full]
        piece = prefix + body.rstrip("\n") if state is not None else prefix + body
        if state is not None:
            piece += _CLOSE
        if piece.strip():
            chunks.append(piece)
        rest = rest[cut:]
        open_lang = state
        if state is not None:
            rest = rest.lstrip("\n")
    return chunks
