"""Piezas compartidas de handlers/dalet_slash_commands.py (Spec-034 fase 2)."""

import logging

from discord import app_commands

logger = logging.getLogger("dalet.handlers.slash")


OSU_SERVER_CHOICES = [
    app_commands.Choice(name="Bancho (Official)", value="bancho"),
    app_commands.Choice(name="Akatsuki (Vanilla)", value="akatsuki"),
    app_commands.Choice(name="Akatsuki (Relax)", value="akatsuki_rx"),
    app_commands.Choice(name="Akatsuki (Autopilot)", value="akatsuki_ap"),
    app_commands.Choice(name="Gatari", value="gatari"),
]
