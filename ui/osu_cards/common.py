"""Piezas compartidas de handlers/dalet_osu_presenter.py (Spec-034 fase 2)."""

from ui.atoms import DaletAtoms
from ui.locales import t


def _format_mods(mods: list) -> str:
    """Formatea la lista de mods en un string compacto tipo +HDDT o +NC(1.15x) o +NM."""
    if not mods:
        return "+NM"
    mod_strs = []
    for m in mods:
        if isinstance(m, str):
            mod_strs.append(m)
        elif isinstance(m, dict) and "acronym" in m:
            acr = str(m["acronym"]).upper()
            settings = m.get("settings") or {}
            sc = settings.get("speed_change") if isinstance(settings, dict) else None
            if sc is not None:
                try:
                    sc_val = float(sc)
                    is_default_dt = acr in ("DT", "NC") and abs(sc_val - 1.5) < 0.005
                    is_default_ht = acr in ("HT", "DC") and abs(sc_val - 0.75) < 0.005
                    if not is_default_dt and not is_default_ht:
                        acr = f"{acr}({sc_val:g}x)"
                except (TypeError, ValueError):
                    pass
            mod_strs.append(acr)
    return "+" + "".join(mod_strs) if mod_strs else "+NM"


def _format_acc(acc: float) -> str:
    """Formatea la precisión (0.0 a 1.0) a porcentaje XX.XX%."""
    if acc is None:
        return "0.00%"
    # Si viene como 0.985 -> 98.50%, si viene como 98.5 -> 98.50%
    val = acc * 100 if acc <= 1.0 else acc
    return f"{val:.2f}%"


def _format_stat_num(val) -> str:
    """Formatea AR/OD/CS/HP evitando decimales ruidosos (.0 o .333333)."""
    try:
        num = round(float(val or 0.0), 1)
    except (TypeError, ValueError):
        return "0"
    if abs(num - round(num)) < 0.05:
        return str(int(round(num)))
    return f"{num:.1f}"


def _format_play_pp(play: dict, lang: str = "en", compact: bool = False, decimals: int | None = None) -> str | None:
    """Formatea el PP real/simulado y su estimación 'if FC' cuando hubo fallo, misses o choke."""
    actual_raw = play.get("_pp_actual")
    pp_val = actual_raw if actual_raw is not None else play.get("pp")
    fc_raw = play.get("_pp_fc")
    is_sim = bool(play.get("_pp_is_simulated"))
    raw_stats = play.get("statistics") or {}
    misses = int(
        raw_stats.get("count_miss") if raw_stats.get("count_miss") is not None else (raw_stats.get("miss") or 0)
    )
    is_fail = (play.get("passed") is False) or (str(play.get("rank", "")).upper() == "F")

    if pp_val is None and fc_raw is None:
        return None

    dec = (1 if compact else 2) if decimals is None else decimals
    prefix = "~" if is_sim else ""
    if pp_val is not None:
        pp_num = float(pp_val)
        pp_text = f"**{prefix}{pp_num:.{dec}f}pp**"
    else:
        pp_num = 0.0
        pp_text = f"**{t('osu.no_pp', lang)}**"

    if fc_raw is not None:
        fc_num = float(fc_raw)
        max_c = play.get("max_combo", 0) or 0
        bm_max = (play.get("beatmap") or {}).get("max_combo", 0) or 0
        has_break = is_fail or misses > 0 or (bm_max > 0 and max_c < int(bm_max * 0.98))
        if has_break and fc_num > max(pp_num + 0.5, 0.1):
            fc_fmt = f"{fc_num:.0f}pp" if compact else f"{fc_num:.2f}pp"
            pp_text += f" *({fc_fmt} FC)*"

    return pp_text


def _get_country_flag(country_code: str, plain: bool = False) -> str:
    """Convierte el código ISO de país (ej. 'CO', 'US') en su bandera Unicode (🇨🇴, 🇺🇸)."""
    code = (country_code or "").strip().upper()
    if len(code) != 2 or not code.isalpha():
        return ""
    return "".join(chr(127397 + ord(ch)) for ch in code)


