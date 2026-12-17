"""Alias: el código vive en services/osu_coach/judge_stable.py (Spec-032, fase 1)."""

import sys

from services.osu_coach import judge_stable as _impl

sys.modules[__name__] = _impl
