"""
Spec-019: comandos de privacidad.

/privacy me        → qué guarda Dalet sobre ti
/privacy forget    → borra tus mensajes, recuerdos y perfil (con confirmación)
/privacy optout    → Dalet deja de registrar tus mensajes y de recordar cosas sobre ti
/privacy optin     → vuelve a activarlo
/privacy server    → (admins) activa/desactiva el registro de mensajes y la memoria en el servidor

Prefijo: d.privacy [me|forget confirm|optout|optin|server on/off]
"""

import logging

import discord
from discord import app_commands
from discord.ext import commands

import config
from services.privacy_service import privacy
from ui.atoms import DaletAtoms
from ui.locales import t
from ui.molecules import DaletMolecules

logger = logging.getLogger("dalet.handlers.privacy")


class ForgetConfirmView(discord.ui.View):
    def __init__(self, cog: "PrivacyCog", user_id: int, lang: str):
        super().__init__(timeout=60)
        self.cog = cog
        self.user_id = user_id
        self.lang = lang
        self.confirm.label = t("privacy.forget_confirm_btn", lang)
        self.confirm_unlink.label = t("privacy.forget_unlink_btn", lang)
        self.cancel.label = t("privacy.cancel_btn", lang)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.user_id

    async def _finish(self, interaction: discord.Interaction, unlink: bool):
        await self.cog.do_forget(self.user_id, unlink)
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(content=t("privacy.forget_done", self.lang), embed=None, view=self)
        self.stop()

    @discord.ui.button(style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._finish(interaction, unlink=False)

    @discord.ui.button(style=discord.ButtonStyle.danger)
    async def confirm_unlink(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._finish(interaction, unlink=True)

    @discord.ui.button(style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(content=t("privacy.cancelled", self.lang), embed=None, view=self)
        self.stop()


class PrivacyCog(commands.Cog, name="Privacy"):
    privacy_group = app_commands.Group(
        name="privacy",
        description="See, delete, or stop what Dalet stores about you.",
    )

    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        try:
            await privacy.ensure_schema()
        except Exception as e:
            logger.warning(f"No se pudo crear el esquema de privacidad: {e}")

    async def _lang(self, user_id: int, guild_id: int | None) -> str:
        try:
            return await self.bot.admin_repo.resolve_language(user_id, guild_id, default="en")
        except Exception:
            return "en"

    # ---------------- lógica compartida ----------------
    async def build_summary_embed(self, user: discord.abc.User, lang: str) -> discord.Embed:
        s = await privacy.summarize_user(user.id)
        yes, no = t("privacy.yes", lang), t("privacy.no", lang)
        P = DaletAtoms.GLYPH_POINTER
        lines = [
            f"{P} {t('privacy.row_messages', lang, days=max(1, round(s['retention_hours'] / 24)))}: **{s['messages']}**",
            f"{P} {t('privacy.row_memories', lang)}: **{s['memories']}**",
            f"{P} {t('privacy.row_persona', lang)}: **{yes if s['has_persona'] else no}**",
            f"{P} {t('privacy.row_insights', lang)}: **{s['insights']}**",
            f"{P} {t('privacy.row_osu', lang)}: **{yes if s['osu_linked'] else no}**",
            f"{P} {t('privacy.row_osu_milestones', lang)}: **{s.get('osu_milestones', 0)}**",
            f"{P} {t('privacy.row_osu_achievements', lang)}: **{s.get('osu_achievements', 0)}**",
            f"{P} {t('privacy.row_osu_coach', lang)}: **{s.get('osu_coach', 0)}**",
            f"{P} {t('privacy.row_moments', lang)}: **{s.get('moments', 0)}**",
            f"{P} {t('privacy.row_opinions', lang)}: **{s.get('opinions', 0)}**",
            f"{P} {t('privacy.row_supporter', lang)}: **{yes if s.get('supporter') else no}**",
            "",
            f"{DaletAtoms.GLYPH_SUB} {t('privacy.status_optout' if s['opted_out'] else 'privacy.status_optin', lang)}",
            f"{DaletAtoms.GLYPH_SUB} {t('privacy.how_to', lang)}",
        ]
        embed = discord.Embed(
            title=f"✦ {t('privacy.title', lang)}",
            description="\n".join(lines),
            color=DaletAtoms.COLOR_PRIMARY,
        )
        DaletMolecules.add_standard_footer(embed, context_text="Privacy")
        return embed

    async def do_forget(self, user_id: int, unlink: bool):
        await privacy.forget_user(user_id, user_repo=getattr(self.bot, "user_repo", None), unlink_osu=unlink)

    # ---------------- slash ----------------
    @privacy_group.command(name="me", description="Shows what Dalet stores about you.")
    async def slash_me(self, interaction: discord.Interaction):
        lang = await self._lang(interaction.user.id, interaction.guild_id)
        await interaction.response.defer(ephemeral=True, thinking=True)
        embed = await self.build_summary_embed(interaction.user, lang)
        await interaction.followup.send(embed=embed, ephemeral=True)

    @privacy_group.command(name="forget", description="Deletes your messages, memories, and profile from Dalet.")
    async def slash_forget(self, interaction: discord.Interaction):
        lang = await self._lang(interaction.user.id, interaction.guild_id)
        await interaction.response.send_message(
            t("privacy.forget_prompt", lang), view=ForgetConfirmView(self, interaction.user.id, lang), ephemeral=True
        )

    @privacy_group.command(
        name="optout", description="Stop Dalet from logging your messages or remembering things about you."
    )
    async def slash_optout(self, interaction: discord.Interaction):
        lang = await self._lang(interaction.user.id, interaction.guild_id)
        await privacy.set_opt_out(interaction.user.id, True)
        await interaction.response.send_message(t("privacy.optout_done", lang), ephemeral=True)

    @privacy_group.command(name="optin", description="Let Dalet remember things about you again.")
    async def slash_optin(self, interaction: discord.Interaction):
        lang = await self._lang(interaction.user.id, interaction.guild_id)
        await privacy.set_opt_out(interaction.user.id, False)
        await interaction.response.send_message(t("privacy.optin_done", lang), ephemeral=True)

    @privacy_group.command(
        name="server", description="[ADMIN] Turns message logging and AI memory on or off for this server."
    )
    @app_commands.describe(enabled="True to allow memory in this server, False to turn it off")
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def slash_server(self, interaction: discord.Interaction, enabled: bool):
        lang = await self._lang(interaction.user.id, interaction.guild_id)
        await privacy.set_server_memory(interaction.guild_id, enabled)
        await interaction.response.send_message(
            t("privacy.server_on" if enabled else "privacy.server_off", lang), ephemeral=True
        )

    # ---------------- prefijo (paridad) ----------------
    @commands.command(name="privacy", aliases=["privacidad", "forget", "optout", "optin"])
    async def prefix_privacy(self, ctx, action: str = "me", *, arg: str = ""):
        lang = await self._lang(ctx.author.id, ctx.guild.id if ctx.guild else None)
        invoked = (ctx.invoked_with or "").lower()
        if invoked == "forget":
            # `d.forget` / `d.forget confirm [unlink]`
            arg = f"{action if action != 'me' else ''} {arg}".strip()
            action = "forget"
        elif invoked in ("optout", "optin"):
            # atajos `d.optout` / `d.optin` (igual que `d.privacy optout`)
            action = invoked
        # Prefijo real del entorno (d. en prod, dd. en dev) para los textos de ayuda
        p = config.COMMAND_PREFIXES[0]
        action = (action or "me").lower()
        arg = (arg or "").lower().strip()

        if action in ("me", "yo", "info"):
            embed = await self.build_summary_embed(ctx.author, lang)
            try:
                await ctx.author.send(embed=embed)
                await ctx.send(t("privacy.sent_dm", lang))
            except discord.Forbidden:
                await ctx.send(embed=embed)
        elif action in ("forget", "borrar", "olvidar"):
            if arg.startswith("confirm"):
                await self.do_forget(ctx.author.id, unlink="unlink" in arg)
                await ctx.send(t("privacy.forget_done", lang))
            else:
                await ctx.send(t("privacy.forget_prefix_prompt", lang, p=p))
        elif action == "optout":
            await privacy.set_opt_out(ctx.author.id, True)
            await ctx.send(t("privacy.optout_done", lang))
        elif action == "optin":
            await privacy.set_opt_out(ctx.author.id, False)
            await ctx.send(t("privacy.optin_done", lang))
        elif action in ("server", "servidor"):
            if not ctx.guild or not ctx.author.guild_permissions.manage_guild:
                await ctx.send(t("errors.no_permission", lang))
                return
            enabled = arg in ("on", "true", "si", "sí", "1", "yes")
            if arg not in ("on", "off", "true", "false", "si", "sí", "no", "1", "0", "yes"):
                await ctx.send(t("privacy.server_usage", lang, p=p))
                return
            await privacy.set_server_memory(ctx.guild.id, enabled)
            await ctx.send(t("privacy.server_on" if enabled else "privacy.server_off", lang))
        else:
            await ctx.send(t("privacy.usage", lang, p=p))


async def setup(bot):
    await bot.add_cog(PrivacyCog(bot))
