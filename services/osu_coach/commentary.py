"""El comentario de Dalet en la tarjeta del coach (Spec-032, sección 9).

1. La IA (DeepSeek, Groq de respaldo, por `generate_reply(quick_line=True)`, que aplica el presupuesto de
   `ai_budget`) recibe SOLO el JSON de hechos (`facts.build`).
2. `validate()` revisa la respuesta: cada número tiene que existir en los hechos, los ids citados tienen que
   existir, nada de temas que un replay no muestra, <= 600 caracteres, sin emojis.
3. Si falla, un reintento diciéndole qué falló; si vuelve a fallar (o no hay IA), `template()` arma el
   comentario con los mismos hechos, sin IA. El usuario nunca ve un comentario sin validar.
"""

import json
import logging
import re
import unicodedata

from services.osu_coach import facts as fmod

logger = logging.getLogger("dalet.services.osu_coach")

MAX_CHARS = 600
MAX_TOKENS = 400
AI_TIMEOUT = 20.0
_ALLOWED_SYMBOLS = set("✦▸▫│★✓✕")
_ID_RE = re.compile(r"\s*\[(F\d+)\]")
_NUM_RE = re.compile(r"(?<![\w.])[-−]?\d+(?:[.,]\d+)?")

# Temas que un replay no muestra (sección 6.5). Se buscan en minúsculas y sin acentos.
FORBIDDEN = [
    r"\blectur",
    r"\bleer el mapa",
    r"\bleiste",
    r"\bread(ing)?\b",
    r"\bnerv",
    r"\bpresion",
    r"\bpressure",
    r"\bconcentra",
    r"\bfocus",
    r"\bdistrai",
    r"\bdistract",
    r"\bmotivac",
    r"\bmotivat",
    r"\bansiedad",
    r"\banxi",
    r"\bcansa",
    r"\btired",
    r"\bfatig",
    r"\bagotad",
    r"\bexhaust",
    r"\bstamina",
    r"\bresistencia",
    r"\bendurance",
    r"\btablet",
    r"\btableta",
    r"\bmouse\b",
    r"\braton\b",
    r"\bsensibilidad",
    r"\bsensitiv",
    r"\bfps\b",
    r"\blag\b",
    r"\bteclado",
    r"\bkeyboard",
    r"\bmonitor",
    r"\bhz\b",
    r"\boffset",
    r"\bpp\b",
    r"\brank",
    r"\botros jugadores",
    r"\bother players",
    r"\bdeberias tener",
    r"\bshould have",
    r"\btrampa",
    r"\bcheat",
    r"\bhack",
    r"\bbot\b",
    r"\bapproach rate",
    r"\bar\b",
    r"\bhidden como",
    r"\bpractica (este|ese|otro) mapa",
    r"\bfarm",
]
_FORBIDDEN_RE = re.compile("|".join(FORBIDDEN))

SYSTEM_PROMPT = (
    "You are Dalet, a witty, dry, slightly tsundere member of a Discord server who loves osu! and coaches a "
    "player about ONE replay. You get a JSON of measured facts. Hard rules:\n"
    "1. Use ONLY the facts given. Every sentence with a number ends with the id of its fact, like [F2].\n"
    "2. You may only conclude what a fact's `claim` says. If claim is \"none\", you may state the number but "
    "draw no conclusion from it.\n"
    "3. Never talk about anything in `not_measurable` (reading, nerves, focus, stamina, tiredness or fatigue as a cause, equipment, "
    "offset, other players, pp, rank, cheating).\n"
    "4. Suggestions: only those in `allowed_suggestions`, copying their text, introduced as a suggestion.\n"
    "5. If level is \"timing\", talk only about timing, keys and life; never about single notes or misses' causes.\n"
    "6. 3 to 5 short sentences, max 550 characters, no emojis, no lists, no greetings. Your voice, but data rules."
)


# -- números permitidos ------------------------------------------------------------------
def _collect_numbers(obj, out: set):
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, (int, float)):
        out.add(float(obj))
        return
    if isinstance(obj, str):
        for m in _NUM_RE.findall(obj):
            out.add(_to_float(m))
        return
    if isinstance(obj, dict):
        for v in obj.values():
            _collect_numbers(v, out)
        return
    if isinstance(obj, (list, tuple)):
        for v in obj:
            _collect_numbers(v, out)


def _to_float(s: str) -> float:
    return float(s.replace("−", "-").replace(",", "."))


def allowed_numbers(payload: dict, suggestions_text: list[str] | None = None) -> set[float]:
    nums: set[float] = set()
    _collect_numbers(payload.get("facts"), nums)
    _collect_numbers(payload.get("map"), nums)
    for t in suggestions_text or []:
        _collect_numbers(t, nums)
    out = set()
    for v in nums:
        for x in (v, abs(v)):
            out.update({x, round(x), round(x, 1), round(x, 2)})
    return out


