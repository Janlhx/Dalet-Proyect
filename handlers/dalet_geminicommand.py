import time
import logging
import discord
from discord.ext import commands

from ui.atoms import DaletAtoms
from ui.locales import t
from services.proactive import (
    BASE_RESPONSE_RATE, COOLDOWN_TIME,
    MIN_MESSAGES_BETWEEN_REPLIES, MAX_MESSAGES_WINDOW,
)

logger = logging.getLogger("dalet.handlers.aiconfig")

class AIConfigCommands(commands.Cog, name="Configuración de IA"):
    """Comandos de administración para la configuración de respuestas de IA en el servidor."""

    def __init__(self, bot):
        self.bot = bot
        self.repo = bot.user_repo

    @commands.group(name="proactive", invoke_without_command=True)
    @commands.has_permissions(administrator=True)
    async def proactive(self, ctx):
        """Configura en qué canales Dalet puede participar de forma autónoma."""
        await ctx.send("Usa `d.proactive add/remove/list/clear/debug`.")

    @proactive.command(name="add")
    @commands.has_permissions(administrator=True)
    async def proactive_add(self, ctx, *channels: discord.TextChannel):
        """Añade canales a la lista de participación proactiva. Uso: `d.proactive add #canal1 #canal2`"""
        if not channels:
            return await ctx.send("Menciona al menos un canal.")

        added = []
        try:
            for ch in channels:
                await self.repo.set_channel_proactive(ch.id, ch.name, ctx.guild.id, True)
                added.append(ch)

            if added:
                from services.proactive import limits_text  # Spec-027: misma línea que /proactive
                lang = await self._server_lang(ctx)
                await ctx.send(
                    f"{DaletAtoms.GLYPH_CHECK} Canales añadidos al modo proactivo: {', '.join([ch.mention for ch in added])}\n"
                    f"{limits_text(lang)}"
                )
        except Exception as e:
            logger.error(f"Error in proactive_add: {e}", exc_info=e)
            await ctx.send(f"{DaletAtoms.GLYPH_CROSS} Error al añadir canales.")

    @proactive.command(name="remove")
    @commands.has_permissions(administrator=True)
    async def proactive_remove(self, ctx, *channels: discord.TextChannel):
        """Quita canales del modo proactivo. Uso: `d.proactive remove #canal1 #canal2`"""
        if not channels:
            return await ctx.send(f"{DaletAtoms.GLYPH_POINTER} Menciona al menos un canal.")

        removed = []
        try:
            for ch in channels:
                await self.repo.set_channel_proactive(ch.id, ch.name, ctx.guild.id, False)
                removed.append(ch)

            if removed:
                await ctx.send(f"{DaletAtoms.GLYPH_CHECK} Canales quitados del modo proactivo: {', '.join([ch.mention for ch in removed])}")
        except Exception as e:
            logger.error(f"Error in proactive_remove: {e}", exc_info=e)
            await ctx.send(f"{DaletAtoms.GLYPH_CROSS} Error al quitar canales.")

    @proactive.command(name="list")
    @commands.has_permissions(administrator=True)
    async def proactive_list(self, ctx):
        """Muestra todos los canales donde Dalet participa automáticamente."""
        try:
            rows = await self.repo.fetch_all(
                "SELECT ChannelID FROM Channels WHERE ServerID = ? AND IsProactive = 1",
                ctx.guild.id
            )
            if rows:
                channel_ids = [
                    r.get("ChannelID") if isinstance(r, dict) else r[0]
                    for r in rows
                ]
                mentions = ', '.join([f'<#{cid}>' for cid in channel_ids if cid])
                if mentions:
                    return await ctx.send(f"{DaletAtoms.GLYPH_POINTER} Canales con IA proactiva: {mentions}")
            await ctx.send(f"{DaletAtoms.GLYPH_SUB} No hay canales configurados para el modo proactivo.")
        except Exception as e:
            logger.error(f"Error in proactive_list: {e}", exc_info=e)
            await ctx.send(f"{DaletAtoms.GLYPH_CROSS} Error al listar canales.")

    @proactive.command(name="clear")
    @commands.has_permissions(administrator=True)
    async def proactive_clear(self, ctx):
        """Desactiva el modo proactivo en todos los canales del servidor."""
        try:
            await self.repo.execute(
                "UPDATE Channels SET IsProactive = 0 WHERE ServerID = ?",
                ctx.guild.id
            )
            await ctx.send(f"{DaletAtoms.GLYPH_CHECK} Modo proactivo desactivado en todos los canales.")
        except Exception as e:
            logger.error(f"Error in proactive_clear: {e}", exc_info=e)
            await ctx.send(f"{DaletAtoms.GLYPH_CROSS} Error al limpiar la lista.")

    @proactive.command(name="debug")
    @commands.has_permissions(administrator=True)
    async def proactive_debug(self, ctx):
        """[ADMIN] Muestra el estado interno del sistema proactivo en este canal (Spec-027)."""
        try:
            nlp_cog = self.bot.get_cog("DaletNLPChat")
            if not nlp_cog:
                return await ctx.send(f"{DaletAtoms.GLYPH_CROSS} No se pudo encontrar el módulo de NLP.")
            gate = nlp_cog.proactive_gate
            settings = gate.settings
            now = time.time()

            # Estado propio de ESTE canal (antes se mostraban contadores globales del cog)
            state = nlp_cog.proactive_channels.get(ctx.channel.id)
            last_reply = state.get("last_reply_time", 0.0) if state else 0.0
            if not last_reply:
                time_text = "Nunca"
                cooldown_remaining = 0
            else:
                time_text = f"{int(now - last_reply)}s atrás"
                cooldown_remaining = max(0, COOLDOWN_TIME - (now - last_reply))
            effective = gate.effective_count(state) if state else 0
            authors = gate.active_authors(state, now) if state else 0
            hour = gate.last_hour(ctx.channel.id, now)

            channel_is_proactive = await self.repo.is_channel_proactive(ctx.channel.id)
            is_locked = await self.bot.admin_repo.is_channel_locked(ctx.channel.id)

            # Rate limit del canal (mismos parámetros que DaletNLPChat._check_rate_limit: 15 tokens, 1 cada 3s)
            rl_entry = nlp_cog.channel_ratelimits.get(ctx.channel.id)
            if rl_entry:
                stored_tokens, last_ts = rl_entry
                c_tokens = min(15.0, stored_tokens + (now - last_ts) * (1.0 / 3.0))
            else:
                c_tokens = 15.0

            from services.ai_budget import ai_budget
            budget = ai_budget.proactive_status(ctx.guild.id)
            if budget["limit"]:
                budget_text = f"**{budget['remaining']:,}** de {budget['limit']:,} tokens"
            else:
                budget_text = "sin tope propio"

            embed = discord.Embed(title="Diagnóstico del Sistema Proactivo", color=DaletAtoms.COLOR_PRIMARY)
            embed.add_field(
                name="Ajustes",
                value=(
                    f"{DaletAtoms.GLYPH_POINTER} Probabilidad base: `{int(BASE_RESPONSE_RATE * 100)}%` al cumplir el umbral\n"
                    f"{DaletAtoms.GLYPH_POINTER} Cooldown: `{COOLDOWN_TIME}s` · umbral: `{MIN_MESSAGES_BETWEEN_REPLIES}` mensajes "
                    f"(máx. `{gate.per_author_cap}` por persona)\n"
                    f"{DaletAtoms.GLYPH_POINTER} Personas mínimas: `{settings.min_authors}` en `{settings.active_window_sec // 60} min`\n"
                    f"{DaletAtoms.GLYPH_POINTER} Topes por hora: `{settings.max_messages_per_hour}` líneas · "
                    f"`{settings.max_reactions_per_hour}` reacciones"
                ),
                inline=False,
            )
            embed.add_field(
                name="Este canal",
                value=(
                    f"{DaletAtoms.GLYPH_POINTER} Proactividad: {'Activa' if channel_is_proactive else 'Inactiva'} · "
                    f"Lock: {'Bloqueado' if is_locked else 'Libre'}\n"
                    f"{DaletAtoms.GLYPH_POINTER} Umbral: **{effective}** / {MIN_MESSAGES_BETWEEN_REPLIES} · "
                    f"personas activas: **{authors}** / {settings.min_authors}\n"
                    f"{DaletAtoms.GLYPH_POINTER} Última intervención: {time_text} · cooldown restante **{int(cooldown_remaining)}s**\n"
                    f"{DaletAtoms.GLYPH_POINTER} Última hora: **{hour['spoke']}** / {settings.max_messages_per_hour} líneas · "
                    f"**{hour['reacted']}** / {settings.max_reactions_per_hour} reacciones\n"
                    f"{DaletAtoms.GLYPH_POINTER} Rate limit del canal: **{c_tokens:.1f}** / 15"
                ),
                inline=False,
            )
            embed.add_field(
                name="Presupuesto proactivo de hoy (servidor)",
                value=f"{DaletAtoms.GLYPH_POINTER} Restante: {budget_text}",
                inline=False,
            )

            reasons = []
            if is_locked:
                reasons.append("los comandos están bloqueados, usa `d.unlock`")
            if not channel_is_proactive:
                reasons.append("el modo proactivo no está activo, usa `d.proactive add`")
            if effective < MIN_MESSAGES_BETWEEN_REPLIES:
                reasons.append(f"faltan **{MIN_MESSAGES_BETWEEN_REPLIES - effective}** mensajes para el umbral")
            if authors < settings.min_authors:
                reasons.append(f"hace falta que hablen al menos **{settings.min_authors}** personas")
            if cooldown_remaining > 0:
                reasons.append(f"cooldown activo por **{int(cooldown_remaining)}s**")
            if gate.lines_capped(ctx.channel.id, now):
                reasons.append("tope de líneas de la última hora alcanzado")
            if budget["limit"] and budget["remaining"] == 0:
                reasons.append("presupuesto proactivo de hoy agotado (las menciones siguen funcionando)")
            if c_tokens < 1.0:
                reasons.append("rate limit de canal activo")

            embed.add_field(
                name="Bloqueos activos",
                value="\n".join(f"{DaletAtoms.GLYPH_SUB} {r}" for r in reasons) if reasons
                else "Ninguno. Si el pre-filtro dice que sí, puede hablar.",
                inline=False,
            )
            embed.set_footer(text="sistema de proactividad · Dalet")
            await ctx.send(embed=embed)

        except Exception as e:
            # Spec-027: el detalle va al log, nunca al canal
            logger.error(f"Error in proactive_debug: {e}", exc_info=e)
            await ctx.send(f"{DaletAtoms.GLYPH_CROSS} Error al obtener información de debug.")

    async def _server_lang(self, ctx) -> str:
        try:
            return await self.bot.admin_repo.get_server_language(ctx.guild.id)
        except Exception:
            return "en"

    async def _set_reply_mode(self, ctx, mode: str):
        lang = await self._server_lang(ctx)
        try:
            await self.repo.set_server_reply_mode(ctx.guild.id, ctx.guild.name, mode)
            await ctx.send(t("admin.reply_mode_set", lang, mode=t(f"admin.reply_mode_{mode}", lang)))
        except Exception as e:
            logger.error(f"Error in reactive {mode}: {e}", exc_info=e)
            await ctx.send(f"{DaletAtoms.GLYPH_CROSS} Error")

    @commands.group(name="reactive", invoke_without_command=True)
    @commands.has_permissions(administrator=True)
    async def reactive(self, ctx):
        """[ADMIN] Cuándo responde Dalet en el servidor: all, mention u off (Spec-026)."""
        await ctx.send(t("admin.reply_mode_usage", await self._server_lang(ctx)))

    @reactive.command(name="all", aliases=["on"])
    @commands.has_permissions(administrator=True)
    async def reactive_all(self, ctx):
        """Responde a @, a respuestas y cuando la llaman por su nombre."""
        await self._set_reply_mode(ctx, "all")

    @reactive.command(name="mention", aliases=["mentions", "mencion"])
    @commands.has_permissions(administrator=True)
    async def reactive_mention(self, ctx):
        """Solo responde a @Dalet o a respuestas a sus mensajes."""
        await self._set_reply_mode(ctx, "mention")

    @reactive.command(name="off")
    @commands.has_permissions(administrator=True)
    async def reactive_off(self, ctx):
        """No responde por nombre ni por mención."""
        await self._set_reply_mode(ctx, "off")

    @reactive.command(name="status")
    @commands.has_permissions(administrator=True)
    async def reactive_status(self, ctx):
        """Muestra el modo de respuesta actual."""
        lang = await self._server_lang(ctx)
        try:
            mode = await self.repo.get_server_reply_mode(ctx.guild.id)
            await ctx.send(t("admin.reply_mode_status", lang, mode=t(f"admin.reply_mode_{mode}", lang)))
        except Exception as e:
            logger.error(f"Error in reactive_status: {e}", exc_info=e)
            await ctx.send(f"{DaletAtoms.GLYPH_CROSS} Error")

async def setup(bot):
    await bot.add_cog(AIConfigCommands(bot))
