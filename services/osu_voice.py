"""Spec-029: una línea de Dalet en las tarjetas de /recent y /top.

Idea: los datos de osu! alimentan a Dalet; Dalet es la que te los cuenta.

Cascada de costo (de más barata a más cara):
1. `classify()` decide sin IA si la jugada es `notable`, `mild` o `plain`.
2. `plain` → frase gratis 1 de cada 3 veces; `mild` → frase gratis siempre.
3. `notable` → una frase de IA, solo si el tope diario lo permite (`ai_budget.osu_line_allowed`),
   con el camino barato `generate_reply(quick_line=True)`. Si algo falla, frase gratis.
4. Caché por score id: pedir la misma jugada dos veces no cuesta nada.

Este módulo no habla con Discord salvo `add_line_field`, que agrega el campo al embed.
"""

import json
import logging
import os
import random
import unicodedata

from cachetools import TTLCache

logger = logging.getLogger("dalet.services.osu_voice")

_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LINES_PATH = os.path.join(_BASE_DIR, "data", "osu_voice_lines.json")

MAX_LINE_CHARS = 140
NOTABLE, MILD, PLAIN = "notable", "mild", "plain"

# Glifos tipográficos permitidos (AGENTS.md); cualquier otro símbolo/emoji invalida la línea de IA
_ALLOWED_SYMBOLS = set("✦▸▫│★✓✕")

SYSTEM_PROMPT = (
    "You are Dalet, a witty, dry, slightly tsundere member of a Discord server who knows osu! deeply. "
    "You comment on a player's osu! result in ONE short line (max 20 words), like a friend watching over their shoulder. "
    "Teasing is fine, cruelty is not; respect real skill while pretending not to care. "
    "No emojis, no hashtags, no quotes, no greetings, no explaining the numbers back. Lowercase is fine."
)


def enabled() -> bool:
    return (os.getenv("OSU_VOICE_ENABLED", "1") or "1").strip().lower() not in ("0", "false", "no", "off")


def _int(val) -> int:
    try:
        return int(val or 0)
    except (TypeError, ValueError):
        return 0


def _mods_str(mods) -> str:
    out = []
    for m in mods or []:
        if isinstance(m, str):
            out.append(m.upper())
        elif isinstance(m, dict) and m.get("acronym"):
            out.append(str(m["acronym"]).upper())
    out = [m for m in out if m not in ("CL", "NM")]
    return "+" + "".join(out) if out else "NM"


def play_facts(play: dict, mode: str = "osu") -> dict:
    """Saca de un score de la API v2 los datos que usa la clasificación (sin llamadas extra)."""
    play = play or {}
    bm = play.get("beatmap") or {}
    bms = play.get("beatmapset") or {}
    stats = play.get("statistics") or {}
    attrs = play.get("beatmap_attributes") or {}

    def stat(old, new):
        v = stats.get(old)
        return _int(v if v is not None else stats.get(new))

    c300, c100, c50, miss = (
        stat("count_300", "great"),
        stat("count_100", "ok"),
        stat("count_50", "meh"),
        stat("count_miss", "miss"),
    )
    rank = str(play.get("rank") or "").upper()
    passed = not ((play.get("passed") is False) or rank == "F")
    total_objects = _int(bm.get("count_circles")) + _int(bm.get("count_sliders")) + _int(bm.get("count_spinners"))
    completion = 100.0
    if not passed:
        completion = min(100.0, (c300 + c100 + c50 + miss) / total_objects * 100.0) if total_objects else 0.0
    acc = float(play.get("accuracy") or 0.0)
    acc = acc * 100 if acc <= 1.0 else acc
    stars = play.get("official_sr") or attrs.get("star_rating") or bm.get("difficulty_rating") or 0.0
    pp = play.get("_pp_actual")
    if pp is None:
        pp = play.get("pp")
    return {
        "score_id": play.get("id") or play.get("best_id"),
        "passed": passed,
        "completion": round(completion, 1),
        "acc": round(acc, 2),
        "misses": miss,
        "stars": round(float(stars or 0.0), 2),
        "pp": float(pp) if pp is not None else None,
        "mods": _mods_str(play.get("mods")),
        "title": f"{bms.get('artist', '')} - {bms.get('title', '')}".strip(" -"),
        "version": bm.get("version", ""),
        "combo": _int(play.get("max_combo")),
        "map_combo": _int(bm.get("max_combo")),
        "mode": mode,
        "created_at": play.get("ended_at") or play.get("created_at") or "",
    }


