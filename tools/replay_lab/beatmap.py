"""Alias: el código vive en services/osu_coach/beatmap.py (Spec-032, fase 1)."""

import sys

from services.osu_coach import beatmap as _impl

sys.modules[__name__] = _impl
