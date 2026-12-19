"""Spec-032: tarjeta del coach de replays y lo que comparten `/coach` y `d.coach`.

La tarjeta la escribe el código (sección 10). El único texto de IA es el campo `✦ dalet`, ya validado.
Sin emojis de colores: solo los glifos de `ui/atoms.py`.
"""

import logging

import discord

from services.osu_coach import metrics
from services.osu_coach.engine import CoachInputError
from services.osu_coach.osr import MAX_FILE_BYTES
from services.osu_coach.service import CoachBusy, CoachLimit, get_coach_service
from ui.atoms import DaletAtoms
from ui.embed_limits import fit_embed, truncate
from ui.locales import t

logger = logging.getLogger("dalet.handlers.osu_coach")

MAX_MISS_TIMES = 10
P, S, CHECK = DaletAtoms.GLYPH_POINTER, DaletAtoms.GLYPH_SUB, DaletAtoms.GLYPH_CHECK


def pick_replay(attachments) -> "discord.Attachment | None":
    """El primer adjunto .osr (o None)."""
    for a in attachments or []:
        if str(getattr(a, "filename", "")).lower().endswith(".osr"):
            return a
    return None


def _fmt(v, nd=0) -> str:
    if v is None:
        return "?"
    return f"{v:.{nd}f}" if nd else f"{round(v):d}"


def _signed(v: float) -> str:
    return f"+{v:.1f}" if v > 0 else f"{v:.1f}"


def _title(ev: dict, bm: dict) -> str:
    bms = (bm or {}).get("beatmapset") or {}
    artist = bms.get("artist") or ev.get("artist") or ""
    title = bms.get("title") or ev.get("title") or "?"
    version = (bm or {}).get("version") or ev.get("version") or "?"
    mods = [m for m in ev.get("mods") or [] if m not in ("CL",)]
    mod_txt = f" +{''.join(mods)}" if mods else ""
    if ev.get("rate") and ev["rate"] not in (1.0, 1.5, 0.75):
        mod_txt += f" ({ev['rate']}x)"
    stars = f" · {ev['stars']:.2f}{DaletAtoms.GLYPH_STAR}" if ev.get("stars") else ""
    return truncate(f"{artist} - {title} [{version}]{mod_txt}{stars}", 256)


def _level_line(ev: dict, lang: str) -> str:
    level = ev["level"]
    if level == "full":
        line = f"{CHECK} {t('coach.level_full', lang)}"
    elif level == "timing":
        diff = sum(abs(ev["sim_counts"][k] - ev["counts"][k]) for k in ("300", "100", "50", "miss"))
        line = f"{S} {t('coach.level_timing', lang, diff=diff)}"
    else:
        line = f"{S} {t('coach.level_global', lang)}"
    if ev.get("failed"):
        line += f"\n{S} {t('coach.level_failed', lang)}"
    return line


def _timing_lines(ev: dict, lang: str) -> list[str]:
    m = ev["metrics"]
    st = m.get("timing")
    if not st:
        return []
    rate = ev.get("rate") or 1.0
    note = t("coach.rate_note", lang, rate=rate) if rate != 1.0 else ""
    lines = [f"{P} {t('coach.ur', lang, ur=_fmt(st['ur']), n=st['n'], rate_note=note)}"]
    lo, hi = st["ci95"]
    if st["n"] < metrics.MIN_TIMING_HITS:
        lines.append(f"{P} {t('coach.few_hits', lang, n=st['n'])}")
    else:
        bias = m.get("bias")
        key = {"early": "coach.bias_early", "late": "coach.bias_late"}.get(bias, "coach.bias_none")
        if key == "coach.bias_none" and (lo > 0 or hi < 0):
            # IC95 sin el 0 pero |media| < 3 ms: hay sesgo, solo que despreciable (no es "sin sesgo")
            key = "coach.bias_tiny_late" if st["mean"] > 0 else "coach.bias_tiny_early"
        mean = f"{st['mean']:.1f}" if bias in ("early", "late") else _signed(st["mean"])
        lines.append(f"{P} {t(key, lang, mean=mean, lo=_signed(lo), hi=_signed(hi))}")
    th = m.get("thirds") or []
    if len(th) == 3 and all(x["ur"] is not None and x["hits"] >= metrics.MIN_GROUP_HITS for x in th):
        lines.append(f"{P} {t('coach.thirds', lang, a=_fmt(th[0]['ur']), b=_fmt(th[1]['ur']), c=_fmt(th[2]['ur']))}")
        if m.get("end_claim") in ("worse_at_end", "map_harder_at_end", "better_at_end"):
            lines.append(f"{S} {t('coach.end.' + m['end_claim'], lang)}")
    peak = m.get("peak") or {}
    if peak.get("claim") in ("skill_wall", "calm_worse"):
        lines.append(f"{S} {t('coach.peak.' + peak['claim'], lang)}")
    ws = m.get("worst_section")
    if ws:
        lines.append(
            f"{S} {t('coach.worst_section', lang, start=metrics.short_time(ws['start']), end=metrics.short_time(ws['end']), ur=_fmt(ws['ur']))}"
        )
    return lines


