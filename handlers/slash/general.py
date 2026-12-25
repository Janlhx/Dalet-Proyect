"""Comandos slash generales: info, ayuda, feedback, lore y resumen (Spec-034 fase 2: SlashCommands partido en mixins)."""

from typing import Literal

import discord
from discord import app_commands
from discord.utils import format_dt

from handlers.dalet_helpcommands_handlers import HelpPaginator, build_donate_embed, build_donate_view, build_help_pages
from handlers.slash.common import logger
from services.feedback_service import FeedbackService
from ui.atoms import DaletAtoms
from ui.locales import t
from ui.molecules import DaletMolecules
from ui.organisms import DaletOrganisms


class GeneralSlashMixin:
    @app_commands.command(name="ping", description="Checks bot response latency in milliseconds.")
    async def slash_ping(self, interaction: discord.Interaction):
        latency = round(self.bot.latency * 1000)
        await interaction.response.send_message(
            f"{DaletAtoms.GLYPH_POINTER} response time: **{latency}ms**. don't rush me.", ephemeral=True
        )

    @app_commands.command(name="stats", description="Displays your server social activity statistics.")
    @app_commands.describe(user="User to inspect (defaults to yourself)")
    async def slash_stats(self, interaction: discord.Interaction, user: discord.Member = None):
        member = user or interaction.user
        server_lang = await self._resolve_lang(interaction)
        await interaction.response.defer()
        try:
            stats = await self.bot.user_repo.get_user_social_stats(member.id, interaction.guild_id)
            avatar = member.avatar.url if member.avatar else None
            embed = DaletOrganisms.create_user_stats_card(member.display_name, stats, avatar, lang=server_lang)
            await interaction.followup.send(embed=embed)
        except Exception as e:
            logger.error(f"Error en /stats: {e}")
            await interaction.followup.send(t("general.user_stats_fail", server_lang), ephemeral=True)

    @app_commands.command(name="userinfo", description="Displays detailed information about a server member.")
    @app_commands.describe(user="Member to inspect")
    async def slash_userinfo(self, interaction: discord.Interaction, user: discord.Member = None):
        member = user or interaction.user
        server_lang = await self._resolve_lang(interaction)
        desc = (
            f"• {DaletAtoms.bold(t('userinfo.id', server_lang))}: {DaletAtoms.code(member.id)}\n"
            f"• {DaletAtoms.bold(t('userinfo.created', server_lang))}: {format_dt(member.created_at, 'D')}\n"
            f"• {DaletAtoms.bold(t('userinfo.joined', server_lang))}: {format_dt(member.joined_at, 'D')}\n"
        )
        embed = DaletOrganisms.create_simple_embed(t("userinfo.title", server_lang, username=member.display_name), desc)
        if member.avatar:
            embed.set_thumbnail(url=member.avatar.url)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="serverinfo", description="Displays information about the current server.")
    async def slash_serverinfo(self, interaction: discord.Interaction):
        g = interaction.guild
        server_lang = await self._resolve_lang(interaction)
        desc = (
            f"• {DaletAtoms.bold(t('serverinfo.members', server_lang))}: {DaletAtoms.code(g.member_count)}\n"
            f"• {DaletAtoms.bold(t('serverinfo.owner', server_lang))}: {g.owner.mention}\n"
            f"• {DaletAtoms.bold(t('serverinfo.created', server_lang))}: {format_dt(g.created_at, 'D')}\n"
        )
        embed = DaletOrganisms.create_simple_embed(t("serverinfo.title", server_lang, name=g.name), desc)
        if g.icon:
            embed.set_thumbnail(url=g.icon.url)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="info", description="Displays Dalet's profile card, version, and information.")
    async def slash_info(self, interaction: discord.Interaction):
        server_lang = await self._resolve_lang(interaction)

        tagline = t("info.tagline", server_lang)
        lbl_creator = t("info.creator", server_lang)
        lbl_status = t("info.status", server_lang)
        status_desc = t("info.status_desc", server_lang)
        lbl_prefix = t("info.prefix", server_lang)
        prefix_desc = t("info.prefix_desc", server_lang)
        hint_changelog = t("info.changelog_hint", server_lang)
        hint_help = t("info.help_hint", server_lang)
        hint_feedback = t("info.feedback_hint", server_lang)

        embed = discord.Embed(
            title=f"{DaletAtoms.EMOJI_DALET} Dalet {DaletAtoms.VERSION}",
            description=(
                f'{tagline}\n\n'
                f"{DaletAtoms.GLYPH_POINTER} **{lbl_creator}**: Litxe\n"
                f"{DaletAtoms.GLYPH_POINTER} **{lbl_status}**: {status_desc}\n"
                f"{DaletAtoms.GLYPH_POINTER} **{lbl_prefix}**: {prefix_desc}\n\n"
                f"{DaletAtoms.GLYPH_SUB} {hint_feedback}\n"
                f"{DaletAtoms.GLYPH_SUB} {hint_changelog}\n"
                f"{DaletAtoms.GLYPH_SUB} {hint_help}"
            ),
            color=DaletAtoms.COLOR_PRIMARY,
        )
        if self.bot.user and self.bot.user.display_avatar:
            embed.set_thumbnail(url=self.bot.user.display_avatar.url)
        DaletMolecules.add_standard_footer(embed, context_text=f"{DaletAtoms.VERSION} │ Litxe")
        await interaction.response.send_message(embed=embed)

    @app_commands.command(
        name="changelog", description="Displays version release notes, the major milestone, and recently merged PRs."
    )
    async def slash_changelog(self, interaction: discord.Interaction):
        server_lang = await self._resolve_lang(interaction)

        custom = getattr(self.bot, "custom_changelog", None)
        from services.changelog_service import ChangelogService

        # defer: leer GitHub puede tardar más que los 3 s que Discord da para responder.
        await interaction.response.defer()
        await ChangelogService.refresh_from_github()
        embed = ChangelogService.build_embed(server_lang=server_lang, custom_banner=custom)

        if self.bot.user and self.bot.user.display_avatar:
            embed.set_thumbnail(url=self.bot.user.display_avatar.url)

        await interaction.followup.send(embed=embed)

    @app_commands.command(name="help", description="Displays an interactive categorized command guide.")
    async def slash_help(self, interaction: discord.Interaction):
        server_lang = await self._resolve_lang(interaction)
        pages, category_names = build_help_pages(self.bot, interaction.user, server_lang=server_lang)
        view = HelpPaginator(pages, category_names, lang=server_lang)
        await interaction.response.send_message(embed=pages[0], view=view, ephemeral=True)

    @app_commands.command(
        name="donate", description="Shows Dalet's Ko-fi link, in case you want to support her. Everything stays free."
    )
    async def slash_donate(self, interaction: discord.Interaction):
        server_lang = await self._resolve_lang(interaction)
        await interaction.response.send_message(
            embed=build_donate_embed(self.bot, server_lang),
            view=build_donate_view(server_lang),
            ephemeral=True,
        )

    @app_commands.command(
        name="feedback", description="Sends feedback, suggestions, or bug reports directly to the developer."
    )
    @app_commands.describe(message="Feedback, suggestion, or bug report to deliver")
    async def slash_feedback(self, interaction: discord.Interaction, message: str):
        await interaction.response.defer(ephemeral=True)
        server_lang = await self._resolve_lang(interaction)

        # Anti-spam Cooldown (5 minutos)
        cooldown_remaining = await FeedbackService.check_user_cooldown(interaction.user.id)
        if cooldown_remaining > 0:
            mins = max(1, (cooldown_remaining + 59) // 60)
            warning_msg = (
                f"{DaletAtoms.GLYPH_POINTER} Has enviado una sugerencia recientemente. Para evitar saturación, por favor espera **{mins} minuto(s)** antes de enviar otra."
                if server_lang == "es"
                else f"{DaletAtoms.GLYPH_POINTER} You have submitted feedback recently. To prevent spam, please wait **{mins} minute(s)** before sending another."
            )
            await interaction.followup.send(warning_msg, ephemeral=True)
            return

        sent = await FeedbackService.send_feedback(
            bot=self.bot, author=interaction.user, content=message, guild=interaction.guild, channel=interaction.channel
        )
        if sent:
            await interaction.followup.send(t("feedback.success", server_lang), ephemeral=True)
        else:
            await interaction.followup.send(t("feedback.error", server_lang), ephemeral=True)

    @app_commands.command(
        name="lore", description="Searches server history and chat archives with cynical AI commentary."
    )
    @app_commands.describe(query="Topic to research in server history")
    async def slash_lore(self, interaction: discord.Interaction, query: str):
        # Cooldown anti-spam de 10s por usuario
        cd_left = self._check_cooldown(f"lore:{interaction.user.id}", 10.0)
        if cd_left:
            return await interaction.response.send_message(
                f"{DaletAtoms.GLYPH_POINTER} Calma, espera `{cd_left:.0f}s` antes de volver a investigar lore.",
                ephemeral=True,
            )

        await interaction.response.defer()
        lang = await self._resolve_lang(interaction)
        try:
            # Truncar query de búsqueda abusiva (máx 150 caracteres)
            clean_query = query.strip()[:150]
            resultados = await self.bot.user_repo.search_lore(clean_query, interaction.channel_id, limit=20)
            if not resultados:
                return await interaction.followup.send(
                    f"{DaletAtoms.GLYPH_POINTER} ni idea de qué es '{clean_query}'. ese lore te lo inventaste."
                )

            bot_name = "Dalet"
            if interaction.guild_id:
                try:
                    bot_name = await self.bot.admin_repo.get_server_custom_name(interaction.guild_id)
                except Exception:
                    pass

            lineas = []
            for r in resultados:
                ts = r['Timestamp'] if isinstance(r, dict) else r[2]
                fecha = str(ts)[:10] if ts else "??/??/????"
                usr = r['UserName'] if isinstance(r, dict) else r[0]
                cnt = r['Content'] if isinstance(r, dict) else r[1]
                if usr and usr.lower() in ("dalet", (bot_name or "").lower()):
                    usr = f"Tú ({bot_name})"
                lineas.append(f"[{fecha}] {usr}: {cnt}")

            prompt = (
                f"ESTÁS INVESTIGANDO EL LORE DEL SERVIDOR sobre \"{clean_query}\":\n"
                + "\n".join(lineas)
                + "\nResponde de forma sarcástica y directa, como quien revisó los archivos."
            )
            respuesta = await self.bot.nlp_service.generate_reply(
                prompt, "", interaction.user.display_name, bot_name=bot_name, max_tokens=450, language=lang
            )
            await interaction.followup.send(
                respuesta or f"{DaletAtoms.GLYPH_POINTER} me dio pereza leer los archivos. inténtalo otra vez.",
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except Exception as e:
            logger.error(f"Error en /lore: {e}")
            await interaction.followup.send(f"{DaletAtoms.GLYPH_CROSS} error leyendo los archivos.", ephemeral=True)

    @app_commands.command(
        name="resumir", description="Genera un resumen inteligente de la conversación reciente del canal."
    )
    @app_commands.describe(
        limit="Cantidad de mensajes recientes a analizar (10 a 50, por defecto: 25).",
        estilo="Tono del resumen: 'dalet' (ingenioso y con personalidad) o 'neutral' (objetivo y analítico).",
    )
    async def slash_resumir(
        self,
        interaction: discord.Interaction,
        limit: int = 25,
        estilo: Literal["dalet", "neutral"] = "dalet",
    ):
        # Cooldown anti-spam de 15s por canal
        cd_left = self._check_cooldown(f"resumir:{interaction.channel_id}", 15.0)
        if cd_left:
            return await interaction.response.send_message(
                f"{DaletAtoms.GLYPH_POINTER} Este canal ya fue resumido hace poco. Espera `{cd_left:.0f}s` antes de pedir otro resumen.",
                ephemeral=True,
            )

        await interaction.response.defer()
        try:
            clamped_limit = min(max(10, limit), 50)
            channel = interaction.channel
            if not channel or not hasattr(channel, "history"):
                return await interaction.followup.send(
                    f"{DaletAtoms.GLYPH_CROSS} No se puede acceder al historial de este canal.", ephemeral=True
                )

            raw_messages = []
            async for msg in channel.history(limit=clamped_limit + 5):
                # Omitir invocaciones vacías o el propio mensaje actual
                if msg.id == interaction.id:
                    continue
                raw_messages.append(msg)
                if len(raw_messages) >= clamped_limit:
                    break

            if len(raw_messages) < 3:
                return await interaction.followup.send(
                    f"{DaletAtoms.GLYPH_POINTER} No hay suficientes mensajes recientes para generar un resumen.",
                    ephemeral=True,
                )

            # Invertir para leer en orden cronológico (antiguo -> reciente)
            raw_messages.reverse()

            lineas = []
            for m in raw_messages:
                author_name = m.author.display_name or m.author.name
                content = (m.clean_content or "").strip()
                if not content and m.attachments:
                    content = f"[Adjuntó {len(m.attachments)} archivo(s)/imagen(es)]"
                elif not content and m.embeds:
                    content = "[Envió un embed/enlace]"
                elif m.attachments:
                    content += f" (+{len(m.attachments)} adjunto(s))"

                if len(content) > 300:
                    content = content[:300] + "…"

                lineas.append(f"{author_name}: {content}")

            historial = "\n".join(lineas)

            if estilo == "dalet":
                system_prompt = (
                    "Eres Dalet, una chica aguda, observadora, ligeramente sarcástica y muy carismática de Discord. "
                    "Tu tarea es resumir la conversación reciente de este canal sin rodeos innecesarios. "
                    "Sigue ESTRICTAMENTE esta estructura en Markdown (sin emojis coloridos):\n"
                    "### ▸ En pocas palabras (TL;DR)\n"
                    "(1 o 2 oraciones resumiendo el punto central de lo que pasó)\n\n"
                    "### ▫ Temas clave\n"
                    "▫ (Punto 1 claro)\n"
                    "▫ (Punto 2 claro)\n"
                    "▫ (Punto 3 claro si aplica)\n\n"
                    "### ✦ El veredicto de Dalet\n"
                    "(Un comentario ingenioso, con tu humor seco y personalidad sobre de qué estaban hablando)"
                )
            else:
                system_prompt = (
                    "Eres un asistente analítico y neutral especializado en síntesis de conversaciones. "
                    "Tu tarea es resumir objetivamente la conversación reciente de este canal. "
                    "Sigue ESTRICTAMENTE esta estructura en Markdown (sin emojis coloridos):\n"
                    "### ▸ En pocas palabras (TL;DR)\n"
                    "(1 o 2 oraciones con el resumen ejecutivo central)\n\n"
                    "### ▫ Temas clave\n"
                    "▫ (Punto 1 objetivo)\n"
                    "▫ (Punto 2 objetivo)\n"
                    "▫ (Punto 3 objetivo si aplica)\n\n"
                    "### ✦ Conclusión\n"
                    "(Cierre analítico y neutral del estado de la conversación)"
                )

            user_prompt = f"Analiza esta conversación reciente ({len(raw_messages)} mensajes):\n\n{historial}\n\nGenera el resumen estructurado:"

            resumen = await self.bot.nlp_service.generate_reply(
                user_prompt,
                "Resumen de Chat",
                interaction.user.display_name or interaction.user.name,
                system_prompt_override=system_prompt,
                max_tokens=550,
            )

            if not resumen:
                return await interaction.followup.send(
                    f"{DaletAtoms.GLYPH_CROSS} No pude generar el resumen esta vez.", ephemeral=True
                )

            color = DaletAtoms.COLOR_PRIMARY if estilo == "dalet" else DaletAtoms.COLOR_INFO
            estilo_label = "Modo Dalet" if estilo == "dalet" else "Modo Neutral"
            embed = discord.Embed(
                title=f"{DaletAtoms.EMOJI_DALET} Resumen del Canal │ {estilo_label}", description=resumen, color=color
            )
            ch_name = getattr(channel, "name", "chat")
            embed.set_author(
                name=f"#{ch_name} │ {len(raw_messages)} mensajes analizados",
                icon_url=interaction.guild.icon.url if interaction.guild and interaction.guild.icon else None,
            )
            DaletMolecules.add_standard_footer(embed, context_text="Resumen Inteligente con IA")
            await interaction.followup.send(embed=embed)
        except Exception as e:
            logger.error(f"Error en /resumir: {e}")
            await interaction.followup.send(
                f"{DaletAtoms.GLYPH_CROSS} Ocurrió un error al generar el resumen.", ephemeral=True
            )

    @app_commands.command(name="dm", description="Start a private conversation with Dalet in your DMs.")
    @app_commands.describe(message="Optional first message to send to Dalet in private")
    async def slash_dm(self, interaction: discord.Interaction, message: str = None):
        from services.ai_budget import AiScope, ai_budget, over_budget_message, set_ai_scope
        from services.cooldowns import osu_cooldowns

        locale_str = str(getattr(interaction, "locale", "") or "").lower()
        lang = "es" if locale_str.startswith("es") else "en"
        is_es = lang == "es"

        wait = osu_cooldowns.hit(interaction.user.id, "dm")
        if wait > 0:
            msg = (
                f"{DaletAtoms.GLYPH_POINTER} espera {max(1, int(wait))}s antes de volver a usar `/dm`."
                if is_es
                else f"{DaletAtoms.GLYPH_POINTER} wait {max(1, int(wait))}s before using `/dm` again."
            )
            return await interaction.response.send_message(msg, ephemeral=True)

        await interaction.response.defer(ephemeral=True)

        nlp_cog = self.bot.get_cog("DaletNLPChat")
        if nlp_cog is not None and hasattr(nlp_cog, "dm_languages"):
            nlp_cog.dm_languages[interaction.user.id] = lang

        try:
            dm_channel = interaction.user.dm_channel or await interaction.user.create_dm()
        except discord.Forbidden:
            osu_cooldowns.release(interaction.user.id, "dm")
            closed_msg = (
                f"{DaletAtoms.GLYPH_CROSS} tienes los DMs cerrados. activa *Permitir mensajes directos* en la privacidad del servidor y vuelve a probar."
                if is_es
                else f"{DaletAtoms.GLYPH_CROSS} your DMs are closed. enable *Allow direct messages* in this server's privacy settings and try again."
            )
            return await interaction.followup.send(closed_msg, ephemeral=True)
        except Exception as e:
            osu_cooldowns.release(interaction.user.id, "dm")
            logger.error(f"Error abriendo DM para {interaction.user.id}: {e}")
            fail_msg = (
                f"{DaletAtoms.GLYPH_CROSS} no pude abrir el chat privado ahora mismo."
                if is_es
                else f"{DaletAtoms.GLYPH_CROSS} couldn't open a private chat right now."
            )
            return await interaction.followup.send(fail_msg, ephemeral=True)

        clean_msg = (message or "").strip()[:400]
        if not clean_msg:
            greeting = (
                "buenas, ya estamos por privado. dime qué necesitas o de qué quieres charlar (lo que hablamos aquí se queda entre nosotros)."
                if is_es
                else "hey, we're in private now. tell me what's up or what you want to talk about (what stays here stays here)."
            )
            try:
                await dm_channel.send(greeting)
            except discord.Forbidden:
                osu_cooldowns.release(interaction.user.id, "dm")
                closed_msg = (
                    f"{DaletAtoms.GLYPH_CROSS} no puedo escribirte al privado. revisa que tengas los DMs abiertos."
                    if is_es
                    else f"{DaletAtoms.GLYPH_CROSS} I can't send you DMs. make sure your direct messages are open."
                )
                return await interaction.followup.send(closed_msg, ephemeral=True)
            confirm = (
                f"{DaletAtoms.GLYPH_CHECK} te escribí al privado. responde ahí cuando quieras."
                if is_es
                else f"{DaletAtoms.GLYPH_CHECK} sent you a DM. reply there whenever you want."
            )
            return await interaction.followup.send(confirm, ephemeral=True)

        # Primer mensaje incluido: respetar exactamente los límites globales de usuario y RPM del canal DM
        budget_scope = AiScope(None, interaction.user.id, dm_channel.id)
        set_ai_scope(None, interaction.user.id, dm_channel.id)
        budget_block = ai_budget.check(budget_scope)
        if budget_block:
            return await interaction.followup.send(over_budget_message(lang), ephemeral=True)

        try:
            context = ""
            if hasattr(self.bot, "memory_service") and self.bot.memory_service:
                context = await self.bot.memory_service.get_relevant_context(
                    dm_channel.id,
                    interaction.user.id,
                    clean_msg,
                    check_user_memory=True,
                    bot_id=self.bot.user.id if self.bot.user else None,
                    bot_name="Dalet",
                    user_name=interaction.user.display_name,
                    server_id=None,
                )
            reply = await self.bot.nlp_service.generate_reply(
                clean_msg,
                context,
                interaction.user.display_name,
                bot_name="Dalet",
                user_id=interaction.user.id,
                channel_id=dm_channel.id,
                is_reactive=True,
                language=lang,
                is_dm=True,
            )
            if not reply:
                fail_msg = (
                    f"{DaletAtoms.GLYPH_CROSS} no pude responder ahora mismo, inténtalo en un momento."
                    if is_es
                    else f"{DaletAtoms.GLYPH_CROSS} couldn't reply right now, try again in a moment."
                )
                return await interaction.followup.send(fail_msg, ephemeral=True)

            await dm_channel.send(reply)
            confirm = (
                f"{DaletAtoms.GLYPH_CHECK} te respondí por privado. seguimos por ahí."
                if is_es
                else f"{DaletAtoms.GLYPH_CHECK} replied in your DMs. we can keep chatting there."
            )
            return await interaction.followup.send(confirm, ephemeral=True)
        except discord.Forbidden:
            osu_cooldowns.release(interaction.user.id, "dm")
            closed_msg = (
                f"{DaletAtoms.GLYPH_CROSS} no puedo escribirte al privado. revisa que tengas los DMs abiertos."
                if is_es
                else f"{DaletAtoms.GLYPH_CROSS} I can't send you DMs. make sure your direct messages are open."
            )
            return await interaction.followup.send(closed_msg, ephemeral=True)
        except Exception as e:
            logger.error(f"Error en /dm para {interaction.user.id}: {e}")
            fail_msg = (
                f"{DaletAtoms.GLYPH_CROSS} ocurrió un error al enviarte el mensaje privado."
                if is_es
                else f"{DaletAtoms.GLYPH_CROSS} something went wrong sending your DM."
            )
            return await interaction.followup.send(fail_msg, ephemeral=True)
