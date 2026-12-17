"""
Spec-031: membresía de Ko-fi (supporters).

/supporter  (prefijo: d.supporter)  → tu estado de supporter, tus topes de hoy o cómo hacerte supporter.
Solo dueño (prefijo): d.supporter grant @usuario [días] · d.supporter revoke @usuario · d.supporter check @usuario
                       d.supporter stats

La lógica (rol en el servidor de soporte, tabla Supporters, bolsa aparte) vive en services/supporters.py
y services/ai_budget.py. Este archivo solo muestra cosas y llama a esos servicios.
"""

import logging
import random

import discord
from discord import app_commands
from discord.ext import commands, tasks

from services.ai_budget import ai_budget
from services.supporters import supporters
from ui.atoms import DaletAtoms
from ui.molecules import DaletMolecules

logger = logging.getLogger("dalet.handlers.supporter")

KOFI_PRICE = "3 USD"

# Gracias en su voz, una sola vez (sin llamada a la IA: $0)
THANKS = {
    "en": [
        "ok so you're literally paying for my coffee now. i'll pretend that doesn't make me happy. it does. a little.",
        "you actually did it. fine. thank you. don't make it weird.",
        "someone out there thinks i'm worth money. i'm framing this. mentally.",
    ],
    "es": [
        "ok, ahora literalmente me pagas el café. voy a fingir que no me pone feliz. sí me pone. un poquito.",
        "lo hiciste de verdad. bueno. gracias. no lo hagas raro.",
        "alguien piensa que valgo plata. esto lo enmarco. mentalmente.",
    ],
}

TEXT = {
    "en": {
        "title": "Supporter",
        "active": "You're a supporter. Thank you, really.",
        "since": "Since",
        "manual_until": "Granted until",
        "chat": "Chat today",
        "images": "Images today",
        "pool_full": "The shared supporter pool is full for today, so you're on normal limits until 00:00 UTC.",
        "intro": (
            "I'm free and I stay free. A supporter membership just gives me more room to talk with you, "
            "and helps pay for the servers and the AI."
        ),
        "perks_title": "What it includes",
        "perks": [
            "x{tm} daily chat with me ({free} → {sup} tokens)",
            "x{im} images I can look at per day ({free_i} → {sup_i})",
            "Supporter role and private channel in my support server",
            "I'll know, and I'll remember it",
        ],
        "never": "Memory, osu!, moderation and privacy are never paid. Free users keep the same limits.",
        "how_title": "How to get it",
        "how": [
            "Join the {price}/month membership on Ko-fi",
            "Connect your Discord account on Ko-fi (Ko-fi settings)",
            "Join my support server, the Ko-fi bot gives you the role there",
            "Run `/supporter` again",
        ],
        "help": "Paid but no perks? Check that your Discord is connected on Ko-fi and that you're in the support server, then run this again.",
        "kofi_btn": "Ko-fi",
        "server_btn": "Support server",
        "dm_sent": "sent you the details by DM.",
    },
    "es": {
        "title": "Supporter",
        "active": "Eres supporter. Gracias, de verdad.",
        "since": "Desde",
        "manual_until": "Activo hasta",
        "chat": "Charla hoy",
        "images": "Imágenes hoy",
        "pool_full": "La bolsa compartida de supporters se llenó hoy, así que tienes los topes normales hasta las 00:00 UTC.",
        "intro": (
            "Soy gratis y lo sigo siendo. La membresía de supporter solo me da más espacio para hablar contigo "
            "y ayuda a pagar los servidores y la IA."
        ),
        "perks_title": "Qué incluye",
        "perks": [
            "x{tm} de charla diaria conmigo ({free} → {sup} tokens)",
            "x{im} imágenes que puedo ver al día ({free_i} → {sup_i})",
            "Rol de Supporter y canal privado en mi servidor de soporte",
            "Yo lo sé y lo recuerdo",
        ],
        "never": "La memoria, osu!, la moderación y la privacidad nunca son de pago. Los usuarios gratis mantienen sus topes.",
        "how_title": "Cómo tenerla",
        "how": [
            "Únete a la membresía de {price}/mes en Ko-fi",
            "Conecta tu cuenta de Discord en Ko-fi (ajustes de Ko-fi)",
            "Entra a mi servidor de soporte, ahí el bot de Ko-fi te da el rol",
            "Usa `/supporter` otra vez",
        ],
        "help": "¿Pagaste y no ves beneficios? Revisa que tu Discord esté conectado en Ko-fi y que estés en el servidor de soporte, y vuelve a usar este comando.",
        "kofi_btn": "Ko-fi",
        "server_btn": "Servidor de soporte",
        "dm_sent": "te mandé los detalles por DM.",
    },
}


