"""Piezas compartidas de services/dashboard_service.py (Spec-034 fase 4)."""

import logging
import os

logger = logging.getLogger("dalet.services.dashboard")


# raíz del repo: services/dashboard/common.py -> ../../
BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
