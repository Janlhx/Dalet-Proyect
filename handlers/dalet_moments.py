"""
Spec-030: bromas internas (momentos) y opiniones de Dalet.

Escucha:
- reacciones de risa a mensajes de Dalet (`on_raw_reaction_add`);
- respuestas (reply de Discord) a mensajes de Dalet que son solo risa.
Cuando suficientes personas distintas se ríen, `MomentService` guarda el momento.

Comandos (paridad slash / prefijo):
/moments list | forget <id>     d.moments [list|forget <id>]
/opinions list | forget <id>    d.opinions [list|forget <id>]   (list: admins; forget: dueño del bot,
                                                                  porque las opiniones aprendidas son globales)
"""

import logging

import discord
from discord import app_commands
from discord.ext import commands

from services.persona.moments import get_moment_service, is_laugh_reaction, is_laugh_text
from services.persona.opinions import get_opinion_service
from ui.atoms import DaletAtoms
from ui.locales import t
from ui.molecules import DaletMolecules

logger = logging.getLogger("dalet.handlers.moments")


def _is_admin(member) -> bool:
    perms = getattr(member, "guild_permissions", None)
    return bool(perms and perms.manage_guild)


class MomentsCog(commands.Cog, name="Moments"):
    moments_group = app_commands.Group(
        name="moments", description="Dalet's inside jokes in this server.", guild_only=True
    )
    opinions_group = app_commands.Group(
        name="opinions", description="[ADMIN] Opinions Dalet keeps (the same in every server).", guild_only=True
    )

    def __init__(self, bot):
        self.bot = bot

    async def _lang(self, user_id: int, guild_id: int | None) -> str:
        try:
            return await self.bot.admin_repo.resolve_language(user_id, guild_id, default="en")
        except Exception:
            return "en"

    # ---------------- risas ----------------
    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent):
        if not payload.guild_id or not self.bot.user or payload.user_id == self.bot.user.id:
            return
        if not is_laugh_reaction(payload.emoji):
            return
        service = get_moment_service()
        if service.tracker.get(payload.message_id) is None:
            return
        member = payload.member
        if member is None:
            return
        from services.ai_budget import set_ai_scope

        set_ai_scope(payload.guild_id, None, payload.channel_id)
        await service.on_laugh(payload.message_id, member, getattr(self.bot, "nlp_service", None), self.bot.user.id)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild or not message.reference or not message.reference.message_id:
            return
        if not is_laugh_text(message.content):
            return
        service = get_moment_service()
        if service.tracker.get(message.reference.message_id) is None:
            return
        from services.ai_budget import set_ai_scope

        set_ai_scope(message.guild.id, None, message.channel.id)
        await service.on_laugh(
            message.reference.message_id,
            message.author,
            getattr(self.bot, "nlp_service", None),
            self.bot.user.id if self.bot.user else None,
        )

    # ---------------- lógica compartida ----------------
    async def moments_embed(self, guild_id: int, lang: str) -> discord.Embed:
        items = await get_moment_service().repo.list_moments(guild_id)
        P, S = DaletAtoms.GLYPH_POINTER, DaletAtoms.GLYPH_SUB
        if items:
            lines = [f"{P} `#{m['id']}` **{m['keywords']}** {S} {m['summary']}" for m in items[:20]]
            body = "\n".join(lines) + f"\n\n{S} {t('moments.forget_hint', lang)}"
        else:
            body = t("moments.empty", lang)
        embed = discord.Embed(
            title=f"{DaletAtoms.GLYPH_VERDICT} {t('moments.title', lang)}",
            description=body[:4000],
            color=DaletAtoms.COLOR_PRIMARY,
        )
        DaletMolecules.add_standard_footer(embed, context_text="Moments")
        return embed

    async def forget_moment(self, guild_id: int, member, moment_id: int, lang: str) -> str:
        service = get_moment_service()
        moment = await service.repo.get_moment(moment_id)
        if not moment or int(moment["server_id"]) != int(guild_id):
            return t("moments.not_found", lang)
        if not _is_admin(member) and not await service.repo.is_part_of(moment_id, member.id):
            return t("moments.not_yours", lang)
        await service.repo.delete_moment(moment_id)
        service._moments_cache.pop(guild_id, None)
        return t("moments.forgotten", lang, id=moment_id)

    async def opinions_embed(self, lang: str) -> discord.Embed:
        service = get_opinion_service()
        learned = await service.repo.list_opinions()
        P, S, STAR = DaletAtoms.GLYPH_POINTER, DaletAtoms.GLYPH_SUB, DaletAtoms.GLYPH_STAR
        lines = [f"**{t('opinions.base_title', lang)}**"]
        stance_key = "stance_es" if str(lang).startswith("es") else "stance_en"
        lines += [f"{P} {o[stance_key]}" for o in service.base[:15]]
        lines.append("")
        lines.append(f"**{t('opinions.learned_title', lang)}**")
        if learned:
            lines += [
                f"{P} `#{o['id']}` {STAR * int(o['strength'] or 0)} **{o['keywords']}** {S} {o['stance']}"
                for o in learned[:20]
            ]
            lines.append(f"\n{S} {t('opinions.forget_hint', lang)}")
        else:
            lines.append(f"{S} {t('opinions.empty', lang)}")
        embed = discord.Embed(
            title=f"{DaletAtoms.GLYPH_VERDICT} {t('opinions.title', lang)}",
            description="\n".join(lines)[:4000],
            color=DaletAtoms.COLOR_PRIMARY,
        )
        DaletMolecules.add_standard_footer(embed, context_text="Opinions")
        return embed

    async def forget_opinion(self, user, opinion_id: int, lang: str) -> str:
        """Las aprendidas son globales: borrarlas cambia a Dalet en todos los servidores, solo el dueño."""
        if not await self.bot.is_owner(user):
            return t("opinions.owner_only", lang)
        service = get_opinion_service()
        if await service.repo.get_opinion(opinion_id) is None:
            return t("opinions.not_found", lang)
        await service.repo.delete_opinion(opinion_id)
        service.forget_cache()
        return t("opinions.forgotten", lang, id=opinion_id)

    # ---------------- slash ----------------
    @moments_group.command(name="list", description="Lists Dalet's inside jokes in this server.")
    async def slash_moments_list(self, interaction: discord.Interaction):
        lang = await self._lang(interaction.user.id, interaction.guild_id)
        await interaction.response.send_message(
            embed=await self.moments_embed(interaction.guild_id, lang), ephemeral=True
        )

    @moments_group.command(name="forget", description="Deletes an inside joke (admins, or anyone who is part of it).")
    @app_commands.describe(moment_id="The number shown in /moments list")
    async def slash_moments_forget(self, interaction: discord.Interaction, moment_id: int):
        lang = await self._lang(interaction.user.id, interaction.guild_id)
        msg = await self.forget_moment(interaction.guild_id, interaction.user, moment_id, lang)
        await interaction.response.send_message(msg, ephemeral=True)

    @opinions_group.command(name="list", description="[ADMIN] Lists Dalet's opinions (the same in every server).")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def slash_opinions_list(self, interaction: discord.Interaction):
        lang = await self._lang(interaction.user.id, interaction.guild_id)
        await interaction.response.send_message(embed=await self.opinions_embed(lang), ephemeral=True)

    @opinions_group.command(name="forget", description="[OWNER] Deletes an opinion Dalet learned (in every server).")
    @app_commands.describe(opinion_id="The number shown in /opinions list")
    async def slash_opinions_forget(self, interaction: discord.Interaction, opinion_id: int):
        lang = await self._lang(interaction.user.id, interaction.guild_id)
        await interaction.response.send_message(
            await self.forget_opinion(interaction.user, opinion_id, lang), ephemeral=True
        )

    # ---------------- prefijo (paridad) ----------------
    @commands.command(name="moments", aliases=["momentos", "jokes"])
    @commands.guild_only()
    async def prefix_moments(self, ctx, action: str = "list", moment_id: int = None):
        lang = await self._lang(ctx.author.id, ctx.guild.id)
        action = (action or "list").lower()
        if action in ("forget", "borrar", "olvidar") and moment_id:
            await ctx.send(await self.forget_moment(ctx.guild.id, ctx.author, moment_id, lang))
        else:
            await ctx.send(embed=await self.moments_embed(ctx.guild.id, lang))

    @commands.command(name="opinions", aliases=["opiniones"])
    @commands.guild_only()
    async def prefix_opinions(self, ctx, action: str = "list", opinion_id: int = None):
        lang = await self._lang(ctx.author.id, ctx.guild.id)
        action = (action or "list").lower()
        if action in ("forget", "borrar", "olvidar") and opinion_id:
            await ctx.send(await self.forget_opinion(ctx.author, opinion_id, lang))
            return
        if not _is_admin(ctx.author):
            await ctx.send(t("errors.no_permission", lang))
            return
        await ctx.send(embed=await self.opinions_embed(lang))


async def setup(bot):
    await bot.add_cog(MomentsCog(bot))