def classify(facts: dict, top_threshold_pp: float | None = None, total_pp: float | None = None) -> tuple[str, str]:
    """Devuelve (clase, motivo). Motivo es el bucket de frases gratis."""
    pp = facts.get("pp")
    if not facts.get("passed"):
        if facts.get("completion", 0) >= 85.0:
            return NOTABLE, "near_miss"
        return MILD, "fail"
    if pp is not None:
        if top_threshold_pp is not None and pp >= top_threshold_pp:
            return NOTABLE, "top_play"
        # Sin top cacheado: aproximación barata. El #10 suele rondar el 4% del pp total.
        if top_threshold_pp is None and total_pp and pp >= total_pp * 0.04:
            return NOTABLE, "top_play"
    if facts.get("misses", 0) == 0 and facts.get("acc", 0) >= 98.0 and facts.get("stars", 0) >= 5.0:
        return NOTABLE, "fc"
    if facts.get("misses", 0) >= 15:
        return MILD, "misses"
    if facts.get("acc", 100) < 85.0:
        return MILD, "low_acc"
    return PLAIN, "plain"


def clean_line(text: str | None) -> str | None:
    """Valida una línea de IA. None si no sirve (vacía, larga, con emojis o en varias líneas)."""
    if not text:
        return None
    line = " ".join(str(text).strip().split())
    line = line.strip('"“”\'«» ')
    if not line or len(line) > MAX_LINE_CHARS or line.upper() in ("SKIP", "[PASS]"):
        return None
    for ch in line:
        if ch in _ALLOWED_SYMBOLS:
            continue
        if ord(ch) >= 0x1F000 or unicodedata.category(ch) == "So":
            return None
    return line


