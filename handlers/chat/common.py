"""Piezas compartidas de handlers/dalet_nlpchat.py (Spec-034)."""

import logging

try:
    from cachetools import TTLCache
except ImportError:

    class TTLCache(dict):  # Fallback ligero para entornos de CI/tests sin cachetools
        def __init__(self, maxsize=1000, ttl=3600, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.maxsize = maxsize
            self.ttl = ttl


logger = logging.getLogger("dalet.handlers.nlp")


# Configuración de comportamiento proactivo y reactivo
BASE_RESPONSE_RATE = 0.30  # Probabilidad base de intervenir proactivamente al cumplir umbral


COOLDOWN_TIME = 45  # Segundos mínimos entre intervenciones proactivas por canal


MIN_MESSAGES_BETWEEN_REPLIES = 6


MAX_MESSAGES_WINDOW = 20


REACTIVE_SESSION_MAX = 12


REACTIVE_SESSION_COOLDOWN = 2


REPEAT_NOTICE_KEYS = ("chat.repeat_1", "chat.repeat_2", "chat.repeat_3")  # Spec-024: avisos localizados, sin repetir


# Variantes de cada aviso fijo (ui/locales.py). Se elige una al azar sin repetir la última del canal.
NOTICE_KEYS = {
    "cooldown_session": ("chat.cooldown_session", "chat.cooldown_session_2", "chat.cooldown_session_3"),
    "cooldown_user": ("chat.cooldown_user", "chat.cooldown_user_2", "chat.cooldown_user_3"),
    "cooldown_busy": ("chat.cooldown_busy", "chat.cooldown_busy_2", "chat.cooldown_busy_3"),
    "repeat": REPEAT_NOTICE_KEYS,
    "budget_user": ("chat.budget_user_1", "chat.budget_user_2", "chat.budget_user_3", "chat.budget_user_4"),
    "budget_server": ("chat.budget_server_1", "chat.budget_server_2", "chat.budget_server_3"),
}
