"""
Límite de tokens por minuto (TPM) del plan gratis de Groq.

Groq rechaza con 413 ("Request too large ... TPM limit 8000") cualquier petición cuyo prompt
más max_tokens pase el límite por minuto del modelo, así que se estima antes de llamar:
- GROQ_TPM_LIMIT (default 8000): el límite de la cuenta.
- Memoria: se apunta al 75% del límite (~6000 con el default) porque la estimación es aproximada.
- Chat: el prompt de sistema de Dalet ya ronda los 5.5-6k tokens, así que ahí se usa el 95%
  (~7600) y se recorta el historial del canal; con el 75% Groq no serviría nunca de respaldo.
- La estimación es conservadora (1 token cada 3.5 caracteres): el tokenizer real suele dar menos.
"""

import math
import os

DEFAULT_GROQ_TPM_LIMIT = 8000
MEMORY_SHARE = 0.75
CHAT_SHARE = 0.95
_CHARS_PER_TOKEN = 3.5
_PER_MESSAGE_OVERHEAD = 8


def groq_tpm_limit() -> int:
    try:
        value = int((os.getenv("GROQ_TPM_LIMIT") or "").strip() or DEFAULT_GROQ_TPM_LIMIT)
    except ValueError:
        return DEFAULT_GROQ_TPM_LIMIT
    return value if value > 0 else DEFAULT_GROQ_TPM_LIMIT


def groq_request_budget(share: float = MEMORY_SHARE) -> int:
    """Tokens máximos (prompt + max_tokens) que se mandan en una petición a Groq."""
    return int(groq_tpm_limit() * share)


def estimate_tokens(*texts: str) -> int:
    """Estimación conservadora de tokens de varios mensajes."""
    return sum(math.ceil(len(t or "") / _CHARS_PER_TOKEN) + _PER_MESSAGE_OVERHEAD for t in texts)


def keep_tail(text: str, max_tokens: int) -> str:
    """Recorta `text` a ~max_tokens quedándose con el final (lo más reciente del historial)."""
    if max_tokens <= 0:
        return ""
    max_chars = int(max_tokens * _CHARS_PER_TOKEN)
    if len(text or "") <= max_chars:
        return text or ""
    tail = text[-max_chars:]
    cut = tail.find("\n")
    if 0 <= cut < len(tail) // 3:
        tail = tail[cut + 1 :]
    return tail
