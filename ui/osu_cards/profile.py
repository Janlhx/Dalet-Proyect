"""Tarjetas de perfil y skills (Spec-034 fase 2: OsuPresenter partido en mixins)."""

import discord

from handlers.modules.dalet_osuanalyzer import OsuAnalyzer
from ui.atoms import DaletAtoms
from ui.locales import t
from ui.molecules import DaletMolecules
from ui.osu_cards.common import _get_country_flag, _mode_title, _profile_url, _server_title


class OsuProfileCards:
    @staticmethod
    def build_profile_card(user_data: dict, mode: str = "osu", lang: str = "en") -> discord.Embed:
        """Construye la tarjeta de perfil osu! limpia, enriquecida y fiel a la API v2 y servidores privados."""
        username = user_data.get("username", "Desconocido")
        user_id = user_data.get("id", 0)
        stats = user_data.get("statistics", {}) or {}
        country = user_data.get("country", {}) or {}
        country_code = country.get("code") or user_data.get("country_code", "")
        srv_key = user_data.get("_server", "bancho")
        srv_label = _server_title(srv_key)

        rank_val = stats.get("global_rank") or 9999999
        color = DaletAtoms.get_rank_color(rank_val)
        flag = _get_country_flag(country_code, plain=True)
        flag_prefix = f"{flag} " if flag else ""

        embed = discord.Embed(
            description=f"{flag_prefix}**{username}** · {_mode_title(mode)}" if flag_prefix else None, color=color
        )
        embed.set_author(
            name=t("osu.profile_author", lang, username=username, mode=_mode_title(mode)),
            icon_url=user_data.get("avatar_url"),
            url=_profile_url(user_data, mode=mode, fallback_username=username),
        )

        if user_data.get("avatar_url"):
            embed.set_thumbnail(url=user_data["avatar_url"])
        if user_data.get("cover_url"):
            embed.set_image(url=user_data["cover_url"])

        # Sección 1: Ranking & Performance (incluye Peak Rank)
        pp = stats.get("pp", 0.0) or 0.0
        global_rank = stats.get("global_rank", 0)
        country_rank = stats.get("country_rank", 0)
        unranked_txt = t("osu.unranked", lang)
        gr_str = f"#{global_rank:,}" if global_rank else unranked_txt
        cr_str = f"#{country_rank:,}" if country_rank else unranked_txt

        rank_highest = user_data.get("rank_highest", {}) or {}
        peak_rank_val = rank_highest.get("rank")
        peak_str = f"#{peak_rank_val:,}" if peak_rank_val else gr_str
        peak_rel = DaletAtoms.parse_timestamp_relative(rank_highest.get("updated_at", ""))
        peak_disp = f"{peak_str} ({peak_rel})" if peak_rel else peak_str

        perf_lines = [
            f"{DaletAtoms.GLYPH_POINTER} **PP**: {pp:,.2f}pp │ **Peak**: {peak_disp}",
            f"{DaletAtoms.GLYPH_POINTER} **{t('osu.global_rank', lang)}**: {gr_str} │ **{t('osu.country_rank', lang, code=country_code or '??')}**: {cr_str}",
        ]
        mode_emoji = DaletAtoms.get_mode_emoji(mode)
        perf_glyph = mode_emoji or DaletAtoms.GLYPH_POINTER
        embed.add_field(name=f"{perf_glyph} {t('osu.performance', lang)}", value="\n".join(perf_lines), inline=False)

        # Sección 2: Actividad (sin cajitas grises de backticks, estilo limpio tipo owo)
        accuracy = stats.get("hit_accuracy", 0.0) or 0.0
        level_data = stats.get("level", {}) or {}
        level = level_data.get("current", 0)
        progress = level_data.get("progress", 0)
        bar = DaletMolecules.create_progress_bar(progress, length=8)

        play_count = stats.get("play_count", 0) or 0
        play_time_sec = stats.get("play_time", 0) or 0
        play_time_hours = play_time_sec // 3600
        play_time_days = play_time_sec / 86400.0
        time_disp = (
            f"{play_time_hours:,}h ({play_time_days:.0f}d)" if play_time_hours >= 24 else f"{play_time_hours:,}h"
        )
        total_hits = stats.get("total_hits", 0) or 0
        hits_per_play = (total_hits / play_count) if play_count > 0 and total_hits > 0 else 0.0
        pp_per_hour = (pp / (play_time_sec / 3600.0)) if play_time_sec >= 3600 and pp > 0 else 0.0
        max_combo = stats.get("maximum_combo", 0) or 0
        ranked_score = stats.get("ranked_score", 0) or 0
        replays_watched = stats.get("replays_watched_by_others", 0) or 0
        medals_count = len(user_data.get("user_achievements") or [])
        followers = user_data.get("follower_count", 0) or 0

        lbl_time = "Tiempo" if lang == "es" else "Time"
        act_lines = [
            f"{DaletAtoms.GLYPH_POINTER} **{t('osu.level', lang)}**: {level} ({progress}%) {bar}",
            f"{DaletAtoms.GLYPH_POINTER} **{t('osu.plays', lang)}**: {play_count:,} │ **{lbl_time}**: {time_disp}",
        ]
        if hits_per_play > 0:
            act_lines.append(
                f"{DaletAtoms.GLYPH_POINTER} **{t('osu.accuracy', lang)}**: {accuracy:.2f}% │ **Hits/Play**: {hits_per_play:.0f}"
            )
        else:
            act_lines.append(f"{DaletAtoms.GLYPH_POINTER} **{t('osu.accuracy', lang)}**: {accuracy:.2f}%")

        embed.add_field(
            name=f"{DaletAtoms.GLYPH_SPEED} {t('osu.activity', lang)}", value="\n".join(act_lines), inline=False
        )

        # Sección 3: Puntuación & Logros
        score_lines = [
            f"{DaletAtoms.GLYPH_POINTER} **Combo**: {max_combo:,}x │ **Score**: {ranked_score:,}",
        ]
        milestone_bits = []
        if pp_per_hour > 0:
            milestone_bits.append(f"**PP/h**: {pp_per_hour:.1f}")
        if replays_watched > 0:
            milestone_bits.append(f"**Replays**: {replays_watched:,}")
        if medals_count > 0:
            lbl_medals = "Medallas" if lang == "es" else "Medals"
            milestone_bits.append(f"**{lbl_medals}**: {medals_count}")
        elif followers > 0:
            lbl_fol = "Seguidores" if lang == "es" else "Followers"
            milestone_bits.append(f"**{lbl_fol}**: {followers:,}")
        if milestone_bits:
            score_lines.append(f"{DaletAtoms.GLYPH_POINTER} " + " │ ".join(milestone_bits))

        lbl_scores_col = "Puntuación & Logros" if lang == "es" else "Scores & Milestones"
        embed.add_field(name=f"{DaletAtoms.GLYPH_STAR} {lbl_scores_col}", value="\n".join(score_lines), inline=False)

        # Sección 4: Desglose de Récords
        grades = stats.get("grade_counts", {}) or {}
        ssh, ss = grades.get("ssh", 0) or 0, grades.get("ss", 0) or 0
        sh, s = grades.get("sh", 0) or 0, grades.get("s", 0) or 0
        a = grades.get("a", 0) or 0

        if ssh > 0 or sh > 0:
            grade_parts = [
                f"{DaletAtoms.get_grade_emoji('XH')} **{ssh:,}**",
                f"{DaletAtoms.get_grade_emoji('X')} **{ss:,}**",
                f"{DaletAtoms.get_grade_emoji('SH')} **{sh:,}**",
                f"{DaletAtoms.get_grade_emoji('S')} **{s:,}**",
                f"{DaletAtoms.get_grade_emoji('A')} **{a:,}**",
            ]
        else:
            grade_parts = [
                f"{DaletAtoms.get_grade_emoji('X')} **{ss:,}**",
                f"{DaletAtoms.get_grade_emoji('S')} **{s:,}**",
                f"{DaletAtoms.get_grade_emoji('A')} **{a:,}**",
            ]

        embed.add_field(
            name=f"{DaletAtoms.GLYPH_STAR} {t('osu.grade_history', lang)}", value=" │ ".join(grade_parts), inline=False
        )

        DaletMolecules.add_standard_footer(embed, context_text=f"ID: {user_id} {DaletAtoms.GLYPH_PIPE} {srv_label}")
        return embed

    @staticmethod
    def build_skills_card(
        user_data: dict,
        skills_data: dict,
        roast_text: str = None,
        mode: str = "osu",
        lang: str = "en",
        mods_filter: str | None = None,
    ) -> discord.Embed:
        """Construye una tarjeta visual y detallada del desglose de habilidades (Skill Breakdown)."""
        username = user_data.get("username", "Jugador")
        user_id = user_data.get("id", 0)
        stats = user_data.get("statistics", {})
        srv_key = user_data.get("_server", "bancho")
        srv_label = _server_title(srv_key)

        pp = stats.get("pp", 0) or 0
        rank = stats.get("global_rank", 0) or 0
        unranked_txt = t("osu.unranked", lang)
        rank_str = f"#{rank:,}" if rank else unranked_txt
        country = user_data.get("country_code") or user_data.get("country", {}).get("code", "")
        flag = _get_country_flag(country, plain=True)
        avatar_url = user_data.get("avatar_url", "")

        dominant = skills_data.get("dominant_skill", "N/A")
        weakest = skills_data.get("weakest_skill", "N/A")

        mod_tag = ""
        if mods_filter and str(mods_filter).strip():
            clean_mod = str(mods_filter).upper().replace("+", "").strip()
            mod_tag = f" · +{clean_mod}"

        embed = discord.Embed(
            title=f"✦ Skill Breakdown ({_mode_title(mode)}{mod_tag}) — {username} {flag}".strip(),
            url=_profile_url(user_data, mode=mode, fallback_username=username),
            color=DaletAtoms.COLOR_PRIMARY,
        )
        if avatar_url:
            embed.set_thumbnail(url=avatar_url)

        lbl_overall = t("osu.skills_overall", lang)
        lbl_strength = t("osu.skills_strength", lang)
        lbl_weakness = t("osu.skills_weakness", lang)

        ov_pts = skills_data.get("overall_skill_points", 0.0)
        ov_glyph, ov_tier = OsuAnalyzer.get_tier_info(ov_pts, lang=lang)

        dom_info = skills_data.get(dominant, {})
        dom_pts = dom_info.get("points", 0.0)
        weak_info = skills_data.get(weakest, {})
        weak_pts = weak_info.get("points", 0.0)

        mode_emoji = DaletAtoms.get_mode_emoji(mode)
        ov_prefix = mode_emoji or DaletAtoms.GLYPH_POINTER
        desc_lines = [
            f"{ov_prefix} **{lbl_overall}**: `{ov_pts:.1f} pts` {ov_glyph} `[{ov_tier}]` │ **PP**: `{pp:,.0f}` │ **Rank**: `{rank_str}`",
            f"{DaletAtoms.GLYPH_POINTER} **{lbl_strength}**: `{dominant}` (`{dom_pts:.1f} pts`) │ **{lbl_weakness}**: `{weakest}` (`{weak_pts:.1f} pts`)",
            "`──────────────────────────────────────────`",
        ]
        embed.description = "\n".join(desc_lines)

        skill_icons = {
            "Aim": DaletAtoms.GLYPH_AIM,
            "Speed": DaletAtoms.GLYPH_SPEED,
            "Accuracy": DaletAtoms.GLYPH_ACCURACY,
            "Stamina": DaletAtoms.GLYPH_STAMINA,
            "Reading": DaletAtoms.GLYPH_READING,
            "Patterning": DaletAtoms.GLYPH_PATTERNING,
            "Agility": DaletAtoms.GLYPH_AGILITY,
            "Precision": DaletAtoms.GLYPH_PRECISION,
            "Chordjack": DaletAtoms.GLYPH_CHORDJACK,
            "LN": DaletAtoms.GLYPH_LN,
            "Stream": DaletAtoms.GLYPH_STREAM,
            "Tech": DaletAtoms.GLYPH_TECH,
        }

        active_skills = OsuAnalyzer.get_mode_skills(mode)
        skill_metadata = [(sk, skill_icons.get(sk, "✦")) for sk in active_skills]

        any_estimate = False
        for sk_name, icon in skill_metadata:
            sk_info = skills_data.get(sk_name, {})
            pts = float(sk_info.get("points", 0.0) or 0.0)
            t_glyph, t_name = OsuAnalyzer.get_tier_info(pts, lang=lang)
            top_maps = sk_info.get("top_maps", [])
            bar_str = DaletMolecules.create_progress_bar(pts, length=8)

            lines = []
            for m in top_maps[:2]:
                title = m.get("title", "Desconocido")
                ver = m.get("version", "Normal")
                if len(title) > 22:
                    title = title[:20] + ".."
                if len(ver) > 12:
                    ver = ver[:10] + ".."
                mods = m.get("mods_str", "+NM")
                sr = m.get("sr", 0.0)
                pp_val = m.get("pp", 0.0)
                b_id = m.get("beatmap_id")

                name_part = f"[{title} [{ver}]](https://osu.ppy.sh/b/{b_id})" if b_id else f"{title} [{ver}]"
                pp_str = f" · **{pp_val:.0f}pp**" if pp_val > 0 else ""
                lines.append(f"{DaletAtoms.GLYPH_SUB} `{mods}` {name_part} (`{sr:.2f}★`){pp_str}")

            no_data_msg = t("osu.skills_no_qualifying", lang)
            field_val = "\n".join(lines) if lines else no_data_msg
            n_maps = int(sk_info.get("eligible_maps", len(top_maps)) or 0)
            approx = "≈" if sk_info.get("low_confidence") else ""
            any_estimate = any_estimate or bool(approx)
            field_name = (
                f"{icon} {sk_name} │ `{bar_str}` `{approx}{pts:.1f} pts` {t_glyph} `[{t_name}]`"
                f" · {t('osu.skills_maps', lang, n=n_maps)}"
            )
            embed.add_field(
                name=field_name,
                value=field_val,
                inline=False,
            )

        if any_estimate:
            embed.add_field(name="\u200b", value=f"*{t('osu.skills_estimate_note', lang)}*", inline=False)

        if roast_text:
            clean_roast = roast_text.strip().replace('"', '')
            verdict_title = f"{DaletAtoms.GLYPH_VERDICT} " + t("osu.skills_verdict", lang)
            embed.add_field(name=verdict_title, value=f"> *\"{clean_roast}\"*", inline=False)

        DaletMolecules.add_standard_footer(
            embed,
            context_text=f"ID: {user_id} {DaletAtoms.GLYPH_PIPE} osu! {_mode_title(mode)} {DaletAtoms.GLYPH_PIPE} {srv_label}",
        )
        return embed