def _k(n: int) -> str:
    return f"{n // 1000}k" if n >= 1000 else str(n)


def build_supporter_view(lang: str) -> discord.ui.View:
    txt = TEXT["es" if lang == "es" else "en"]
    view = discord.ui.View(timeout=None)
    view.add_item(discord.ui.Button(label=txt["kofi_btn"], style=discord.ButtonStyle.link, url=DaletAtoms.KOFI_URL))
    invite = supporters.invite_url or DaletAtoms.SUPPORT_INVITE_URL
    if invite:
        view.add_item(discord.ui.Button(label=txt["server_btn"], style=discord.ButtonStyle.link, url=invite))
    return view


def build_supporter_embed(user_id: int, status: dict, lang: str, thanks: str | None = None) -> discord.Embed:
    txt = TEXT["es" if lang == "es" else "en"]
    P, S = DaletAtoms.GLYPH_POINTER, DaletAtoms.GLYPH_SUB
    b = ai_budget
    lines: list[str] = []
    if status.get("active"):
        if thanks:
            lines += [f"*{thanks}*", ""]
        lines.append(f"{DaletAtoms.GLYPH_CHECK} {txt['active']}")
        if status.get("since"):
            lines.append(f"{P} {txt['since']}: **{str(status['since'])[:10]}**")
        if status.get("source") == "manual" and status.get("manual_until"):
            lines.append(f"{P} {txt['manual_until']}: **{str(status['manual_until'])[:10]}**")
        used = b.user_tokens.get(int(user_id), 0)
        imgs = b.user_images.get(int(user_id), 0)
        lines.append(f"{P} {txt['chat']}: **{_k(used)} / {_k(b.user_limit_for(user_id))}**")
        lines.append(f"{P} {txt['images']}: **{imgs} / {b.image_limit_for(user_id)}**")
        if not b.pool_open():
            lines += ["", f"{S} {txt['pool_full']}"]
    else:
        fmt = dict(
            tm=b.supporter_token_mult,
            im=b.supporter_image_mult,
            free=_k(b.user_limit),
            sup=_k(b.user_limit * b.supporter_token_mult),
            free_i=b.image_user_limit,
            sup_i=b.image_user_limit * b.supporter_image_mult,
            price=KOFI_PRICE,
        )
        lines += [txt["intro"], "", f"**{txt['perks_title']}**"]
        lines += [f"{P} {p.format(**fmt)}" for p in txt["perks"]]
        lines += ["", f"{S} {txt['never']}", "", f"**{txt['how_title']}**"]
        lines += [f"{i}. {h.format(**fmt)}" for i, h in enumerate(txt["how"], 1)]
        lines += ["", f"{S} {txt['help']}"]
    embed = discord.Embed(
        title=f"{DaletAtoms.GLYPH_STAR} {txt['title']}",
        description="\n".join(lines),
        color=DaletAtoms.COLOR_PRIMARY,
    )
    DaletMolecules.add_standard_footer(embed, context_text="Ko-fi")
    return embed


