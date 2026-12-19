"""
Slash Commands (Application Commands) de Dalet.
Unifica y expone los comandos principales como comandos de barra / para Discord.
"""

import time

import discord
from discord.ext import commands

from handlers.slash.admin import AdminSlashMixin
from handlers.slash.common import (  # noqa: F401  (re-export: imports existentes siguen funcionando)
    OSU_SERVER_CHOICES,
    logger,
)
from handlers.slash.general import GeneralSlashMixin
from handlers.slash.osu import OsuSlashMixin


class SlashCommands(GeneralSlashMixin, OsuSlashMixin, AdminSlashMixin, commands.Cog, name="Slash Commands"):
    """Versiones slash (/) de los comandos principales de Dalet."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._ai_slash_cooldowns: dict[str, float] = {}

    async def _resolve_lang(self, interaction: discord.Interaction) -> str:
        """Resuelve el idioma efectivo en O(1) con cascada Usuario > Servidor > Default."""
        try:
            return await self.bot.admin_repo.resolve_language(interaction.user.id, interaction.guild_id, default="en")
        except Exception:
            return "en"

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        """Spec-016: cooldown por usuario en comandos de osu! (compartido con los comandos d.)."""
        from services.ai_budget import set_ai_scope

        set_ai_scope(interaction.guild_id, interaction.user.id, interaction.channel_id)  # Spec-017
        from services.cooldowns import SLASH_COMMAND_BUCKETS, osu_cooldowns

        cmd = interaction.command
        bucket = SLASH_COMMAND_BUCKETS.get(cmd.name if cmd else "")
        if not bucket:
            return True
        remaining = osu_cooldowns.hit(interaction.user.id, bucket)
        if remaining <= 0:
            return True
        try:
            from ui.locales import t

            lang = await self._resolve_lang(interaction)
            await interaction.response.send_message(
                t("osu.cooldown", lang, seconds=max(1, int(remaining + 0.99))), ephemeral=True
            )
        except Exception:
            pass
        return False

    def _check_cooldown(self, key: str, duration_sec: float) -> float | None:
        """Devuelve los segundos restantes si la acción está en cooldown, o None si puede proceder."""
        now = time.time()
        cooldown_until = self._ai_slash_cooldowns.get(key, 0.0)
        if now < cooldown_until:
            return cooldown_until - now
        self._ai_slash_cooldowns[key] = now + duration_sec
        return None

    # ------------------------------------------------------------------
    # Utilidades
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # osu!
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Conversaciones / Memoria
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Admin: Lock / Unlock
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Admin: Proactive / Reactive
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Admin: Welcome Channel
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Admin: Nombre personalizado del bot
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Idioma (Personal por Usuario o General del Servidor)
    # ------------------------------------------------------------------


async def setup(bot: commands.Bot):
    await bot.add_cog(SlashCommands(bot))
