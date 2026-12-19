"""
Spec-023: easter eggs de Dalet.

- Comandos ocultos con prefijo (p. ej. `d.ol` -> "JAI JELOU") y frases exactas sin prefijo.
- Todo se define en data/easter_eggs.json para añadir más sin tocar código.
- Cooldown por usuario (15s) y por canal (5s); si está en cooldown simplemente no responde.
- Los admins pueden apagarlos por servidor: /eastereggs <enabled> o d.eastereggs on|off.
- No aparecen en /help (son secretos). No tienen versión slash a propósito: un slash command
  sería visible en el selector de comandos de Discord y dejaría de ser un easter egg.
"""

import json
import logging
import os
import random
import time

import discord
from discord import app_commands
from discord.ext import commands

import config
from database.repositories.base_repository import BaseRepository
from services.discord_guard import can_send, is_paused, pause_for_ip_block
from ui.locales import t

logger = logging.getLogger("dalet.handlers.eastereggs")

DATA_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "easter_eggs.json")
USER_COOLDOWN = 15.0
CHANNEL_COOLDOWN = 5.0


def load_eggs(path: str = DATA_PATH) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """Devuelve (comandos {nombre/alias: respuestas}, keywords {frase: respuestas})."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        logger.warning(f"No se pudo cargar {path}: {e}")
        return {}, {}
    cmds: dict[str, list[str]] = {}
    for name, entry in (data.get("commands") or {}).items():
        responses = [r for r in (entry.get("responses") or []) if isinstance(r, str) and r.strip()]
        if not responses:
            continue
        for n in [name, *(entry.get("aliases") or [])]:
            cmds[str(n).lower().strip()] = responses
    kws = {
        " ".join(str(k).lower().split()): [r for r in v if isinstance(r, str) and r.strip()]
        for k, v in (data.get("keywords") or {}).items()
        if v
    }
    return cmds, kws


_COMMANDS, _KEYWORDS = load_eggs()


def normalize(text: str) -> str:
    return " ".join((text or "").lower().split()).strip(" .!?¡¿")


def match_keyword(content: str) -> list[str] | None:
    """Respuestas si el mensaje completo es una frase secreta (usado también por el chat de IA para no responder dos veces)."""
    return _KEYWORDS.get(normalize(content))


def match_prefixed(content: str) -> list[str] | None:
    """Respuestas si el mensaje es `<prefijo><comando secreto>` (p. ej. d.ol)."""
    raw = (content or "").strip()
    for p in sorted(config.COMMAND_PREFIXES, key=len, reverse=True):
        if raw.lower().startswith(p.lower()):
            word = raw[len(p) :].strip().split(" ")[0].lower() if raw[len(p) :].strip() else ""
            return _COMMANDS.get(word)
    return None


class EasterEggs(commands.Cog, name="Easter Eggs"):
    def __init__(self, bot):
        self.bot = bot
        self.repo = BaseRepository()
        self._user_until: dict[int, float] = {}
        self._channel_until: dict[int, float] = {}
        self._enabled_cache: dict[int, tuple[bool, float]] = {}
        self._schema_ready = False

    async def cog_load(self):
        try:
            await self.repo.execute(
                "CREATE TABLE IF NOT EXISTS ServerEasterEggs (ServerID INTEGER PRIMARY KEY, Enabled BOOLEAN DEFAULT 1)"
            )
            self._schema_ready = True
        except Exception as e:
            logger.debug(f"Esquema de easter eggs no disponible: {e}")

    # ---------------- estado por servidor ----------------
    async def is_enabled(self, guild_id: int | None) -> bool:
        if not guild_id:
            return True
        cached = self._enabled_cache.get(guild_id)
        if cached and time.time() < cached[1]:
            return cached[0]
        row = await self.repo.fetch_one("SELECT Enabled FROM ServerEasterEggs WHERE ServerID = ?", guild_id)
        enabled = bool(row[0]) if row is not None else (cached[0] if cached else True)
        self._enabled_cache[guild_id] = (enabled, time.time() + 300)
        return enabled

    async def set_enabled(self, guild_id: int, enabled: bool):
        self._enabled_cache[guild_id] = (enabled, time.time() + 300)
        await self.repo.execute(
            "INSERT INTO ServerEasterEggs (ServerID, Enabled) VALUES (?, ?) "
            "ON CONFLICT(ServerID) DO UPDATE SET Enabled = excluded.Enabled",
            guild_id,
            1 if enabled else 0,
        )

    def _take_cooldown(self, user_id: int, channel_id: int, now: float | None = None) -> bool:
        """True si puede responder (y consume el cooldown); False si está en cooldown (silencio)."""
        now = time.time() if now is None else now
        if now < self._user_until.get(user_id, 0) or now < self._channel_until.get(channel_id, 0):
            return False
        self._user_until[user_id] = now + USER_COOLDOWN
        self._channel_until[channel_id] = now + CHANNEL_COOLDOWN
        return True

    # ---------------- disparadores ----------------
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return
        responses = match_prefixed(message.content) or match_keyword(message.content)
        if not responses:
            return
        # Pausa global por bloqueo de IP o sin permiso para escribir: silencio (cada fallo suma en Cloudflare)
        if is_paused(self.bot) or not can_send(message):
            return
        if not await self.is_enabled(message.guild.id):
            return
        try:  # respetar canales bloqueados con /lock
            if await self.bot.admin_repo.is_channel_locked(message.channel.id):
                return
        except Exception:
            pass
        if not self._take_cooldown(message.author.id, message.channel.id):
            return
        try:
            await message.channel.send(random.choice(responses), allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException as e:
            if e.status == 429:
                await pause_for_ip_block(self.bot, e, "easter_egg", origin="dalet_eastereggs")
            else:
                logger.debug(f"No se pudo enviar easter egg: {e}")

    # ---------------- toggle de admins (paridad slash / prefijo) ----------------
    @app_commands.command(
        name="eastereggs", description="[ADMIN] Turns Dalet's secret easter egg replies on or off in this server."
    )
    @app_commands.describe(enabled="True to allow easter eggs, False to turn them off")
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def slash_eastereggs(self, interaction: discord.Interaction, enabled: bool):
        lang = await self._lang(interaction.user.id, interaction.guild_id)
        await self.set_enabled(interaction.guild_id, enabled)
        await interaction.response.send_message(t("eggs.on" if enabled else "eggs.off", lang), ephemeral=True)

    @commands.command(name="eastereggs", aliases=["eggs"], hidden=True)
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def prefix_eastereggs(self, ctx, state: str = ""):
        lang = await self._lang(ctx.author.id, ctx.guild.id)
        s = state.lower().strip()
        if s not in ("on", "off"):
            await ctx.send(t("eggs.usage", lang, p=config.COMMAND_PREFIXES[0]))
            return
        await self.set_enabled(ctx.guild.id, s == "on")
        await ctx.send(t("eggs.on" if s == "on" else "eggs.off", lang))

    async def _lang(self, user_id: int, guild_id: int | None) -> str:
        try:
            return await self.bot.admin_repo.resolve_language(user_id, guild_id, default="en")
        except Exception:
            return "en"


async def setup(bot):
    await bot.add_cog(EasterEggs(bot))