class SupporterCog(commands.Cog, name="Supporter"):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        try:
            await supporters.load()
        except Exception as e:
            logger.warning(f"[SUPPORTERS] No se pudieron cargar los supporters: {e}")
        self.recheck_loop.change_interval(hours=supporters.recheck_hours)
        self.recheck_loop.start()

    async def cog_unload(self):
        self.recheck_loop.cancel()

    @tasks.loop(hours=6)
    async def recheck_loop(self):
        try:
            n = await supporters.recheck_all(self.bot)
            if n:
                logger.info(f"[SUPPORTERS] Repaso: {n} supporter(s) verificados.")
        except Exception as e:
            logger.error(f"[SUPPORTERS] Falló el repaso de supporters: {e}", exc_info=True)

    @recheck_loop.before_loop
    async def _before_recheck(self):
        await self.bot.wait_until_ready()

    async def _lang(self, user_id: int, guild_id: int | None) -> str:
        try:
            return await self.bot.admin_repo.resolve_language(user_id, guild_id, default="en")
        except Exception:
            return "en"

    async def _thank_once(self, user: discord.abc.User, status: dict, lang: str) -> str | None:
        """Gracias una sola vez + un recuerdo (solo si la persona permite memoria)."""
        if not status.get("needs_thanks"):
            return None
        line = random.choice(THANKS["es" if lang == "es" else "en"])
        await supporters.mark_thanked(user.id)
        ms = getattr(self.bot, "memory_service", None)
        if ms is not None:
            try:
                await ms.add_memory(
                    user_id=user.id,
                    user_name=getattr(user, "name", str(user.id)),
                    content="Supports Dalet with a Ko-fi membership (private: only bring it up if they do).",
                    topic="supporter",
                )
            except Exception as e:
                logger.warning(f"[SUPPORTERS] No se guardó el recuerdo de supporter: {e}")
        return line

    async def _status_embed(self, user: discord.abc.User, lang: str) -> discord.Embed:
        status = await supporters.verify(self.bot, user.id, force=True)
        thanks = await self._thank_once(user, status, lang)
        return build_supporter_embed(user.id, status, lang, thanks)

    # ---------------- slash ----------------
    @app_commands.command(
        name="supporter", description="Your Ko-fi supporter status, or how to become one. Dalet stays free."
    )
    async def slash_supporter(self, interaction: discord.Interaction):
        lang = await self._lang(interaction.user.id, interaction.guild_id)
        await interaction.response.defer(ephemeral=True, thinking=True)
        embed = await self._status_embed(interaction.user, lang)
        await interaction.followup.send(embed=embed, view=build_supporter_view(lang), ephemeral=True)

    # ---------------- prefijo (paridad) ----------------
    @commands.command(name="supporter", aliases=["supporters", "membresia", "membresía"])
    async def prefix_supporter(self, ctx, action: str = "", member: discord.User = None, days: int = 30):
        action = (action or "").lower()
        if action in ("grant", "revoke", "check", "stats"):
            if not await self.bot.is_owner(ctx.author):
                return
            await self._owner_action(ctx, action, member, days)
            return
        lang = await self._lang(ctx.author.id, ctx.guild.id if ctx.guild else None)
        embed = await self._status_embed(ctx.author, lang)
        # Por DM: que alguien pague es privado (si los DMs están cerrados, va al canal porque lo pidió)
        try:
            await ctx.author.send(embed=embed, view=build_supporter_view(lang))
            if ctx.guild:
                await ctx.send(TEXT["es" if lang == "es" else "en"]["dm_sent"])
        except discord.Forbidden:
            await ctx.send(embed=embed, view=build_supporter_view(lang))

    async def _owner_action(self, ctx, action: str, member: discord.User | None, days: int):
        if action == "stats":
            s = ai_budget.supporter_stats()
            await ctx.send(
                f"supporters activos: **{s['active']}** · bolsa hoy: **{_k(s['pool_tokens'])} / "
                f"{_k(s['pool_limit']) if s['pool_limit'] > 0 else '∞'}** tokens, **{s['pool_images']}** imágenes · "
                f"verificación por rol: **{'on' if supporters.role_check_enabled() else 'off'}**"
            )
            return
        if member is None:
            await ctx.send("uso: `d.supporter grant @usuario [días]` · `revoke @usuario` · `check @usuario` · `stats`")
            return
        if action == "grant":
            st = await supporters.grant(member.id, days)
            await ctx.send(f"{DaletAtoms.GLYPH_CHECK} {member} es supporter hasta {str(st['manual_until'])[:10]}.")
        elif action == "revoke":
            await supporters.revoke(member.id)
            await ctx.send(
                f"{DaletAtoms.GLYPH_CROSS} beneficios quitados a {member} (el rol queda bloqueado hasta un nuevo grant)."
            )
        else:
            st = await supporters.verify(self.bot, member.id, force=True)
            await ctx.send(
                f"{member}: activo **{st['active']}** · origen **{st['source'] or '-'}** · desde **{st['since'] or '-'}**"
            )


async def setup(bot):
    await bot.add_cog(SupporterCog(bot))
