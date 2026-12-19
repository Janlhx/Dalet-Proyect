"""Tarjetas de jugadas: recent, top y #1s (Spec-034 fase 2: OsuPresenter partido en mixins)."""

import discord

from ui.atoms import DaletAtoms
from ui.locales import t
from ui.molecules import DaletMolecules
from ui.osu_cards.common import (
    _calc_effective_sr,
    _format_acc,
    _format_mods,
    _format_play_pp,
    _format_stat_num,
    _get_country_flag,
    _mode_title,
    _profile_url,
    _server_title,
)
from ui.osu_cards.filters import OsuScoreFilters


class OsuPlayCards:
    @staticmethod
    def build_recent_card(
        username: str,
        mode: str,
        play: dict,
        user_data: dict = None,
        lang: str = "en",
        filter_by: str = "last",
        mods_filter: str | None = None,
    ) -> discord.Embed:
        """Construye una tarjeta de jugada reciente única, estructurada y sin ruido visual."""
        beatmap = play.get("beatmap", {})
        beatmapset = play.get("beatmapset", {})
        stats = play.get("statistics", {})

        title = beatmapset.get("title", "Desconocido")
        artist = beatmapset.get("artist", "")
        version = beatmap.get("version", "Normal")
        beatmap_id = beatmap.get("id", 0)
        map_url = f"https://osu.ppy.sh/b/{beatmap_id}" if beatmap_id else "https://osu.ppy.sh"

        b_attrs = play.get("beatmap_attributes") or {}
        stars = (
            play.get("official_sr")
            or b_attrs.get("star_rating")
            or _calc_effective_sr(beatmap, play.get("mods", []), mode=mode)
        )
        mods = _format_mods(play.get("mods", []))
        rank = play.get("rank", "F").upper()
        acc = _format_acc(play.get("accuracy", 0.0))

        pp_str = _format_play_pp(play, lang=lang, compact=False) or f"**{t('osu.no_pp', lang)}**"

        score = OsuScoreFilters._extract_score(play)
        max_combo = play.get("max_combo", 0)
        map_max_combo = beatmap.get("max_combo")
        combo_str = f"x{max_combo:,}/{map_max_combo:,}" if map_max_combo else f"x{max_combo:,}"

        c300 = int(stats.get("count_300") if stats.get("count_300") is not None else (stats.get("great") or 0))
        c100 = int(stats.get("count_100") if stats.get("count_100") is not None else (stats.get("ok") or 0))
        c50 = int(stats.get("count_50") if stats.get("count_50") is not None else (stats.get("meh") or 0))
        miss = int(stats.get("count_miss") if stats.get("count_miss") is not None else (stats.get("miss") or 0))
        hits_str = f"[{c300}/{c100}/{c50}/{miss}]"

        # Atributos del beatmap (con prioridad para rosu-pp / mods y speed_change aplicados)
        mods_list = play.get("mods", [])
        mods_upper = [m.upper() if isinstance(m, str) else m.get("acronym", "").upper() for m in mods_list]
        clock_rate = float(b_attrs.get("clock_rate") or 1.0)
        if clock_rate == 1.0:
            for m in mods_list:
                if (
                    isinstance(m, dict)
                    and isinstance(m.get("settings"), dict)
                    and m["settings"].get("speed_change") is not None
                ):
                    try:
                        clock_rate = float(m["settings"]["speed_change"])
                        break
                    except (TypeError, ValueError):
                        pass
        if clock_rate == 1.0:
            if any(m in ("DT", "NC") for m in mods_upper):
                clock_rate = 1.5
            elif any(m in ("HT", "DC") for m in mods_upper):
                clock_rate = 0.75

        ar = _format_stat_num(
            b_attrs.get("approach_rate") if b_attrs.get("approach_rate") is not None else beatmap.get("ar", 0.0)
        )
        od = _format_stat_num(
            b_attrs.get("overall_difficulty")
            if b_attrs.get("overall_difficulty") is not None
            else beatmap.get("accuracy", 0.0)
        )
        hp = _format_stat_num(b_attrs.get("hp") if b_attrs.get("hp") is not None else beatmap.get("drain", 0.0))
        cs = _format_stat_num(b_attrs.get("cs") if b_attrs.get("cs") is not None else beatmap.get("cs", 0.0))
        bpm = float(beatmap.get("bpm", 0) or 0) * clock_rate

        length_sec = beatmap.get("total_length") or beatmap.get("hit_length") or 0
        if length_sec and clock_rate != 1.0:
            length_sec = int(length_sec / clock_rate)
        length_str = DaletAtoms.format_duration(length_sec)

        rel_time = DaletAtoms.parse_timestamp_relative(play.get("ended_at") or play.get("created_at") or "")
        country_code = user_data.get("country", {}).get("code", "").upper() if user_data else ""
        flag_icon = _get_country_flag(country_code)
        flag_md = f"{flag_icon} " if flag_icon else ""

        # Indicador de estado y porcentaje de progreso si falló el mapa
        passed = play.get("passed", True)
        is_failed = (passed is False) or (rank == "F")
        if is_failed:
            rank = "F"
            total_objects = (
                (beatmap.get("count_circles", 0) or 0)
                + (beatmap.get("count_sliders", 0) or 0)
                + (beatmap.get("count_spinners", 0) or 0)
            )
            total_hits = (c300 or 0) + (c100 or 0) + (c50 or 0) + (miss or 0)
            if total_objects > 0:
                completion_pct = min(100.0, (total_hits / total_objects) * 100.0)
                rank_badge = DaletAtoms.get_grade_emoji(rank, suffix=f"{completion_pct:.1f}%")
            else:
                fail_txt = t("osu.failed", lang)
                rank_badge = DaletAtoms.get_grade_emoji(rank, suffix=fail_txt)
        else:
            rank_badge = DaletAtoms.get_grade_emoji(rank)

        filter_clean = (filter_by or "last").lower().strip()
        if filter_clean == "best":
            author_key = "osu.recent_best_author"
        elif filter_clean == "pass":
            author_key = "osu.recent_pass_author"
        else:
            author_key = "osu.recent_author"

        author_text = t(author_key, lang, username=username, mode=_mode_title(mode))
        if mods_filter and str(mods_filter).strip():
            clean_mod_tag = str(mods_filter).upper().replace("+", "").strip()
            author_text += f" · +{clean_mod_tag}"

        recent_idx = play.get("_recent_index")
        has_active_filter = (filter_clean != "last") or bool(mods_filter and str(mods_filter).strip())
        try_segment = ""
        if recent_idx and (int(recent_idx) > 1 or has_active_filter):
            try_word = "Intento" if (lang or "en").lower().startswith("es") else "Try"
            try_label = f"{try_word} #{int(recent_idx)}"
            author_text += f" · {try_label}"
            try_segment = f" · {try_label}"

        embed = discord.Embed(color=DaletAtoms.get_grade_color(rank))
        embed.set_author(
            name=author_text,
            icon_url=user_data.get("avatar_url") if user_data else None,
            url=_profile_url(user_data, mode=mode, fallback_username=username) if user_data else None,
        )

        # Diseño limpio mobile-first sin exceso de cajitas grises
        mode_emoji = DaletAtoms.get_mode_emoji(mode)
        mode_prefix = f"{mode_emoji} " if mode_emoji else ""
        line_map = (
            f"{flag_md}{mode_prefix}**[{artist} - {title} [{version}]]({map_url})** **{mods}** · **{stars:.2f}★**"
        )
        line_score = f"{rank_badge} · {pp_str} · **{acc}**{try_segment}"
        line_hits = f"{combo_str} · {hits_str} · {score} · {rel_time}"
        line_meta = f"{length_str} · {bpm:.0f} BPM · AR {ar} · OD {od} · CS {cs} · HP {hp}"
        embed.description = f"{line_map}\n\n{line_score}\n{line_hits}\n\n{line_meta}"

        # Thumbnail con la portada del mapa
        covers = beatmapset.get("covers", {})
        thumb_url = covers.get("list") or covers.get("cover") or covers.get("card")
        if thumb_url:
            embed.set_thumbnail(url=thumb_url)

        srv_name = _server_title(play.get("_server") or (user_data.get("_server") if user_data else "bancho"))
        DaletMolecules.add_standard_footer(embed, context_text=srv_name)
        return embed

    @staticmethod
    def build_top_card(
        username_or_user,
        mode_or_scores="osu",
        plays: list = None,
        user_data: dict = None,
        mode: str = "osu",
        lang: str = "en",
        sort_by: str = "pp",
        mods_filter: str | None = None,
    ) -> discord.Embed:
        """Construye un Embed estructurado con los Top Plays del usuario con la identidad visual de Dalet."""
        if isinstance(username_or_user, dict):
            # Formato: build_top_card(user, best, mode="osu", lang="en")
            actual_user = username_or_user
            actual_scores = mode_or_scores if isinstance(mode_or_scores, list) else (plays or [])
            actual_mode = mode if isinstance(mode, str) else "osu"
            actual_lang = lang
            username = actual_user.get("username", "Jugador")
        else:
            # Formato: build_top_card(username, mode, best, user_data=user, lang="en")
            username = str(username_or_user)
            actual_mode = str(mode_or_scores) if isinstance(mode_or_scores, str) else mode
            actual_scores = plays if isinstance(plays, list) else []
            actual_user = user_data or {}
            actual_lang = lang

        stats = actual_user.get("statistics", {})

        pp_real = stats.get("pp", 0) or 0
        rank = stats.get("global_rank", 0) or 0
        unranked_txt = t("osu.unranked", actual_lang)
        rank_str = f"#{rank:,}" if rank else unranked_txt

        country = actual_user.get("country_code") or actual_user.get("country", {}).get("code", "")
        flag = _get_country_flag(country)
        avatar_url = actual_user.get("avatar_url", "")
        acc_global = stats.get("hit_accuracy", 0.0) or 0.0

        # Weighted PP estimado con decaimiento oficial del 0.95 (ordenado por PP descendente)
        scores_by_pp = sorted(actual_scores, key=lambda s: float(s.get("pp") or 0.0), reverse=True)
        raw_weighted = sum(float(s.get("pp") or 0.0) * (0.95**i) for i, s in enumerate(scores_by_pp))
        play_count_val = int(stats.get("play_count", 0) or 0)
        # Bonus PP de Bancho por cantidad de jugadas (máximo ~416.6667pp)
        bonus_pp = 416.6667 * (1.0 - (0.9994 ** min(play_count_val, 25000))) if play_count_val > 0 else 0.0
        weighted_pp = raw_weighted + bonus_pp if (not mods_filter and len(actual_scores) >= 50) else raw_weighted

        title_str = f"✦ Top Plays ({_mode_title(actual_mode)}) — {username}"
        if flag:
            title_str += f" {flag}"

        embed = discord.Embed(
            title=title_str,
            url=_profile_url(actual_user, mode=actual_mode, fallback_username=username),
            color=DaletAtoms.COLOR_PRIMARY,
        )
        if avatar_url:
            embed.set_thumbnail(url=avatar_url)

        lbl_raw_pp = t("osu.raw_pp", actual_lang)
        lbl_weighted_pp = t("osu.weighted_pp", actual_lang) if not mods_filter else "PP Sum (+Mods)"
        lbl_analyzed = t("osu.plays_analyzed", actual_lang)
        lbl_acc = t("osu.accuracy", actual_lang)

        mode_emoji = DaletAtoms.get_mode_emoji(actual_mode)
        mode_prefix = f"{mode_emoji} " if mode_emoji else ""
        desc_lines = [
            f"{mode_prefix}**{lbl_raw_pp}**: {pp_real:,.0f}pp · **{lbl_weighted_pp}**: {weighted_pp:,.0f}pp · **Rank**: {rank_str}",
            f"**{lbl_analyzed}**: {len(actual_scores)} · **{lbl_acc}**: {acc_global:.2f}%",
        ]
        embed.description = "\n".join(desc_lines)

        top_plays = actual_scores[:5]
        play_lines = []
        for i, s in enumerate(top_plays, 1):
            bm = s.get("beatmap", {})
            bms = s.get("beatmapset", {})
            acc = _format_acc(s.get("accuracy", 0.0))
            mods_str = _format_mods(s.get("mods", []))
            grade = s.get("rank", "?").upper()
            badge = DaletAtoms.get_grade_emoji(grade)
            title = bms.get("title", "Desconocido")
            ver = bm.get("version", "Normal")
            sr = (
                s.get("official_sr")
                or s.get("beatmap_attributes", {}).get("star_rating")
                or _calc_effective_sr(bm, s.get("mods", []), mode=actual_mode)
            )
            bm_id = bm.get("id", 0)
            max_c = s.get("max_combo", 0)
            bm_max = bm.get("max_combo") or ""
            combo_str = f"{max_c}x/{bm_max}x" if bm_max else f"{max_c}x"
            misses = s.get("statistics", {}).get("count_miss", 0) or 0
            miss_str = f"{misses}m" if misses > 0 else "FC"

            pp_disp = _format_play_pp(s, lang=lang, compact=True) or f"**{float(s.get('pp') or 0.0):.1f}pp**"

            if len(title) > 28:
                title = title[:26] + ".."
            if len(ver) > 18:
                ver = ver[:16] + ".."

            map_link = f"https://osu.ppy.sh/b/{bm_id}" if bm_id else "https://osu.ppy.sh"
            orig_rank = s.get("_top_rank", i)
            rel_time = DaletAtoms.parse_timestamp_relative(s.get("ended_at") or s.get("created_at") or "")
            time_suffix = f" · {rel_time}" if rel_time else ""

            header = f"**#{orig_rank}** [{title} [{ver}]]({map_link}) **{mods_str}** · {sr:.2f}★"
            stats_line = f"└ {badge} · {pp_disp} · **{acc}** · {combo_str} ({miss_str}){time_suffix}"
            play_lines.append(f"{header}\n{stats_line}")

        if play_lines:
            sort_clean = (sort_by or "pp").lower().strip()
            if sort_clean in ("recent", "rb", "recent_best", "date"):
                header_key = "osu.top_recent_header"
            elif sort_clean in ("acc", "accuracy"):
                header_key = "osu.top_acc_header"
            else:
                header_key = "osu.top_header"

            header_label = t(header_key, actual_lang, count=len(top_plays))
            if mods_filter and str(mods_filter).strip():
                clean_mod_tag = str(mods_filter).upper().replace("+", "").strip()
                header_label += f" · +{clean_mod_tag}"

            # Dividir dinámicamente en fields <= 980 chars para respetar el límite de 1024 de Discord
            chunks = []
            current_chunk = []
            current_len = 0
            for pl in play_lines:
                added_len = len(pl) + (2 if current_chunk else 0)
                if current_chunk and (current_len + added_len > 980):
                    chunks.append("\n\n".join(current_chunk))
                    current_chunk = [pl]
                    current_len = len(pl)
                else:
                    current_chunk.append(pl)
                    current_len += added_len
            if current_chunk:
                chunks.append("\n\n".join(current_chunk))

            for idx_c, chunk_val in enumerate(chunks):
                embed.add_field(
                    name=f"{DaletAtoms.GLYPH_STAR} {header_label}" if idx_c == 0 else "\u200b",
                    value=chunk_val[:1024],
                    inline=False,
                )

        srv_name = _server_title(actual_user.get("_server") if isinstance(actual_user, dict) else "bancho")
        DaletMolecules.add_standard_footer(embed, context_text=srv_name)
        return embed

    @staticmethod
    def build_firsts_card(
        username: str, firsts: list, user_data: dict = None, mode: str = "osu", lang: str = "en"
    ) -> discord.Embed:
        """Construye una tarjeta elegante con los récords #1 globales del jugador sin emojis."""
        avatar_url = user_data.get("avatar_url") if user_data else None
        country = (
            (user_data.get("country", {}).get("code", "") or user_data.get("country_code", "")) if user_data else ""
        )
        flag = _get_country_flag(country, plain=True)
        srv_key = user_data.get("_server", "bancho") if user_data else "bancho"
        srv_label = _server_title(srv_key)

        title_str = f"✦ {t('osu.firsts_title', lang, username=username, mode=_mode_title(mode))}"
        if flag:
            title_str += f" {flag}"

        embed = discord.Embed(
            title=title_str,
            url=_profile_url(user_data, mode=mode, fallback_username=username),
            color=DaletAtoms.COLOR_PRIMARY,
        )
        if avatar_url:
            embed.set_thumbnail(url=avatar_url)

        play_lines = []
        for i, s in enumerate(firsts[:10], 1):
            bm = s.get("beatmap", {}) or {}
            bms = s.get("beatmapset", {}) or {}
            acc = _format_acc(s.get("accuracy", 0.0))
            mods_str = _format_mods(s.get("mods", []))
            grade = str(s.get("rank", "?")).upper()
            badge = DaletAtoms.get_grade_emoji(grade)
            title = bms.get("title", "Desconocido")
            ver = bm.get("version", "Normal")
            sr = (
                s.get("official_sr")
                or s.get("beatmap_attributes", {}).get("star_rating")
                or _calc_effective_sr(bm, s.get("mods", []), mode=mode)
            )
            bm_id = bm.get("id", 0)
            map_link = f"https://osu.ppy.sh/b/{bm_id}" if bm_id else "https://osu.ppy.sh"

            max_c = s.get("max_combo", 0) or 0
            bm_max = bm.get("max_combo") or ""
            combo_str = f"{max_c}x/{bm_max}x" if bm_max else f"{max_c}x"

            if len(title) > 26:
                title = title[:24] + ".."
            if len(ver) > 16:
                ver = ver[:14] + ".."

            pp_disp = _format_play_pp(s, lang=lang, compact=True, decimals=0)
            if not pp_disp:
                score_str = OsuScoreFilters._extract_score(s)
                pp_disp = f"{score_str}"

            header = f"**#{i}** {badge} **[{title} [{ver}]]({map_link})**"
            stats_line = f"└─ {pp_disp} │ {acc} │ {combo_str} │ **{mods_str}** │ {sr:.2f}★"
            play_lines.append(f"{header}\n{stats_line}")

        embed.description = "\n\n".join(play_lines)
        DaletMolecules.add_standard_footer(
            embed,
            context_text=f"Total: {len(firsts)} #1s {DaletAtoms.GLYPH_PIPE} osu! {_mode_title(mode)} {DaletAtoms.GLYPH_PIPE} {srv_label}",
        )
        return embed
