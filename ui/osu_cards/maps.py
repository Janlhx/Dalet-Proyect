"""Tarjetas de beatmap, compare en mapa y recomendaciones (Spec-034 fase 2: OsuPresenter partido en mixins)."""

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
    _mode_title,
    _profile_url,
    _server_title,
)
from ui.osu_cards.filters import OsuScoreFilters


class OsuMapCards:
    @staticmethod
    def build_map_card(
        beatmap_data: dict,
        pp_table: dict | None = None,
        mode: str = "osu",
        mods: list | None = None,
        lang: str = "en",
    ) -> discord.Embed:
        """Construye una ficha técnica completa de beatmap con simulación PP (95/98/99/100%)."""
        bm = beatmap_data or {}
        bms = bm.get("beatmapset") or {}
        sim = pp_table or {}

        bm_id = bm.get("id", 0)
        set_id = bms.get("id") or bm.get("beatmapset_id") or 0
        title = bms.get("title") or bm.get("title") or "Desconocido"
        artist = bms.get("artist") or bm.get("artist") or ""
        version = bm.get("version") or "Normal"
        mapper = bms.get("creator") or "Desconocido"
        status = str(bm.get("status") or bms.get("status") or "unknown").capitalize()
        map_url = f"https://osu.ppy.sh/b/{bm_id}" if bm_id else "https://osu.ppy.sh"

        mods_clean = mods or []
        mods_str = _format_mods(mods_clean)
        clock_rate = float(sim.get("clock_rate") or 1.0)
        if clock_rate == 1.0:
            mods_up = [str(m).upper() for m in mods_clean]
            if any(m in ("DT", "NC") for m in mods_up):
                clock_rate = 1.5
            elif any(m in ("HT", "DC") for m in mods_up):
                clock_rate = 0.75

        stars = float(sim.get("stars") or bm.get("difficulty_rating") or _calc_effective_sr(bm, mods_clean, mode=mode))
        ar = _format_stat_num(sim.get("ar") if sim.get("ar") is not None else bm.get("ar", 0.0))
        od = _format_stat_num(sim.get("od") if sim.get("od") is not None else bm.get("accuracy", 0.0))
        hp = _format_stat_num(sim.get("hp") if sim.get("hp") is not None else bm.get("drain", 0.0))
        cs = _format_stat_num(sim.get("cs") if sim.get("cs") is not None else bm.get("cs", 0.0))

        base_bpm = float(bm.get("bpm") or sim.get("bpm") or 0.0)
        eff_bpm = base_bpm * clock_rate
        raw_len = int(bm.get("total_length") or bm.get("hit_length") or 0)
        eff_len = int(raw_len / clock_rate) if (raw_len and clock_rate > 0) else raw_len
        length_str = DaletAtoms.format_duration(eff_len)

        max_combo = int(sim.get("max_combo") or bm.get("max_combo") or 0)
        n_circles = int(sim.get("n_circles") if sim.get("n_circles") is not None else (bm.get("count_circles") or 0))
        n_sliders = int(sim.get("n_sliders") if sim.get("n_sliders") is not None else (bm.get("count_sliders") or 0))
        n_spinners = int(
            sim.get("n_spinners") if sim.get("n_spinners") is not None else (bm.get("count_spinners") or 0)
        )

        header_title = f"{artist} - {title} [{version}]" if artist else f"{title} [{version}]"
        embed = discord.Embed(
            title=f"✦ {header_title}",
            url=map_url,
            color=DaletAtoms.COLOR_PRIMARY,
        )
        mode_emoji = DaletAtoms.get_mode_emoji(mode)
        mode_txt = f"{mode_emoji} {_mode_title(mode)}" if mode_emoji else _mode_title(mode)
        embed.description = (
            f"**{mods_str}** · **{stars:.2f}★** · {status} · {mode_txt}\n**{t('osu.map_mapper', lang)}**: {mapper}"
        )

        combo_txt = f"{max_combo:,}x" if max_combo > 0 else "N/A"
        embed.add_field(
            name=f"{DaletAtoms.GLYPH_AIM} {t('osu.map_difficulty', lang)}",
            value=(
                f"{length_str} · {eff_bpm:.0f} BPM · Max Combo **{combo_txt}**\n"
                f"AR {ar} · OD {od} · HP {hp} · CS {cs}\n"
                f"○ {n_circles} · ◐ {n_sliders} · ◎ {n_spinners}"
            ),
            inline=False,
        )

        pp_dict = sim.get("pp") or {}
        if pp_dict:
            pp_95 = pp_dict.get(95, 0.0)
            pp_98 = pp_dict.get(98, 0.0)
            pp_99 = pp_dict.get(99, 0.0)
            pp_100 = pp_dict.get(100, 0.0)
            pp_val_txt = (
                f"95% **{pp_95:.0f}pp** · 98% **{pp_98:.0f}pp** · 99% **{pp_99:.0f}pp** · SS **{pp_100:.0f}pp**"
            )
            embed.add_field(
                name=f"{DaletAtoms.GLYPH_ACCURACY} {t('osu.map_pp_table', lang)}",
                value=pp_val_txt,
                inline=False,
            )

        covers = bms.get("covers", {})
        cover_url = covers.get("cover") or covers.get("card") or covers.get("list")
        if cover_url:
            embed.set_image(url=cover_url)

        DaletMolecules.add_standard_footer(
            embed,
            context_text=f"Map ID: {bm_id} {DaletAtoms.GLYPH_PIPE} Set: {set_id}" if set_id else f"Map ID: {bm_id}",
        )
        return embed

    @staticmethod
    def build_map_compare_card(
        user_data: dict,
        beatmap_data: dict,
        scores: list,
        mode: str = "osu",
        mods_filter: str | None = None,
        total_unfiltered: int = 0,
        lang: str = "en",
    ) -> discord.Embed:
        """Construye la tarjeta clásica >c / d.c con todas las mejores jugadas del jugador en ese mapa."""
        u = user_data or {}
        bm = beatmap_data or {}
        bms = bm.get("beatmapset") or {}

        username = u.get("username", "Jugador")
        bm_id = int(bm.get("id") or 0)
        title = bms.get("title") or bm.get("title") or "Desconocido"
        artist = bms.get("artist") or bm.get("artist") or ""
        version = bm.get("version") or "Normal"
        map_url = f"https://osu.ppy.sh/b/{bm_id}" if bm_id else "https://osu.ppy.sh"

        base_sr = float(bm.get("difficulty_rating") or 0.0)
        base_bpm = float(bm.get("bpm") or 0.0)
        raw_len = int(bm.get("total_length") or bm.get("hit_length") or 0)
        length_str = DaletAtoms.format_duration(raw_len)

        author_title = t("osu.map_compare_author", lang, username=username, mode=_mode_title(mode))
        if mods_filter and str(mods_filter).strip():
            clean_mod = str(mods_filter).upper().replace("+", "").strip()
            author_title += f" · +{clean_mod}"

        top_grade = str(scores[0].get("rank", "?")).upper() if scores else "?"
        embed_color = DaletAtoms.get_grade_color(top_grade) if scores else DaletAtoms.COLOR_PRIMARY
        embed = discord.Embed(color=embed_color)
        embed.set_author(
            name=author_title,
            icon_url=u.get("avatar_url"),
            url=_profile_url(u, mode=mode, fallback_username=username),
        )

        mode_emoji = DaletAtoms.get_mode_emoji(mode)
        header_line = (
            f"**[{artist} - {title} [{version}]]({map_url})**" if artist else f"**[{title} [{version}]]({map_url})**"
        )
        meta_prefix = f"{mode_emoji} · " if mode_emoji else ""
        meta_line = f"{meta_prefix}{base_sr:.2f}★ · {base_bpm:.0f} BPM · {length_str}"

        if not scores:
            if mods_filter and total_unfiltered > 0:
                empty_msg = t(
                    "osu.map_compare_none_filtered",
                    lang,
                    username=username,
                    mods=str(mods_filter).upper().replace("+", "").strip(),
                )
            else:
                empty_msg = t("osu.map_compare_none", lang, username=username)
            embed.description = f"{header_line}\n{meta_line}\n\n{DaletAtoms.GLYPH_POINTER} {empty_msg}"
        else:
            lines = []
            for idx, s in enumerate(scores[:6], 1):
                grade = str(s.get("rank", "?")).upper()
                badge = DaletAtoms.get_grade_emoji(grade)
                pp_disp = _format_play_pp(s, lang=lang, compact=True, decimals=2) or f"**{t('osu.no_pp', lang)}**"
                acc = _format_acc(s.get("accuracy", 0.0))
                mods_str = _format_mods(s.get("mods", []))
                sr = (
                    s.get("official_sr")
                    or (s.get("beatmap_attributes") or {}).get("star_rating")
                    or _calc_effective_sr(bm, s.get("mods", []), mode=mode)
                )

                stats = s.get("statistics") or {}
                c300 = int(stats.get("count_300") or 0)
                c100 = int(stats.get("count_100") or 0)
                c50 = int(stats.get("count_50") or 0)
                misses = int(stats.get("count_miss") or 0)

                max_c = int(s.get("max_combo") or 0)
                bm_max = (s.get("beatmap") or {}).get("max_combo") or bm.get("max_combo") or ""
                combo_str = f"{max_c:,}x/{int(bm_max):,}x" if bm_max else f"{max_c:,}x"
                miss_str = f"{misses}m" if misses > 0 else "FC"
                score_str = OsuScoreFilters._extract_score(s)

                rel_time = DaletAtoms.parse_timestamp_relative(s.get("ended_at") or s.get("created_at") or "")
                time_part = f" · {rel_time}" if rel_time else ""

                row1 = f"**#{idx}** {badge} · {pp_disp} · **{acc}** · **{mods_str}** · {sr:.2f}★"
                row2 = f"└ {combo_str} ({miss_str}) · [{c300}/{c100}/{c50}/{misses}] · {score_str}{time_part}"
                lines.append(f"{row1}\n{row2}")

            embed.description = f"{header_line}\n{meta_line}\n\n" + "\n\n".join(lines)

        covers = bms.get("covers", {})
        thumb_url = covers.get("list") or covers.get("cover") or covers.get("card")
        if thumb_url:
            embed.set_thumbnail(url=thumb_url)

        srv_label = _server_title((u.get("_server") or "bancho"))
        DaletMolecules.add_standard_footer(
            embed,
            context_text=f"{srv_label} {DaletAtoms.GLYPH_PIPE} Map ID: {bm_id} {DaletAtoms.GLYPH_PIPE} d.m",
        )
        return embed

    @staticmethod
    def build_recommend_card(rec_data: dict, lang: str = "en") -> discord.Embed:
        """Construye una tarjeta limpia con beatmaps recomendados adaptados a las skills del usuario."""
        vibe = str(rec_data.get("vibe") or "farm").upper()
        mode = str(rec_data.get("mode") or "osu").lower()
        mods = rec_data.get("mods") or []
        mods_disp = _format_mods(mods) if mods else "+NM"
        sr_min, sr_max = rec_data.get("target_sr") or (0.0, 0.0)
        prof = rec_data.get("profile_summary") or {}
        recs = rec_data.get("recommendations") or []

        mode_emoji = DaletAtoms.get_mode_emoji(mode)
        mode_prefix = f"{mode_emoji} " if mode_emoji else ""
        target_name = prof.get("username")
        title_txt = (
            f"✦ Recomendaciones ({vibe}) — {target_name}"
            if (lang == "es" and target_name)
            else (
                f"✦ Recommendations ({vibe}) — {target_name}"
                if target_name
                else (f"✦ Mapas Recomendados ({vibe})" if lang == "es" else f"✦ Recommended Maps ({vibe})")
            )
        )

        meta_parts = [f"{mode_prefix}**{_mode_title(mode)}**", f"**{mods_disp}**", f"{sr_min:.2f}★–{sr_max:.2f}★"]
        if prof.get("weakest"):
            lbl_focus = "Enfoque" if lang == "es" else "Focus"
            meta_parts.append(f"{lbl_focus}: {prof['weakest']}")

        lines = [" · ".join(meta_parts)]
        if not recs:
            empty_txt = (
                "No encontré mapas nuevos en ese rango; prueba otro estilo o quita mods."
                if lang == "es"
                else "No fresh maps found in that range; try another style or mods."
            )
            lines.append(f"\n{DaletAtoms.GLYPH_POINTER} {empty_txt}")
        else:
            lines.append("")
            for idx, r in enumerate(recs, 1):
                title = str(r.get("title") or "Unknown")
                artist = str(r.get("artist") or "")
                ver = str(r.get("version") or "Normal")
                if len(title) > 28:
                    title = title[:26] + ".."
                if len(ver) > 18:
                    ver = ver[:16] + ".."
                label = f"{artist} - {title} [{ver}]" if artist else f"{title} [{ver}]"
                url = r.get("url") or "https://osu.ppy.sh"
                sr = float(r.get("stars") or 0.0)
                bpm = int(round(float(r.get("bpm") or 0.0)))
                dur = DaletAtoms.format_duration(int(r.get("length") or 0))
                year_str = f" · {r['ranked_year']}" if r.get("ranked_year") else ""

                pp_bits = []
                if r.get("pp_98"):
                    pp_bits.append(f"98%: **{int(r['pp_98'])}pp**")
                if r.get("pp_99"):
                    pp_bits.append(f"99%: **{int(r['pp_99'])}pp**")
                pp_str = " · ".join(pp_bits) if pp_bits else f"AR {r.get('ar', 0)} · CS {r.get('cs', 0)}"

                lines.append(f"**#{idx}** [{label}]({url}) · **{sr:.2f}★**\n└ {bpm} BPM · {dur}{year_str} · {pp_str}")

        embed = discord.Embed(
            title=title_txt,
            description="\n".join(lines),
            color=DaletAtoms.COLOR_PRIMARY,
        )
        DaletMolecules.add_standard_footer(embed, context_text="osu! API v2 + rosu-pp │ d.rec")
        return embed
