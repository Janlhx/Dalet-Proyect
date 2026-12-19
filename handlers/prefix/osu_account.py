"""Comandos d. de cuenta: idioma, link, unlink, logros y coach (Spec-034 fase 2: OsuHandler partido en mixins)."""

import typing

import discord
from discord.ext import commands

from handlers.dalet_osu_presenter import OsuPresenter
from handlers.modules.osu_achievements_view import (
    achievement_args,
    achievements_response,
)
from handlers.modules.osu_achievements_view import clean_mode as clean_achievement_mode
from handlers.modules.osu_coach_view import pick_replay, run_coach
from handlers.prefix.common import MODE_FLAG_ALIASES, SERVER_FLAG_ALIASES, logger
from services.osu_service import OsuUserNotFoundError
from ui.atoms import DaletAtoms
from ui.locales import t


class OsuAccountCommands:
    @commands.command(name="lang", aliases=["language", "idioma"])
    async def set_language_cmd(self, ctx, *, args: str = None):
        """Configura tu idioma personal (es/en/auto) o el del servidor (d.lang server es)."""
        lang = await self._resolve_lang(ctx)
        is_es = lang.startswith("es")
        if not args:
            msg = (
                f"{DaletAtoms.GLYPH_POINTER} Idioma actual: **{lang.upper()}**. Usa `d.lang es`, `d.lang en` o `d.lang auto`."
                if is_es
                else f"{DaletAtoms.GLYPH_POINTER} Current language: **{lang.upper()}**. Use `d.lang es`, `d.lang en`, or `d.lang auto`."
            )
            return await ctx.send(msg)

        tokens = [t_part.lower().strip() for t_part in args.split() if t_part.strip()]
        scope = "user"
        target_lang = tokens[0]
        if len(tokens) >= 2 and tokens[0] in ("server", "srv", "guild", "sv"):
            scope = "server"
            target_lang = tokens[1]

        lang_map = {
            "es": "es",
            "esp": "es",
            "spanish": "es",
            "español": "es",
            "espanol": "es",
            "en": "en",
            "eng": "en",
            "english": "en",
            "ingles": "en",
            "inglés": "en",
            "auto": "auto",
            "reset": "auto",
            "default": "auto",
            "none": "auto",
        }
        norm_lang = lang_map.get(target_lang)
        if not norm_lang:
            return await ctx.send(
                f"{DaletAtoms.GLYPH_CROSS} Usa `d.lang es`, `d.lang en` o `d.lang auto`."
                if is_es
                else f"{DaletAtoms.GLYPH_CROSS} Use `d.lang es`, `d.lang en`, or `d.lang auto`."
            )

        if scope == "server":
            if not ctx.guild or not ctx.author.guild_permissions.administrator:
                return await ctx.send(
                    f"{DaletAtoms.GLYPH_CROSS} Necesitas permisos de Administrador para cambiar el idioma del servidor."
                    if is_es
                    else f"{DaletAtoms.GLYPH_CROSS} You need Administrator permissions to change the server language."
                )
            srv_code = "en" if norm_lang == "auto" else norm_lang
            await self.bot.admin_repo.set_server_language(ctx.guild.id, srv_code, ctx.guild.name)
            return await ctx.send(f"{DaletAtoms.GLYPH_CHECK} {t('lang.updated', srv_code)}")

        await self.bot.admin_repo.set_user_language(
            ctx.author.id, None if norm_lang == "auto" else norm_lang, str(ctx.author)
        )
        eff = await self._resolve_lang(ctx)
        if norm_lang == "auto":
            confirm = (
                f"{DaletAtoms.GLYPH_CHECK} Tu idioma personal ahora sigue el del servidor (**{eff.upper()}**)."
                if eff.startswith("es")
                else f"{DaletAtoms.GLYPH_CHECK} Your personal language now follows the server default (**{eff.upper()}**)."
            )
        else:
            confirm = (
                f"{DaletAtoms.GLYPH_CHECK} Tu idioma personal se ha actualizado a **Español**."
                if norm_lang == "es"
                else f"{DaletAtoms.GLYPH_CHECK} Your personal language has been set to **English**."
            )
        await ctx.send(confirm)

    @commands.command(name="link")
    async def link(self, ctx, *, args: str = None):
        """Vincula tu cuenta de Discord con tu perfil de osu! (soporta -aka, -rx, -ap, -gatari, -modo)."""
        lang = await self._resolve_lang(ctx)
        is_es = lang.startswith("es")
        if not args or not args.strip():
            linked_summary = ""
            try:
                if hasattr(self.repo, "get_linked_accounts"):
                    accounts = await self.repo.get_linked_accounts(ctx.author.id)
                    if isinstance(accounts, dict) and accounts:
                        rows_txt = "\n".join(
                            f"{DaletAtoms.GLYPH_SUB} **{OsuPresenter.server_title(srv)}**: `{uname}`"
                            for srv, uname in accounts.items()
                        )
                        hdr = "Cuentas vinculadas actualmente:" if is_es else "Currently linked accounts:"
                        linked_summary = f"\n\n{hdr}\n{rows_txt}"
            except Exception:
                pass
            msg = (
                f"{DaletAtoms.GLYPH_POINTER} Uso: `d.link <usuario> [-aka|-rx|-ap|-gatari] [-std|-mania|-taiko|-ctb]`{linked_summary}"
                if is_es
                else f"{DaletAtoms.GLYPH_POINTER} Usage: `d.link <username> [-aka|-rx|-ap|-gatari] [-std|-mania|-taiko|-ctb]`{linked_summary}"
            )
            return await ctx.send(msg)

        server = "bancho"
        mode = None
        user_tokens = []
        for part in args.split():
            low = part.lower().strip()
            stripped = low.lstrip("-")
            if low.startswith("-") and stripped in SERVER_FLAG_ALIASES:
                server = self._merge_server_flag(server, SERVER_FLAG_ALIASES[stripped])
            elif low.startswith("-") and stripped in MODE_FLAG_ALIASES:
                mode = MODE_FLAG_ALIASES[stripped]
            else:
                user_tokens.append(part)

        osu_username = self._clean_username_tokens(user_tokens)
        if not osu_username:
            return await ctx.send(
                f"{DaletAtoms.GLYPH_CROSS} Especifica tu nombre de usuario de osu! (ej: `d.link tu_nombre -gatari`)."
                if is_es
                else f"{DaletAtoms.GLYPH_CROSS} Specify your osu! username (e.g. `d.link your_name -gatari`)."
            )
        if osu_username.startswith("<@") and osu_username.endswith(">"):
            return await ctx.send(
                f"{DaletAtoms.GLYPH_CROSS} Escribe tu nombre de usuario de osu!, no una mención de Discord."
                if is_es
                else f"{DaletAtoms.GLYPH_CROSS} Enter your osu! username, not a Discord mention."
            )

        srv_label = OsuPresenter.server_title(server)
        try:
            async with ctx.typing():
                user_data = await self.osu.get_user(osu_username, mode=mode or "osu", server=server)

            if not user_data or "statistics" not in user_data:
                return await ctx.send(
                    f"{DaletAtoms.GLYPH_CROSS} no encontré a `{osu_username}` en **{srv_label}**."
                    if is_es
                    else f"{DaletAtoms.GLYPH_CROSS} couldn't find `{osu_username}` on **{srv_label}**."
                )

            stats = user_data.get("statistics", {}) or {}
            pp = float(stats.get("pp", 0.0) or 0.0)
            gr = stats.get("global_rank")
            cr = stats.get("country_rank")
            acc = float(stats.get("hit_accuracy", 0.0) or 0.0)
            resolved_mode = (mode or user_data.get("playmode") or "osu").lower().strip()

            await self.repo.link_account(
                ctx.author.id,
                user_data["username"],
                user_data["id"],
                resolved_mode,
                pp,
                gr,
                cr,
                acc,
                server=server,
            )

            if server == "bancho":
                try:
                    await self.bot.analytics_repo.record_osu_snapshot(ctx.author.id, pp, gr, cr, acc, resolved_mode)
                except Exception:
                    pass

            mode_label = OsuPresenter.mode_title(resolved_mode)
            msg = (
                f"{DaletAtoms.GLYPH_CHECK} cuenta vinculada con éxito a **{user_data['username']}** (`{srv_label}` · `{mode_label}`)."
                if is_es
                else f"{DaletAtoms.GLYPH_CHECK} account linked to **{user_data['username']}** (`{srv_label}` · `{mode_label}`)."
            )
            await ctx.send(msg)

        except OsuUserNotFoundError:
            await ctx.send(
                f"{DaletAtoms.GLYPH_CROSS} no encontré a `{osu_username}` en **{srv_label}**."
                if is_es
                else f"{DaletAtoms.GLYPH_CROSS} couldn't find `{osu_username}` on **{srv_label}**."
            )
        except Exception as e:
            logger.error(f"Error en d.link ({server} / {osu_username}): {e}", exc_info=True)
            await ctx.send(
                f"{DaletAtoms.GLYPH_CROSS} error al vincular la cuenta en **{srv_label}**."
                if is_es
                else f"{DaletAtoms.GLYPH_CROSS} failed to link account on **{srv_label}**."
            )

    @commands.command(name="unlink")
    async def unlink(self, ctx, *, args: str = None):
        """Desvincula tu cuenta de osu! (general o de un servidor específico con -aka/-rx/-gatari)."""
        lang = await self._resolve_lang(ctx)
        is_es = lang.startswith("es")
        server = None
        if args:
            for part in args.split():
                low = part.lower().strip()
                stripped = low.lstrip("-")
                if stripped in SERVER_FLAG_ALIASES:
                    cand = SERVER_FLAG_ALIASES[stripped]
                    server = self._merge_server_flag(server or "bancho", cand)
                elif stripped == "all":
                    server = None

        try:
            await self.repo.unlink_account(ctx.author.id, server=server)
            if server:
                srv_label = OsuPresenter.server_title(server)
                msg = (
                    f"{DaletAtoms.GLYPH_CHECK} vinculación con **{srv_label}** eliminada."
                    if is_es
                    else f"{DaletAtoms.GLYPH_CHECK} unlinked your **{srv_label}** account."
                )
            else:
                msg = (
                    f"{DaletAtoms.GLYPH_CHECK} vinculación con osu! eliminada."
                    if is_es
                    else f"{DaletAtoms.GLYPH_CHECK} osu! account unlinked."
                )
            await ctx.send(msg)
        except Exception as e:
            logger.error(f"Error en unlink: {e}")
            await ctx.send(f"{DaletAtoms.GLYPH_CROSS} error al desvincular.")

    @commands.command(name="achievements", aliases=["logros", "ach"])
    async def osu_achievements(self, ctx, member: typing.Optional[discord.Member] = None, *args: str):
        """Muestra los logros de osu! que Dalet ha juntado, por páginas (d.ach @alguien mania plays)."""
        member = member or ctx.author
        server_lang = await self._resolve_lang(ctx)
        mode, category = achievement_args(args)
        mode_clean = clean_achievement_mode(mode)
        try:
            async with ctx.typing():
                view, text = await achievements_response(
                    self.bot,
                    target_id=member.id,
                    target_name=member.display_name,
                    caller_id=ctx.author.id,
                    server_id=ctx.guild.id if ctx.guild else None,
                    mode=mode_clean,
                    lang=server_lang,
                    mode_title=OsuPresenter.mode_title(mode_clean),
                    category=category,
                )
            if text:
                return await ctx.send(text)
            if not view.needs_controls:
                return await ctx.send(embed=view.embed)
            view.message = await ctx.send(embed=view.embed, view=view)
        except Exception as e:
            logger.error(f"Error en d.achievements: {e}", exc_info=e)
            await ctx.send(f"{DaletAtoms.GLYPH_CROSS} {t('errors.generic', server_lang)}")

    @commands.command(name="coach")
    async def osu_coach(self, ctx):
        """Analiza un replay .osr adjunto (o el del mensaje al que respondes)."""
        server_lang = await self._resolve_lang(ctx)
        attachment = pick_replay(ctx.message.attachments)
        ref = ctx.message.reference
        if attachment is None and ref is not None:
            msg = ref.resolved if isinstance(ref.resolved, discord.Message) else None
            if msg is None and ref.message_id:
                try:
                    msg = await ctx.channel.fetch_message(ref.message_id)
                except Exception:
                    msg = None
            attachment = pick_replay(msg.attachments) if msg is not None else None
        if attachment is None:
            from services.cooldowns import osu_cooldowns

            osu_cooldowns.release(ctx.author.id, "osu_coach")
            any_file = ctx.message.attachments[0] if ctx.message.attachments else None
            key = "coach.not_osr" if any_file is not None else "coach.no_file"
            return await ctx.reply(t(key, server_lang), mention_author=False)
        status = await ctx.reply(
            f"{DaletAtoms.GLYPH_POINTER} {t('coach.analyzing', server_lang)}", mention_author=False
        )
        async with ctx.typing():
            embed, text, spent = await run_coach(
                self.bot,
                attachment,
                user_id=ctx.author.id,
                server_id=ctx.guild.id if ctx.guild else None,
                lang=server_lang,
            )
        if text:
            if not spent:
                from services.cooldowns import osu_cooldowns

                osu_cooldowns.release(ctx.author.id, "osu_coach")
            return await status.edit(content=text)
        await status.edit(content=None, embed=embed)
