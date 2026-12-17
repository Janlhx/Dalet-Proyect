"""Alias: el código vive en services/osu_coach/judge.py (Spec-032, fase 1)."""

import sys

from services.osu_coach import judge as _impl

sys.modules[__name__] = _impl