def _number_ok(value: float, allowed: set[float]) -> bool:
    for x in (value, abs(value)):
        if x in allowed or round(x, 1) in allowed or round(x) in allowed and float(x).is_integer():
            return True
    return False


def _fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if unicodedata.category(c) != "Mn")


def validate(text: str | None, payload: dict, lang: str = "en") -> tuple[str | None, list[str]]:
    """(texto limpio, []) si pasa; (None, motivos) si no."""
    if not text or not str(text).strip():
        return None, ["empty"]
    raw = str(text).strip().strip('"“”')
    reasons = []
    ids = {f["id"] for f in payload.get("facts") or []}
    cited = set(_ID_RE.findall(raw))
    if cited - ids:
        reasons.append(f"unknown fact ids {sorted(cited - ids)}")
    clean = _ID_RE.sub("", raw)
    clean = re.sub(r"[ \t]+", " ", clean).strip()
    sugg = [fmod.suggestion_text(s, lang) for s in payload.get("allowed_suggestions") or []]
    allowed = allowed_numbers(payload, sugg)
    bad_nums = [m for m in _NUM_RE.findall(clean) if not _number_ok(_to_float(m), allowed)]
    if bad_nums:
        reasons.append(f"numbers not in facts: {bad_nums[:5]}")
    folded = _fold(clean)
    for s in sugg:
        folded = folded.replace(_fold(s), " ")
    hit = _FORBIDDEN_RE.search(folded)
    if hit:
        reasons.append(f"forbidden topic: '{hit.group(0).strip()}'")
    if len(clean) > MAX_CHARS:
        reasons.append(f"too long ({len(clean)} > {MAX_CHARS})")
    for ch in clean:
        if ch in _ALLOWED_SYMBOLS:
            continue
        if ord(ch) >= 0x1F000 or unicodedata.category(ch) == "So":
            reasons.append("emoji")
            break
    if (
        payload.get("level") != "full"
        and re.search(r"\bmiss", folded)
        and re.search(r"\b(salto|jump|stream|notelock|te pasaste|overshoot)", folded)
    ):
        reasons.append("per-object claim in timing level")
    return (None, reasons) if reasons else (clean, [])


# -- plantilla sin IA ----------------------------------------------------------------------
def template(payload: dict, lang: str = "en") -> str:
    """Comentario armado por código con los mismos hechos (cuando la IA falla o no está)."""
    es = str(lang).lower().startswith("es")
    by_kind = {}
    for f in payload.get("facts") or []:
        by_kind.setdefault(f["kind"], f)
    parts = []
    me = by_kind.get("mean_error")
    ur = by_kind.get("ur")
    if ur and me:
        if me["claim"] == "early":
            parts.append(
                f"UR {ur['value']} y tocas temprano: {me['value']} ms de media."
                if es
                else f"UR {ur['value']}, and you hit early: {me['value']} ms on average."
            )
        elif me["claim"] == "late":
            parts.append(
                f"UR {ur['value']} y tocas tarde: +{me['value']} ms de media."
                if es
                else f"UR {ur['value']}, and you hit late: +{me['value']} ms on average."
            )
        else:
            parts.append(
                f"UR {ur['value']}, sin sesgo claro de timing." if es else f"UR {ur['value']}, no clear timing bias."
            )
    th = by_kind.get("ur_by_third")
    if th:
        a, _, c = th["value"]
        if th["claim"] == "worse_at_end":
            parts.append(
                f"El final se te complica más que el inicio (UR {a} → {c}) y el mapa no es más difícil ahí."
                if es
                else f"The end gets harder for you than the start (UR {a} → {c}), and the map isn't harder there."
            )
        elif th["claim"] == "map_harder_at_end":
            parts.append(
                f"Tu UR sube al final ({a} → {c}), pero el mapa también es más difícil ahí."
                if es
                else f"Your UR rises at the end ({a} → {c}), but the map is harder there too."
            )
    hv = by_kind.get("hard_vs_easy_parts")
    if hv and hv["claim"] == "skill_wall":
        parts.append(
            "Lo que más te cuesta son las partes más difíciles del mapa."
            if es
            else "What costs you the most are the hardest parts of the map."
        )
    elif hv and hv["claim"] == "calm_worse":
        parts.append(
            "Fallas más en las partes tranquilas que en las difíciles."
            if es
            else "You slip more in the calm parts than in the hard ones."
        )
    mt = by_kind.get("misses_by_type")
    if mt:
        top, n = next(iter(mt["value"].items()))
        name = _miss_name(top, es)
        parts.append(
            f"De tus {mt['total']} misses, {n} fueron {name}."
            if es
            else f"Of your {mt['total']} misses, {n} were {name}."
        )
    for f in payload.get("facts") or []:
        if f["kind"] == "pattern_compare" and f["claim"] == "worse_in_a":
            parts.append(
                f"En {_pattern_name(f['a'], es)} fallas más: {f['a_value']}% contra {f['b_value']}% en el resto."
                if es
                else f"You struggle more in {_pattern_name(f['a'], es)}: {f['a_value']}% vs {f['b_value']}% elsewhere."
            )
            break
    hi = by_kind.get("history")
    if hi and hi["claim"] in ("best", "near_best"):
        parts.append(
            f"Entre tus replays parecidos, este UR queda {hi['rank']}."
            if es
            else f"Among your similar replays, this UR ranks {hi['rank']}."
        )
    for sid in payload.get("allowed_suggestions") or []:
        txt = fmod.suggestion_text(sid, lang)
        if txt:
            parts.append(("Sugerencia: " if es else "Suggestion: ") + txt)
            break
    if not parts:
        parts.append(
            "No hay suficientes datos para decir algo con seguridad."
            if es
            else "Not enough data to say anything for sure."
        )
    out = " ".join(parts)
    return out[:MAX_CHARS]


