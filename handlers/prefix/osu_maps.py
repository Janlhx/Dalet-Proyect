"""Comandos d. de beatmaps: d.m y d.c, con detección del mapa en el canal (Spec-034 fase 2: OsuHandler partido en mixins)."""

import discord
from discord.ext import commands

from handlers.modules import osu_actions
from handlers.prefix.common import MODE_FLAG_ALIASES, logger
from services.osu_service import OsuService, OsuUserNotFoundError
from ui.atoms import DaletAtoms
from ui.locales import t


class OsuMapCommands:
    @staticmethod
    async def _get_reply_message(ctx):
        """Obtiene el mensaje al que se respondió (Reply) para extraer embeds de otros bots."""
        ref = getattr(getattr(ctx, "message", None), "reference", None)
        if not ref:
            return None
        resolved = getattr(ref, "resolved", None)
        if resolved is not None and not isinstance(resolved, discord.DeletedReferencedMessage):
            return resolved
        msg_id = getattr(ref, "message_id", None)
        if msg_id and getattr(ctx, "channel", None):
            try:
                return await ctx.channel.fetch_message(msg_id)
            except Exception:
                return None
        return None

    async def _detect_context_map_ref(self, ctx) -> tuple[int | None, int | None, str | None]:
        """Detecta mapa en Reply -> Últimos 25 mensajes (Bathbot/owo/Dalet) -> Memoria de canal."""
        ref_msg = await self._get_reply_message(ctx)
        if hasattr(self.osu, "detect_beatmap_from_discord"):
            return await self.osu.detect_beatmap_from_discord(
                getattr(ctx, "channel", None),
                ref_message=ref_msg,
                skip_message_id=getattr(getattr(ctx, "message", None), "id", None),
            )
        cached = self.osu.get_channel_map(ctx.channel.id) if hasattr(self.osu, "get_channel_map") else None
        if cached:
            return cached[0], None, cached[1]
        return None, None, None

    @staticmethod
    def _split_map_ref_and_user_args(raw_args: str | None) -> tuple[str | None, str | None]:
        """Separa URL/ID de beatmap explícito de los argumentos de usuario/mods/servidor para d.c."""
        if not raw_args:
            return None, None
        map_tokens: list[str] = []
        rest_tokens: list[str] = []
        for part in raw_args.split():
            bid, bsid, _ = OsuService.parse_beatmap_reference(part)
            # En d.c solo tratar un token como beatmap explícito si es URL de osu! o ID >= 4 dígitos
            if bid and (not part.isdigit() or len(part) >= 4):
                map_tokens.append(part)
            elif bsid:
                map_tokens.append(part)
            else:
                rest_tokens.append(part)
        map_query = map_tokens[0] if map_tokens else None
        remaining = " ".join(rest_tokens).strip() or None
        return map_query, remaining

    @commands.command(name="m", aliases=["map", "beatmap", "bm"])
    async def osu_map(self, ctx, *, args: str = None):
        """Muestra info detallada de un beatmap y tabla de PP (+mods, -modo, Reply a otro bot, link/ID o búsqueda)."""
        server_lang = await self._resolve_lang(ctx)
        query_text, mods_list, mode_override = OsuService.parse_map_args(args)

        preferred_id = None
        fallback_mode = "osu"
        resolved_query = query_text or None
        if not resolved_query:
            det_bid, det_bsid, det_mode = await self._detect_context_map_ref(ctx)
            if not det_bid and not det_bsid:
                return await ctx.send(t("osu.map_no_recent", server_lang))
            preferred_id = det_bid
            if not preferred_id and det_bsid:
                resolved_query = f"https://osu.ppy.sh/s/{det_bsid}"
            fallback_mode = det_mode or "osu"

        try:
            async with ctx.typing():
                reply = await osu_actions.map_card(
                    self.bot,
                    query=resolved_query,
                    preferred_id=preferred_id,
                    mode_override=mode_override,
                    fallback_mode=fallback_mode,
                    mods=mods_list,
                    lang=server_lang,
                    channel_id=ctx.channel.id,
                )
            await self._send_card(ctx, reply)

        except Exception as e:
            logger.error(f"Error en d.m ({args}): {e}", exc_info=True)
            await ctx.send(f"{DaletAtoms.GLYPH_CROSS} error consultando el beatmap.")

    @commands.command(name="c", aliases=["compare", "mapcompare", "compareplay", "sc", "scores"])
    async def osu_map_compare(self, ctx, *, args: str = None):
        """Compara tus jugadas (o las de otro jugador) en el último mapa del canal/Reply o un link de beatmap (d.c)."""
        server_lang = await self._resolve_lang(ctx)
        map_query, user_filter_args = self._split_map_ref_and_user_args(args)

        det_bid, det_bsid, det_mode = (None, None, None)
        if not map_query:
            det_bid, det_bsid, det_mode = await self._detect_context_map_ref(ctx)
            if not det_bid and not det_bsid:
                return await ctx.send(t("osu.map_no_recent", server_lang))

        default_mode = det_mode or "osu"
        username, mode, _, mods_filter, server = await self._parse_osu_filter_args(
            ctx, user_filter_args, default_filter="last", default_mode=default_mode
        )
        if not username:
            return

        resolved_query = map_query
        if not resolved_query and not det_bid and det_bsid:
            resolved_query = f"https://osu.ppy.sh/s/{det_bsid}"

        has_explicit_mode = any(
            tok.lower().startswith("-") and tok.lower().lstrip("-") in MODE_FLAG_ALIASES
            for tok in (user_filter_args or "").split()
        )
        try:
            async with ctx.typing():
                reply = await osu_actions.compare_card(
                    self.bot,
                    username=username,
                    query=resolved_query,
                    preferred_id=det_bid,
                    mode_override=mode if has_explicit_mode else None,
                    detected_mode=det_mode,
                    mode_hint=mode,
                    mods=mods_filter,
                    server=server,
                    lang=server_lang,
                    channel_id=ctx.channel.id,
                )
            await self._send_card(ctx, reply)
        except OsuUserNotFoundError as e:
            await ctx.send(f"{DaletAtoms.GLYPH_CROSS} {e}")
        except Exception as e:
            logger.error(f"Error en d.c ({args}): {e}", exc_info=True)
            await ctx.send(f"{DaletAtoms.GLYPH_CROSS} error consultando tus jugadas en el beatmap.")
