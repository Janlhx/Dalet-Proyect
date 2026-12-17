"""
Compatibilidad (Spec-020): el código vive ahora en el paquete services/nlp/.
Importa desde `services.nlp` en código nuevo; este módulo se puede borrar más adelante.
"""

from services.nlp import *  # noqa: F401,F403
from services.nlp import _BLOCKED_HOSTNAMES, NLPService  # noqa: F401