MISS_NAMES = {
    "es": {
        "no_tap": "sin tocar",
        "aim_over": "pasándote del círculo",
        "aim_under": "quedándote corto",
        "aim_side": "apuntando de lado",
        "tap_early": "tocando muy temprano",
        "tap_late": "tocando muy tarde",
        "notelock": "notelock",
        "slider_break": "slider break",
        "unclassified": "sin clasificar",
    },
    "en": {
        "no_tap": "no tap",
        "aim_over": "overshooting the circle",
        "aim_under": "falling short",
        "aim_side": "aiming to the side",
        "tap_early": "tapping too early",
        "tap_late": "tapping too late",
        "notelock": "notelock",
        "slider_break": "slider break",
        "unclassified": "unclassified",
    },
}
PATTERN_NAMES = {
    "es": {
        "stream": "streams",
        "burst": "bursts",
        "jump": "saltos",
        "slider": "sliders",
        "after_break": "después de un break",
        "rest": "el resto",
    },
    "en": {
        "stream": "streams",
        "burst": "bursts",
        "jump": "jumps",
        "slider": "sliders",
        "after_break": "after breaks",
        "rest": "the rest",
    },
}


def _miss_name(code: str, es: bool) -> str:
    return MISS_NAMES["es" if es else "en"].get(code, code)


def _pattern_name(code: str, es: bool) -> str:
    return PATTERN_NAMES["es" if es else "en"].get(code, code)


# -- IA ----------------------------------------------------------------------------------
def user_prompt(payload: dict, lang: str, player: str, feedback: list[str] | None = None) -> str:
    language = "Spanish (casual, Latin American)" if str(lang).lower().startswith("es") else "English"
    sugg = {s: fmod.suggestion_text(s, lang) for s in payload.get("allowed_suggestions") or []}
    msg = (
        f"Player: {player}. Write your coach comment in {language}.\n"
        f"Facts JSON:\n{json.dumps(payload, ensure_ascii=False, separators=(',', ':'))}\n"
        f"Suggestion texts: {json.dumps(sugg, ensure_ascii=False)}"
    )
    if feedback:
        msg += "\nYour previous answer was rejected because: " + "; ".join(feedback) + ". Fix it."
    return msg


async def comment(nlp_service, payload: dict, lang: str, player: str) -> tuple[str, str]:
    """(texto, origen) con origen 'ai' o 'template'. Nunca devuelve texto sin validar."""
    feedback = None
    if nlp_service is not None:
        for _ in range(2):
            try:
                raw = await nlp_service.generate_reply(
                    user_prompt(payload, lang, player, feedback),
                    "osu! coach comment",
                    "osu",
                    quick_line=True,
                    system_prompt_override=SYSTEM_PROMPT,
                    max_tokens_override=MAX_TOKENS,
                    quick_temperature=0.6,
                    quick_timeout=AI_TIMEOUT,
                    quick_no_thinking=True,
                )
            except Exception as e:
                logger.debug(f"[Spec-032] comentario del coach con IA falló: {e}")
                break
            if raw is None:
                break  # sin presupuesto o sin proveedor: plantilla
            text, reasons = validate(raw, payload, lang)
            if text:
                return text, "ai"
            logger.info(f"[Spec-032] comentario del coach rechazado: {reasons}")
            feedback = reasons
    return template(payload, lang), "template"