def _mode_title(mode: str) -> str:
    modes = {"osu": "Standard", "taiko": "Taiko", "fruits": "Catch the Beat", "mania": "Mania"}
    return modes.get((mode or "osu").lower(), str(mode).capitalize())


def _server_title(server: str) -> str:
    mapping = {
        "bancho": "Bancho Server",
        "akatsuki": "Akatsuki (Vanilla)",
        "akatsuki_rx": "Akatsuki (Relax)",
        "akatsuki_ap": "Akatsuki (Autopilot)",
        "gatari": "Gatari Server",
    }
    return mapping.get((server or "bancho").lower().strip(), "Bancho Server")


def _profile_url(user_data: dict, mode: str = "osu", fallback_username: str = "") -> str:
    if isinstance(user_data, dict):
        if user_data.get("profile_url"):
            return user_data["profile_url"]
        srv = (user_data.get("_server") or "bancho").lower()
        uid = user_data.get("id") or fallback_username
        if srv.startswith("akatsuki"):
            return f"https://akatsuki.gg/u/{uid}"
        if srv == "gatari":
            return f"https://osu.gatari.pw/u/{uid}"
        if uid:
            return f"https://osu.ppy.sh/users/{uid}/{mode}"
    return "https://osu.ppy.sh"


def _get_skill_glyph(skill_name: str) -> str:
    """Retorna el glifo tipográfico correspondiente a cada habilidad de osu! sin emojis."""
    mapping = {
        "aim": DaletAtoms.GLYPH_AIM,
        "speed": DaletAtoms.GLYPH_SPEED,
        "accuracy": DaletAtoms.GLYPH_ACCURACY,
        "stamina": DaletAtoms.GLYPH_STAMINA,
        "reading": DaletAtoms.GLYPH_READING,
        "patterning": DaletAtoms.GLYPH_PATTERNING,
        "agility": DaletAtoms.GLYPH_AGILITY,
        "precision": DaletAtoms.GLYPH_PRECISION,
        "chordjack": DaletAtoms.GLYPH_CHORDJACK,
        "ln": DaletAtoms.GLYPH_LN,
        "stream": DaletAtoms.GLYPH_STREAM,
        "tech": DaletAtoms.GLYPH_TECH,
    }
    return mapping.get((skill_name or "").lower().strip(), DaletAtoms.GLYPH_STAR)


def _calc_effective_sr(bm: dict, mods: list, mode: str = "osu") -> float:
    """Calcula el Star Rating efectivo considerando los mods (+DT, +HR, +EZ, +HT) calibrado con el rework moderno."""
    base_sr = float(bm.get("difficulty_rating", 0.0) or 0.0)
    if not mods or base_sr <= 0:
        return base_sr

    mod_list = []
    for m in mods:
        if isinstance(m, str):
            mod_list.append(m.upper())
        elif isinstance(m, dict) and "acronym" in m:
            mod_list.append(m["acronym"].upper())

    is_dt = any(m in ("DT", "NC") for m in mod_list)
    is_hr = "HR" in mod_list
    is_ez = "EZ" in mod_list
    is_ht = "HT" in mod_list

    bpm = float(bm.get("bpm", 170.0) or 170.0)
    cs = float(bm.get("cs", 4.0) or 4.0)
    mode_clean = (mode or "osu").lower().strip()

    eff_sr = base_sr
    if is_dt:
        eff_bpm = bpm * 1.5
        # En el rework de dificultad de Bancho, DT en mapas rápidos escala fuertemente
        if eff_bpm >= 260:
            dt_factor = 1.50 + min(0.06, (eff_bpm - 260) * 0.002)
        elif eff_bpm >= 210:
            dt_factor = 1.44 + (eff_bpm - 210) * 0.0012
        else:
            dt_factor = 1.38 + max(0.0, (eff_bpm - 150) * 0.001)
        eff_sr *= dt_factor
    if is_hr:
        if mode_clean in ("osu", "fruits"):
            eff_sr *= 1.08 + max(0.0, (cs - 4.0) * 0.02)
        else:
            eff_sr *= 1.05
    if is_ez:
        eff_sr *= 0.88
    if is_ht:
        eff_sr *= 0.75
    return round(eff_sr, 2)