def _pattern_lines(ev: dict, lang: str) -> list[str]:
    m = ev["metrics"]
    pats = m.get("patterns") or {}
    lines = []
    for name in ("stream", "burst", "jump", "slider", "after_break", "rest"):
        g = pats.get(name)
        if not g or g["objects"] < 5:
            continue
        mean = (
            t("coach.pattern_mean", lang, mean=_signed(g["mean"]))
            if g.get("mean") is not None and g["hits"] >= metrics.MIN_GROUP_HITS
            else ""
        )
        lines.append(
            f"{P} "
            + t(
                "coach.pattern_row",
                lang,
                name=t(f"coach.pat.{name}", lang),
                objects=g["objects"],
                bad=g["bad"],
                miss=g["miss"],
                mean=mean,
            )
        )
    for name, claim in (m.get("pattern_claims") or {}).items():
        if claim == "worse_in_a":
            g, rest = pats[name], pats["rest"]
            lines.append(
                f"{S} "
                + t(
                    "coach.pattern_worse",
                    lang,
                    name=t(f"coach.pat.{name}", lang),
                    a=_fmt(100 * g["error_rate"]),
                    b=_fmt(100 * rest["error_rate"]),
                )
            )
    aim = m.get("aim") or {}
    if aim.get("claim") in ("overshoot", "undershoot"):
        lines.append(f"{S} {t('coach.aim.' + aim['claim'], lang, jumps=aim['jumps'])}")
    return lines


def _miss_lines(ev: dict, lang: str) -> list[str]:
    misses = ev["metrics"].get("misses") or []
    if not misses:
        return [f"{S} {t('coach.no_misses', lang)}"]
    counts: dict[str, int] = {}
    for x in misses:
        counts[x["type"]] = counts.get(x["type"], 0) + 1
    types = " · ".join(f"{t('coach.miss.' + k, lang)} {v}" for k, v in sorted(counts.items(), key=lambda kv: -kv[1]))
    lines = [f"{P} {types}"]
    shown = misses[:MAX_MISS_TIMES]
    times = ", ".join(f"`{metrics.editor_time(x['time'])}`" for x in shown)
    more = t("coach.miss_more", lang, n=len(misses) - len(shown)) if len(misses) > len(shown) else ""
    lines.append(f"{S} {t('coach.miss_times', lang, times=times)}{more}")
    return lines


def _key_lines(ev: dict, lang: str) -> list[str]:
    m = ev["metrics"]
    k = m.get("keys") or {}
    if not k.get("presses"):
        return []
    lines = []
    if k.get("alternation") is not None and k.get("fast_pairs", 0) >= 20:
        lines.append(
            f"{P} "
            + t(
                "coach.keys",
                lang,
                alt=_fmt(100 * k["alternation"]),
                hold=_fmt(k.get("hold_ms")),
                left=_fmt(100 * k["left_share"]),
            )
        )
    else:
        lines.append(f"{P} {t('coach.keys_few', lang)}")
    if k.get("switch_bpm"):
        lines.append(f"{S} {t('coach.keys_switch', lang, bpm=k['switch_bpm'])}")
    alt = m.get("stream_alternation") or {}
    if ev["level"] == "full" and alt.get("ratio") is not None and alt.get("notes", 0) >= 20:
        lines.append(f"{S} {t('coach.stream_alt', lang, pct=_fmt(100 * alt['ratio']), notes=alt['notes'])}")
    return lines


def _life_lines(ev: dict, lang: str) -> list[str]:
    life = ev["metrics"].get("life") or {}
    if not life.get("available"):
        return []
    lines = [f"{P} {t('coach.life', lang, low=_fmt(100 * life['min']), at=metrics.short_time(life['min_t']))}"]
    for d in life.get("drops") or []:
        lines.append(
            f"{S} "
            + t(
                "coach.life_drop",
                lang,
                from_=_fmt(100 * d["from"]),
                to=_fmt(100 * d["to"]),
                at=metrics.short_time(d["t"]),
            )
        )
    return lines


def _strength_lines(report, lang: str) -> list[str]:
    out = []
    for s in report.strengths:
        kw = {k: v for k, v in s.items() if k != "code"}
        if "lo" in kw:
            kw["lo"], kw["hi"] = _signed(kw["lo"]), _signed(kw["hi"])
        out.append(f"{CHECK} {t('coach.s.' + s['code'], lang, **kw)}")
    return out or [f"{S} {t('coach.s.none', lang)}"]


def _history_lines(report, lang: str) -> list[str]:
    if not report.own:
        return [f"{S} {t('coach.hist_other', lang)}"]
    h = report.history
    if h is None:
        return []
    if not h.get("enough"):
        return [f"{S} {t('coach.hist_few', lang, n=h.get('previous', 0))}"]
    ur = report.ev["metrics"]["timing"]["ur"]
    return [f"{P} {t('coach.hist_rank', lang, ur=_fmt(ur), rank=h['rank'], total=h['total'])}"]


