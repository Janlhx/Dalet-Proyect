import time

from services.dashboard.common import (  # noqa: F401  (re-export: imports existentes siguen funcionando)
    BASE_DIR,
    logger,
)
from services.dashboard.data import DashboardData
from services.dashboard.health import DashboardHealth
from services.dashboard.pages import DashboardPages
from services.dashboard.telemetry import DashboardTelemetry


class DashboardService(DashboardHealth, DashboardTelemetry, DashboardData, DashboardPages):
    """
    Servicio de Dashboard y Telemetría en tiempo real para Dalet.
    Proporciona endpoints JSON y sirve la interfaz web desacoplada en ui/templates/dashboard.html.
    """

    _bot_ref = None
    _start_time = time.time()
    _html_cache: str | None = None
    _sampler_task = None

    # Proveedores de IA en el orden de prioridad del ruteo.
    PROVIDERS = (
        ("deepseek", "DeepSeek"),
        ("groq", "Groq"),
        ("gemini", "Gemini"),
        ("openrouter", "OpenRouter"),
    )

    ALLOWED_DASHBOARD_TABLES = frozenset(
        {
            "Users",
            "UserPersonas",
            "UserMemories",
            "Messages",
            "ModerationConfig",
            "ModActions",
            "Feedbacks",
            "PersonaInsights",
            "OsuAccounts",
            "OsuServerLinks",
            "OsuHistory",
        }
    )