class OsuVoice:
    def __init__(self, lines_path: str = LINES_PATH, rng: random.Random | None = None):
        self._lines = self._load(lines_path)
        self._rng = rng or random.Random()
        self._line_cache: TTLCache = TTLCache(maxsize=2000, ttl=86400)
        # Top por (osu_user_id, modo): pp ordenados y score id del #1, para clasificar /recent sin pedir el top
        self._tops: TTLCache = TTLCache(maxsize=2000, ttl=86400)

    @staticmethod
    def _load(path: str) -> dict:
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            return {k: v for k, v in data.items() if not k.startswith("_") and isinstance(v, dict)}
        except Exception as e:
            logger.warning(f"No se pudieron cargar las frases de osu! ({path}): {e}")
            return {}

    # -- top cacheado --------------------------------------------------------
    def remember_top(self, osu_user_id, mode: str, scores: list) -> None:
        pps = sorted((float(s.get("pp") or 0.0) for s in scores or [] if s.get("pp") is not None), reverse=True)
        if not pps:
            return
        top1 = max(scores, key=lambda s: float(s.get("pp") or 0.0))
        self._tops[(str(osu_user_id), mode)] = {"pps": pps[:100], "top1_id": top1.get("id")}

    def top_info(self, osu_user_id, mode: str) -> dict | None:
        return self._tops.get((str(osu_user_id), mode))

    def top_threshold(self, osu_user_id, mode: str, position: int = 10) -> float | None:
        info = self.top_info(osu_user_id, mode)
        if not info or not info["pps"]:
            return None
        pps = info["pps"]
        return pps[min(position, len(pps)) - 1]

    # -- frases gratis -------------------------------------------------------
    def free_line(self, bucket: str, lang: str = "en") -> str | None:
        lang_key = "es" if str(lang or "en").lower().startswith("es") else "en"
        options = (self._lines.get(bucket) or {}).get(lang_key) or []
        return self._rng.choice(options) if options else None

    # -- IA ------------------------------------------------------------------
    @staticmethod
    def _recent_prompt(facts: dict, reason: str, username: str, lang: str) -> str:
        status = f"FAILED at {facts['completion']:.1f}% of the map" if not facts["passed"] else "PASSED"
        pp = f"{facts['pp']:.0f}pp" if facts.get("pp") is not None else "no pp"
        why = {
            "near_miss": "They failed very close to the end.",
            "top_play": "This play goes into their personal top plays.",
            "fc": "Full combo with very high accuracy on a hard map.",
        }.get(reason, "")
        language = "Spanish (casual, Latin American)" if str(lang).lower().startswith("es") else "English"
        return (
            f"Player: {username}. Map: {facts['title']} [{facts['version']}] {facts['mods']} {facts['stars']:.2f} stars. "
            f"Result: {status}, {facts['acc']:.2f}% acc, {facts['misses']} misses, combo {facts['combo']}/{facts['map_combo'] or '?'}, {pp}. "
            f"{why} Write your one-line reaction in {language}."
        )

    @staticmethod
    def _top_prompt(scores: list, username: str, lang: str) -> str:
        rows = []
        for s in scores[:5]:
            f = play_facts(s)
            pp = f"{f['pp']:.0f}pp" if f.get("pp") is not None else "?pp"
            rows.append(f"{f['title']} [{f['version']}] {f['mods']} {f['stars']:.1f}* {f['acc']:.1f}% {pp}")
        language = "Spanish (casual, Latin American)" if str(lang).lower().startswith("es") else "English"
        return (
            f"Player: {username}. Their top 5 plays: " + " | ".join(rows) + ". "
            f"Comment on the shape of this top (mods they lean on, farm maps, accuracy, an outlier). "
            f"One line in {language}."
        )

    async def _ai_line(self, nlp_service, prompt: str) -> str | None:
        from services.ai_budget import ai_budget

        if nlp_service is None or not ai_budget.osu_line_allowed():
            return None
        try:
            raw = await nlp_service.generate_reply(
                prompt,
                "osu! card line",
                "osu",
                quick_line=True,
                system_prompt_override=SYSTEM_PROMPT,
                max_tokens_override=50,
            )
        except Exception as e:
            logger.debug(f"Línea de osu! con IA falló: {e}")
            return None
        line = clean_line(raw)
        if line:
            ai_budget.record_osu_line()
        return line

    async def line_for_recent(
        self,
        nlp_service,
        play: dict,
        mode: str,
        lang: str,
        username: str,
        osu_user_id=None,
        total_pp: float | None = None,
    ) -> str | None:
        if not enabled() or not play:
            return None
        facts = play_facts(play, mode)
        key = ("recent", facts.get("score_id"), lang) if facts.get("score_id") else None
        if key and key in self._line_cache:
            return self._line_cache[key]
        kind, reason = classify(facts, self.top_threshold(osu_user_id, mode) if osu_user_id else None, total_pp)
        line = None
        if kind == NOTABLE:
            line = await self._ai_line(nlp_service, self._recent_prompt(facts, reason, username, lang))
            if not line:
                line = self.free_line(reason, lang)
        elif kind == MILD:
            line = self.free_line(reason, lang)
        elif self._rng.random() < 1 / 3:
            line = self.free_line("plain", lang)
        if key:
            self._line_cache[key] = line
        return line

    async def line_for_top(
        self,
        nlp_service,
        scores: list,
        mode: str,
        lang: str,
        username: str,
        osu_user_id=None,
        sort_by: str = "pp",
    ) -> str | None:
        if not enabled() or not scores:
            return None
        key = ("top", str(osu_user_id or username), mode, sort_by, scores[0].get("id"), lang)
        if key in self._line_cache:
            return self._line_cache[key]
        line = await self._ai_line(nlp_service, self._top_prompt(scores, username, lang))
        if not line:
            line = self.free_line("top_card", lang)
        self._line_cache[key] = line
        return line


def add_line_field(embed, line: str | None):
    """Agrega la línea como último campo del embed, con el estilo del veredicto de /usercompare."""
    if not line:
        return embed
    from ui.atoms import DaletAtoms

    clean = str(line).strip().replace("*", "").replace('"', "")[:MAX_LINE_CHARS]
    embed.add_field(name=f"{DaletAtoms.GLYPH_VERDICT} dalet", value=f"> *{clean}*", inline=False)
    return embed


osu_voice = OsuVoice()