def build_embed(report, lang: str) -> discord.Embed:
    ev, bm = report.ev, report.beatmap
    color = (
        DaletAtoms.COLOR_SUCCESS
        if ev["level"] == "full"
        else DaletAtoms.COLOR_INFO
        if ev["level"] == "timing"
        else DaletAtoms.COLOR_DARK
    )
    url = f"https://osu.ppy.sh/b/{bm['id']}" if (bm or {}).get("id") else None
    c = ev["counts"]
    summary = t(
        "coach.summary",
        lang,
        acc=f"{ev['accuracy']:.2f}",
        miss=c["miss"],
        combo=ev["max_combo"],
        map_combo=f"/{ev['map_combo']}" if ev.get("map_combo") else "",
        c100=c["100"],
        c50=c["50"],
    )
    embed = discord.Embed(
        title=_title(ev, bm),
        url=url,
        color=color,
        description=f"{P} {summary}\n{_level_line(ev, lang)}",
    )
    embed.set_author(name=f"{DaletAtoms.GLYPH_VERDICT} coach · {ev.get('player') or '?'}")
    cover = ((bm or {}).get("beatmapset") or {}).get("covers", {}).get("list@2x") if bm else None
    if cover:
        embed.set_thumbnail(url=cover)

    def field(name_key, lines):
        if lines:
            embed.add_field(name=t(name_key, lang), value=truncate("\n".join(lines), 1024), inline=False)

    field("coach.f.timing", _timing_lines(ev, lang))
    if ev["level"] == "full":
        field("coach.f.where", _pattern_lines(ev, lang))
        field("coach.f.misses", _miss_lines(ev, lang))
    field("coach.f.good", _strength_lines(report, lang))
    field("coach.f.keys", _key_lines(ev, lang))
    field("coach.f.life", _life_lines(ev, lang))
    field("coach.f.history", _history_lines(report, lang))
    if report.achievements:
        from services.osu_achievements import unlocked_line

        line = unlocked_line(report.achievements, lang)
        if line:
            embed.add_field(name="​", value=f"{DaletAtoms.GLYPH_STAR} {line}", inline=False)
    elif report.score_verified is False:
        embed.add_field(name="​", value=f"{S} {t('coach.ach_unverified', lang)}", inline=False)
    if report.comment:
        clean = report.comment.replace("*", "").strip()
        embed.add_field(name=f"{DaletAtoms.GLYPH_VERDICT} dalet", value=truncate(f"> *{clean}*", 1024), inline=False)
    footer = t("coach.footer", lang) + (t("coach.footer_cached", lang) if report.cached else "")
    embed.set_footer(text=footer)
    return fit_embed(embed)


def error_text(e: Exception, lang: str) -> str:
    X = DaletAtoms.GLYPH_CROSS
    if isinstance(e, CoachInputError):
        if e.code == "mods":
            return f"{X} {t('coach.err.mods', lang, mods=e.detail or '?')}"
        return f"{X} {t('coach.err.' + e.code, lang)}"
    if isinstance(e, CoachBusy):
        return f"{S} {t('coach.busy', lang)}"
    if isinstance(e, CoachLimit):
        from services.ai_budget import ai_budget

        limit = ai_budget.coach_user_limit if e.scope == "user" else ai_budget.coach_server_limit
        return f"{S} {t('coach.limit_' + e.scope, lang, limit=limit)}"
    return f"{X} {t('errors.generic', lang)}"


def is_bot_owner(bot, user_id: int) -> bool:
    """Dueño del bot (bot.owner_id / owner_ids de la aplicación): sin tope diario de coach."""
    ids = set(getattr(bot, "owner_ids", None) or ())
    if getattr(bot, "owner_id", None):
        ids.add(bot.owner_id)
    return int(user_id) in {int(i) for i in ids if i}


async def run_coach(bot, attachment, *, user_id: int, server_id, lang: str):
    """(embed, None, True) o (None, texto de error, gastó). Lo comparten /coach y d.coach.

    `gastó` = False si no se hizo nada (sin archivo, no es .osr, muy grande, cola llena, tope diario): el
    comando devuelve el cooldown. Si el archivo se leyó y falló después, el cooldown se queda.
    """
    if attachment is None:
        return None, f"{S} {t('coach.no_file', lang)}", False
    if not str(attachment.filename).lower().endswith(".osr"):
        return None, f"{DaletAtoms.GLYPH_CROSS} {t('coach.not_osr', lang)}", False
    if int(getattr(attachment, "size", 0) or 0) > MAX_FILE_BYTES:
        return None, f"{DaletAtoms.GLYPH_CROSS} {t('coach.err.too_big', lang)}", False
    try:
        data = await attachment.read()
        report = await get_coach_service(bot).analyze(
            data,
            user_id=user_id,
            server_id=server_id,
            lang=lang,
            osu_repo=getattr(bot, "osu_repo", None),
            exempt=is_bot_owner(bot, user_id),
        )
    except (CoachBusy, CoachLimit) as e:
        return None, error_text(e, lang), False
    except CoachInputError as e:
        return None, error_text(e, lang), True
    except Exception as e:
        logger.error(f"[Spec-032] error en el coach: {e}", exc_info=e)
        return None, error_text(e, lang), True
    return build_embed(report, lang), None, True
