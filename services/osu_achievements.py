"""Spec-032 (sección 13): logros de osu! que Dalet colecciona por jugador.

Diferencia con los hitos de Spec-029 (`services/osu_milestones.py`):
- Un hito es temporal (60 días) y sirve para que ELLA se acuerde de algo reciente.
- Un logro es permanente, sale de un catálogo fijo (`data/osu_achievements.json`) con reglas exactas
  y es lo que el JUGADOR ve y persigue en `/achievements`.
Al desbloquear un logro en vivo se crea también un hito `achievement`, así Dalet lo puede comentar.

Reglas de exactitud (13.2):
- Solo datos oficiales de la API de osu! que el comando ya pidió (`/recent`, `/top`, `/op`).
  Cero llamadas extra, salvo el backfill retroactivo de una sola vez.
- Solo la cuenta de Bancho vinculada de quien ejecuta el comando (mismo criterio que Spec-029).
- Las estrellas de un FC son las de la jugada CON mods. Si los mods cambian la dificultad y no
  tenemos el SR oficial con mods, no se desbloquea (mejor no dar un logro que darlo mal).
- `UnlockedAt` es la fecha del puntaje, no la del momento en que lo vimos.

Las funciones `evaluate_*` son puras (sin BD ni Discord) para poder probarlas solas.
"""

import json
import logging
import os
from datetime import datetime, timezone

from cachetools import TTLCache

logger = logging.getLogger("dalet.services.osu_achievements")

CATALOG_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "osu_achievements.json"
)
RARITY_TTL_SEC = 3600
# Por debajo de esta población (vinculados para osu!, usuarios para "Con Dalet") el % no dice nada:
# la tarjeta muestra "El más difícil que tienes" sin porcentajes.
ACH_RARITY_MIN_POPULATION = int(os.getenv("ACH_RARITY_MIN_POPULATION", "10") or 10)
RETRO_TOP_LIMIT = 100
RETRO_MAX_ATTR_CALLS = 10
NEAR_FAIL_KEEP_IDS = 20

# Mods que NO cambian el star rating: con estos basta el SR base del mapa.
SR_NEUTRAL_MODS = {"NM", "HD", "NF", "SD", "PF", "SO", "TD", "CL", "MR", "SV2", "V2", "TC", "BL"}

_catalog_cache: dict | None = None


# -- catálogo -----------------------------------------------------------------
def load_catalog(path: str | None = None) -> dict:
    """Lee el catálogo (cacheado). Se valida lo mínimo para que un JSON roto no tumbe comandos."""
    global _catalog_cache
    if path is None and _catalog_cache is not None:
        return _catalog_cache
    try:
        with open(path or CATALOG_PATH, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        logger.error(f"[Spec-032] no se pudo leer el catálogo de logros: {e}", exc_info=e)
        data = {"categories": [], "achievements": []}
    entries = []
    seen = set()
    for a in data.get("achievements") or []:
        code = str(a.get("code") or "")
        if not code or code in seen or not isinstance(a.get("rule"), dict):
            continue
        seen.add(code)
        entries.append(a)
    data["achievements"] = entries
    if path is None:
        _catalog_cache = data
    return data


def active_achievements(catalog: dict | None = None) -> list[dict]:
    """Los que se pueden desbloquear hoy: los de la API y los del coach (`/coach`, source 'replay')."""
    catalog = catalog or load_catalog()
    return [a for a in catalog["achievements"] if a.get("source") in ("api", "replay")]


def coach_achievements(catalog: dict | None = None) -> list[dict]:
    return [a for a in (catalog or load_catalog())["achievements"] if a.get("source") == "replay"]


def by_code(catalog: dict | None = None) -> dict:
    return {a["code"]: a for a in (catalog or load_catalog())["achievements"]}


def _chain(a: dict) -> tuple:
    """Logros de la misma cadena (1k/2k/5k pp, top 100k/10k/1k...) comparten tipo de regla y clave."""
    rule = a.get("rule") or {}
    return rule.get("type"), rule.get("key"), rule.get("prefix")


def _tier(a: dict) -> float | None:
    """Qué tan alto es el escalón dentro de su cadena (más = más difícil)."""
    rule = a.get("rule") or {}
    if rule.get("max") is not None:  # rango global: un número menor es más difícil
        return -float(_float(rule["max"]) or 0)
    for k in ("min", "min_stars", "count", "max_ur"):
        v = _float(rule.get(k))
        if v is not None:
            return -v if k == "max_ur" else v
    return None


# Peso de dificultad por categoría, antes del orden del catálogo: usar Dalet ("Con Dalet") nunca le gana a
# un logro de osu!, y los secretos van arriba. Categorías desconocidas cuentan como osu!.
CATEGORY_WEIGHT = {"dalet_use": 0, "progress": 1, "plays": 1, "coach": 1, "dalet": 2}


def category_weight(a: dict) -> int:
    return CATEGORY_WEIGHT.get(a.get("category"), 1)


def without_usage(achievements: list[dict]) -> list[dict]:
    """Quita los de "Con Dalet" si hay alguno de otra categoría; si solo hay de uso, los deja."""
    other = [a for a in achievements if a.get("category") != "dalet_use"]
    return other or list(achievements)


def pick_hardest(achievements: list[dict], catalog: dict | None = None) -> dict | None:
    """El más difícil de una lista: primero la categoría con más peso (los de "Con Dalet" solo si no hay
    otra cosa); en la misma cadena gana el escalón más alto; entre cadenas, el que va más tarde en el
    catálogo (orden estable)."""
    if not achievements:
        return None
    top = max(category_weight(a) for a in achievements)
    achievements = [a for a in achievements if category_weight(a) == top]
    order = {a["code"]: i for i, a in enumerate((catalog or load_catalog())["achievements"])}
    keep = [
        a
        for a in achievements
        if not any(
            b is not a
            and _chain(b) == _chain(a)
            and _tier(a) is not None
            and _tier(b) is not None
            and _tier(b) > _tier(a)
            for b in achievements
        )
    ]
    return max(keep, key=lambda a: order.get(a["code"], -1))


# -- helpers de jugadas ---------------------------------------------------------
def _int(v) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def _float(v) -> float | None:
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def mod_acronyms(mods) -> list[str]:
    out = []
    for m in mods or []:
        if isinstance(m, dict):
            m = m.get("acronym")
        if m:
            out.append(str(m).upper())
    return out


def play_stars(play: dict) -> float | None:
    """Estrellas de la jugada con mods, o None si no se pueden saber sin otra llamada."""
    attrs = play.get("beatmap_attributes") or {}
    sr = _float(play.get("official_sr")) or _float(attrs.get("star_rating"))
    if sr:
        return sr
    mods = set(mod_acronyms(play.get("mods")))
    if mods - SR_NEUTRAL_MODS:
        return None
    return _float((play.get("beatmap") or {}).get("difficulty_rating"))


def _stats(play: dict) -> tuple[int, int, int, int]:
    st = play.get("statistics") or {}

    def g(old, new):
        v = st.get(old)
        return _int(v if v is not None else st.get(new))

    return g("count_300", "great"), g("count_100", "ok"), g("count_50", "meh"), g("count_miss", "miss")


def is_passed(play: dict) -> bool:
    return not (play.get("passed") is False or str(play.get("rank") or "").upper() == "F")


def completion(play: dict) -> float:
    if is_passed(play):
        return 100.0
    bm = play.get("beatmap") or {}
    total = _int(bm.get("count_circles")) + _int(bm.get("count_sliders")) + _int(bm.get("count_spinners"))
    if not total:
        return 0.0
    return min(100.0, sum(_stats(play)) / total * 100.0)


def is_full_combo(play: dict) -> bool:
    """FC = pasó, 0 misses y (bandera perfect de la API o combo == combo máximo del mapa)."""
    if not is_passed(play) or _stats(play)[3] != 0:
        return False
    if play.get("perfect") is True or play.get("legacy_perfect") is True or play.get("is_perfect_combo") is True:
        return True
    map_combo = _int((play.get("beatmap") or {}).get("max_combo"))
    return map_combo > 0 and _int(play.get("max_combo")) >= map_combo


def play_pp(play: dict) -> float | None:
    pp = play.get("_pp_actual")
    return _float(pp if pp is not None else play.get("pp"))


def score_date(play: dict) -> str:
    """Fecha del puntaje en UTC 'YYYY-MM-DD HH:MM:SS' (o ahora si la API no la trae)."""
    raw = play.get("ended_at") or play.get("created_at")
    if raw:
        try:
            dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            pass
    return now_str()


def now_str() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def score_key(play: dict) -> str:
    """Id estable de una jugada (los fails a veces no traen id)."""
    sid = play.get("id") or play.get("best_id")
    if sid:
        return str(sid)
    return f"{(play.get('beatmap') or {}).get('id')}@{play.get('ended_at') or play.get('created_at')}"


def evidence(play: dict) -> dict:
    return {
        "score_id": play.get("id") or play.get("best_id"),
        "beatmap_id": (play.get("beatmap") or {}).get("id"),
        "mods": "".join(mod_acronyms(play.get("mods"))) or "NM",
    }


def _hit(code: str, value, ev: dict, unlocked_at: str | None) -> dict:
    return {"code": code, "value": value, "evidence": ev, "unlocked_at": unlocked_at or now_str()}


# -- evaluación pura ------------------------------------------------------------
def evaluate_stats(stats: dict, catalog: dict | None = None, when: str | None = None) -> list[dict]:
    """Logros de perfil (pp total, rank global) a partir de `user.statistics`."""
    out = []
    pp = _float((stats or {}).get("pp")) or 0.0
    rank = _int((stats or {}).get("global_rank"))
    for a in active_achievements(catalog):
        r = a["rule"]
        if r["type"] == "total_pp" and pp >= float(r["min"]):
            out.append(_hit(a["code"], round(pp, 1), {"pp": round(pp, 1)}, when))
        elif r["type"] == "global_rank" and 0 < rank <= int(r["max"]):
            out.append(_hit(a["code"], rank, {"global_rank": rank}, when))
    return out


def evaluate_play(play: dict, catalog: dict | None = None) -> list[dict]:
    """Logros que salen de UNA jugada (FC, pp de la jugada, ocultos). El 'Casi' va aparte (contador)."""
    play = play or {}
    out = []
    when = score_date(play)
    ev = evidence(play)
    fc = is_full_combo(play)
    stars = play_stars(play)
    pp = play_pp(play) if is_passed(play) else None
    comp = completion(play)
    for a in active_achievements(catalog):
        r = a["rule"]
        t = r["type"]
        if t == "fc_stars" and fc and stars is not None and stars >= float(r["min_stars"]):
            out.append(_hit(a["code"], round(stars, 2), {**ev, "stars": round(stars, 2)}, when))
        elif t == "play_pp" and pp is not None and pp >= float(r["min"]):
            out.append(_hit(a["code"], round(pp, 1), {**ev, "pp": round(pp, 1)}, when))
        elif t == "combo_exact" and _int(play.get("max_combo")) == int(r["value"]):
            out.append(_hit(a["code"], int(r["value"]), ev, when))
        elif (
            t == "fail_completion"
            and not is_passed(play)
            and comp >= float(r["min_completion"])
            and (stars or 0.0) >= float(r.get("min_stars", 0))
        ):
            out.append(_hit(a["code"], round(comp, 1), {**ev, "completion": round(comp, 1)}, when))
    return out


def near_fail_rule(catalog: dict | None = None) -> dict | None:
    for a in active_achievements(catalog):
        if a["rule"]["type"] == "near_fail_count":
            return a
    return None


def counts_as_near_fail(play: dict, rule: dict) -> bool:
    """¿Esta jugada suma al contador de 'Casi'? (fail con ≥ 95% del mapa en ≥ 4★)."""
    if is_passed(play):
        return False
    stars = play_stars(play)
    if stars is None:
        stars = _float((play.get("beatmap") or {}).get("difficulty_rating"))
    return completion(play) >= float(rule["min_completion"]) and (stars or 0.0) >= float(rule["min_stars"])


def evaluate_meta(unlocked_count: int, catalog: dict | None = None) -> list[dict]:
    out = []
    for a in active_achievements(catalog):
        r = a["rule"]
        if r["type"] == "unlocked_count" and unlocked_count >= int(r["min"]):
            out.append(_hit(a["code"], unlocked_count, {"count": unlocked_count}, None))
    return out


def earliest_per_code(hits: list[dict]) -> list[dict]:
    """Para el retroactivo: si varias jugadas cumplen, se queda la más antigua (cuándo lo logró de verdad)."""
    best: dict[str, dict] = {}
    for h in hits:
        cur = best.get(h["code"])
        if cur is None or h["unlocked_at"] < cur["unlocked_at"]:
            best[h["code"]] = h
    return list(best.values())


def evaluate_history(history: list[dict], catalog: dict | None = None) -> list[dict]:
    """Logros de perfil a partir de snapshots de OsuHistory: la primera fecha en que se cumplió cada marca."""
    hits = []
    for snap in history or []:
        when = str(snap.get("recorded_at") or snap.get("log_date") or "")[:19].replace("T", " ") or None
        hits.extend(evaluate_stats({"pp": snap.get("pp"), "global_rank": snap.get("global_rank")}, catalog, when))
    return earliest_per_code(hits)


def fc_candidates_needing_sr(
    scores: list, catalog: dict | None = None, limit: int = RETRO_MAX_ATTR_CALLS
) -> list[dict]:
    """FCs con mods que cambian el SR y sin SR oficial: los que el retroactivo podría completar."""
    mins = [float(a["rule"]["min_stars"]) for a in active_achievements(catalog) if a["rule"]["type"] == "fc_stars"]
    if not mins:
        return []
    out = [s for s in scores or [] if is_full_combo(s) and play_stars(s) is None]
    out.sort(key=lambda s: _float((s.get("beatmap") or {}).get("difficulty_rating")) or 0.0, reverse=True)
    return out[:limit]


# -- coach (sección 13.2): solo replays verificados ------------------------------------------
def evaluate_coach(
    ev: dict, history: list[dict], evidence_data: dict, catalog: dict | None = None, when: str | None = None
) -> list[dict]:
    """Logros del coach. El que llama ya comprobó: nivel completo, replay propio y puntaje que existe en osu!.

    `history`: análisis previos del usuario (sin este), con `stars`, `ur_real` y `stats` (hits, misses...).
    """
    m = ev.get("metrics") or {}
    st = m.get("timing") or {}
    ur, n = st.get("ur"), int(st.get("n") or 0)
    stars = ev.get("stars")
    out = []
    for a in coach_achievements(catalog):
        r, t = a["rule"], a["rule"]["type"]
        if t == "coach_first":
            out.append(_hit(a["code"], None, evidence_data, when))
        elif t == "coach_ur_below" and ur is not None and stars is not None:
            if ur < float(r["max_ur"]) and stars >= float(r["min_stars"]) and n >= int(r["min_hits"]):
                out.append(_hit(a["code"], round(ur, 1), {**evidence_data, "ur": round(ur, 1), "stars": stars}, when))
        elif t == "coach_ur_record" and ur is not None and stars is not None and n >= int(r["min_hits"]):
            band = float(r["band_stars"])
            prev = [
                float(h["ur_real"])
                for h in history or []
                if h.get("ur_real") is not None
                and h.get("stars") is not None
                and abs(float(h["stars"]) - stars) <= band
                and int((h.get("stats") or {}).get("hits") or 0) >= int(r["min_hits"])
            ]
            if len(prev) >= int(r["min_previous"]) and ur < min(prev):
                out.append(
                    _hit(a["code"], round(ur, 1), {**evidence_data, "ur": round(ur, 1), "previous": len(prev)}, when)
                )
        elif t == "coach_no_bias" and n >= int(r["min_hits"]) and st.get("ci95"):
            lo, hi = st["ci95"]
            lim = float(r["max_abs_ci_ms"])
            if -lim <= lo and hi <= lim:
                worst = max(abs(lo), abs(hi))
                out.append(
                    _hit(a["code"], round(worst, 1), {**evidence_data, "ci95": [round(lo, 1), round(hi, 1)]}, when)
                )
        elif t == "coach_alternation":
            alt = m.get("stream_alternation") or {}
            if (
                alt.get("ratio") is not None
                and int(alt.get("notes") or 0) >= int(r["min_stream_notes"])
                and alt["ratio"] >= float(r["min_ratio"])
            ):
                out.append(
                    _hit(a["code"], round(100 * alt["ratio"], 1), {**evidence_data, "stream_notes": alt["notes"]}, when)
                )
        elif t == "coach_aim_over_halved":
            window = int(r["window"])
            misses = m.get("misses") or []
            prev = [h for h in history or [] if int((h.get("stats") or {}).get("misses_classified") or 0) > 0][:window]
            if len(prev) >= window and misses:
                shares = sorted(
                    int(h["stats"].get("aim_over") or 0) / int(h["stats"]["misses_classified"]) for h in prev
                )
                median = shares[len(shares) // 2]
                share = sum(1 for x in misses if x["type"] == "aim_over") / len(misses)
                if median > 0 and share <= median / 2:
                    out.append(
                        _hit(
                            a["code"],
                            round(100 * share, 1),
                            {**evidence_data, "median_prev": round(100 * median, 1)},
                            when,
                        )
                    )
    return out


# -- presentación (textos) --------------------------------------------------------
def name(code: str, lang: str) -> str:
    from ui.locales import t

    return t(f"ach.{code}.name", lang)


def description(code: str, lang: str) -> str:
    from ui.locales import t

    return t(f"ach.{code}.desc", lang)


def unlocked_line(codes: list[str], lang: str) -> str | None:
    """La línea 'Logro: <nombre>' que se agrega a la tarjeta (sin mensajes aparte ni pings)."""
    if not codes:
        return None
    from ui.locales import t

    return t("ach.card_line", lang, names=", ".join(name(c, lang) for c in codes))


def format_value(code: str, value, catalog: dict | None = None) -> str:
    a = by_code(catalog).get(code)
    if value is None or a is None:
        return ""
    t = a["rule"]["type"]
    try:
        if t in ("total_pp", "play_pp"):
            return f"{float(value):,.0f}pp"
        if t == "global_rank":
            return f"#{int(value):,}"
        if t == "fc_stars":
            return f"{float(value):.2f}★"
        if t in ("near_fail_count", "fail_completion"):
            return f"{float(value):.1f}%" if t == "fail_completion" else f"{int(value)}"
        if t in ("usage_days", "usage_streak", "usage_distinct"):
            return f"{int(value)}"
        if t in ("coach_ur_below", "coach_ur_record"):
            return f"UR {float(value):.0f}"
        if t == "coach_no_bias":
            return f"±{float(value):.1f} ms"
        if t == "coach_alternation":
            return f"{float(value):.0f}%"
        if t == "coach_first":
            return ""
        return f"{value}"
    except (TypeError, ValueError):
        return ""


# -- con BD -------------------------------------------------------------------
class OsuAchievementService:
    def __init__(self, repo=None, milestone_repo=None, catalog: dict | None = None):
        self._custom_repo = repo is not None
        self._usage = None
        if repo is None:
            from database.repositories.osu_achievement_repository import osu_achievements

            repo = osu_achievements
        self.repo = repo
        self._milestone_repo = milestone_repo
        self.catalog = catalog
        self._rarity: TTLCache = TTLCache(maxsize=16, ttl=RARITY_TTL_SEC)

    @property
    def milestone_repo(self):
        if self._milestone_repo is None:
            from database.repositories.osu_milestone_repository import osu_milestones

            self._milestone_repo = osu_milestones
        return self._milestone_repo

    @property
    def usage(self):
        """Logros "Con Dalet" (comparten tabla; con un repo inyectado, usan ese mismo repo)."""
        if self._usage is None:
            from services.dalet_usage import DaletUsageService, get_usage_service

            self._usage = (
                DaletUsageService(repo=self.repo, milestone_repo=self._milestone_repo, catalog=self.catalog)
                if self._custom_repo
                else get_usage_service()
            )
        return self._usage

    @staticmethod
    async def _allowed(user_id: int, server_id) -> bool:
        try:
            from services.privacy_service import privacy

            return await privacy.can_store(user_id, server_id)
        except Exception:
            return False

    async def _gate(self, osu_repo, user_id, server_id, queried_username, server) -> bool:
        from services.osu_milestones import OsuMilestoneService

        if not await OsuMilestoneService.is_own_account(osu_repo, user_id, queried_username, server):
            return False
        return await self._allowed(user_id, server_id)

    async def _unlock_all(self, user_id, server_id, mode, hits, source: str, remember: bool) -> list[str]:
        """Guarda los logros nuevos; devuelve sus códigos. `remember` crea el hito de Spec-029."""
        new_codes = []
        for h in hits:
            ok = await self.repo.unlock(
                user_id,
                mode,
                h["code"],
                h.get("value"),
                h.get("evidence") or {},
                source,
                server_id,
                h["unlocked_at"],
            )
            if ok:
                new_codes.append(h["code"])
        if new_codes:
            total = await self.repo.count_for_user(user_id, mode)
            for h in evaluate_meta(total, self.catalog):
                if await self.repo.unlock(
                    user_id, mode, h["code"], h["value"], h["evidence"], source, server_id, h["unlocked_at"]
                ):
                    new_codes.append(h["code"])
        if remember:
            for code in new_codes:
                try:
                    hit = next((h for h in hits if h["code"] == code), {})
                    await self.milestone_repo.add(
                        user_id,
                        server_id,
                        mode,
                        "achievement",
                        hit.get("value"),
                        f"achievement: unlocked '{name(code, 'en')}'",
                        (hit.get("evidence") or {}).get("score_id"),
                    )
                except Exception as e:
                    logger.debug(f"[Spec-032] no se pudo crear el hito del logro {code}: {e}")
        if new_codes:
            logger.info(f"[Spec-032] {user_id} desbloqueó {new_codes} ({source})")
        return new_codes

    async def _near_fail(self, user_id, mode, play) -> list[dict]:
        a = near_fail_rule(self.catalog)
        if a is None or not counts_as_near_fail(play, a["rule"]):
            return []
        state = await self.repo.get_state(user_id, mode, "near_fail")
        try:
            data = json.loads(state) if state else {}
        except ValueError:
            data = {}
        ids = list(data.get("ids") or [])
        key = score_key(play)
        if key in ids:
            return []
        ids = (ids + [key])[-NEAR_FAIL_KEEP_IDS:]
        count = int(data.get("count") or 0) + 1
        await self.repo.set_state(user_id, mode, "near_fail", json.dumps({"count": count, "ids": ids}))
        if count >= int(a["rule"]["count"]):
            return [_hit(a["code"], count, {**evidence(play), "count": count}, score_date(play))]
        return []

    async def observe_play(
        self, osu_repo, user_id, server_id, queried_username, server, mode, play, user_data
    ) -> list[str]:
        """/recent: la jugada mostrada + estadísticas del perfil que ya vinieron con la tarjeta."""
        if not await self._gate(osu_repo, user_id, server_id, queried_username, server):
            return []
        hits = evaluate_play(play, self.catalog) + await self._near_fail(user_id, mode, play)
        hits += evaluate_stats((user_data or {}).get("statistics") or {}, self.catalog)
        return await self._unlock_all(user_id, server_id, mode, hits, "api", remember=True)

    async def observe_top(
        self, osu_repo, user_id, server_id, queried_username, server, mode, scores, user_data
    ) -> list[str]:
        """/top: todo el top 100 que ya se pidió. Cada logro con la fecha de la jugada más antigua que lo cumple."""
        if not await self._gate(osu_repo, user_id, server_id, queried_username, server):
            return []
        hits = []
        for s in scores or []:
            hits.extend(evaluate_play(s, self.catalog))
        hits = earliest_per_code(hits) + evaluate_stats((user_data or {}).get("statistics") or {}, self.catalog)
        return await self._unlock_all(user_id, server_id, mode, hits, "api", remember=True)

    async def observe_stats(self, osu_repo, user_id, server_id, queried_username, server, mode, user_data) -> list[str]:
        """/op: solo pp total y rank global."""
        if not await self._gate(osu_repo, user_id, server_id, queried_username, server):
            return []
        hits = evaluate_stats((user_data or {}).get("statistics") or {}, self.catalog)
        return await self._unlock_all(user_id, server_id, mode, hits, "api", remember=True)

    async def observe_coach(
        self, user_id, server_id, ev: dict, history: list[dict], evidence_data: dict, when: str | None = None
    ) -> list[str]:
        """/coach: el servicio del coach ya verificó nivel completo, replay propio y puntaje en osu!."""
        if not await self._allowed(user_id, server_id):
            return []
        hits = evaluate_coach(ev, history, evidence_data, self.catalog, when)
        return await self._unlock_all(user_id, server_id, "osu", hits, "replay", remember=True)

    async def needs_backfill(self, user_id: int, mode: str) -> bool:
        return not await self.repo.get_state(user_id, mode, "retro_done")

    async def backfill(
        self, osu_service, analytics_repo, user_id, server_id, mode, osu_user_id, stats: dict | None = None
    ) -> list[str]:
        """Retroactivo, UNA vez por usuario y modo: top plays (1 llamada) + snapshots de OsuHistory.

        Lo llama /achievements solo cuando ves tus propios logros con tu cuenta de Bancho vinculada.
        """
        if not osu_user_id or not await self._allowed(user_id, server_id):
            return []
        if await self.repo.get_state(user_id, mode, "retro_done"):
            return []
        # Se marca antes de llamar: si la API falla, no se reintenta en bucle con cada /achievements.
        await self.repo.set_state(user_id, mode, "retro_done", now_str())
        hits = []
        try:
            scores = await osu_service.get_user_best_scores(int(osu_user_id), mode, limit=RETRO_TOP_LIMIT) or []
        except Exception as e:
            logger.warning(f"[Spec-032] retroactivo: no se pudo leer el top de {osu_user_id}: {e}")
            scores = []
        candidates = fc_candidates_needing_sr(scores, self.catalog)
        if candidates and hasattr(osu_service, "get_beatmap_attributes"):
            ruleset = {"osu": 0, "taiko": 1, "fruits": 2, "mania": 3}.get(mode, 0)
            for s in candidates:
                try:
                    attrs = await osu_service.get_beatmap_attributes(
                        (s.get("beatmap") or {}).get("id"),
                        ruleset_id=ruleset,
                        mods=mod_acronyms(s.get("mods")),
                    )
                    if attrs and attrs.get("star_rating"):
                        s["official_sr"] = attrs["star_rating"]
                except Exception:
                    pass
        for s in scores:
            hits.extend(evaluate_play(s, self.catalog))
        hits = earliest_per_code(hits)
        try:
            history = await analytics_repo.get_osu_progress(user_id, mode=mode, limit=1000) if analytics_repo else []
        except Exception:
            history = []
        hits += evaluate_history(history, self.catalog)
        if stats:
            done = {h["code"] for h in hits}
            hits += [h for h in evaluate_stats(stats, self.catalog) if h["code"] not in done]
        return await self._unlock_all(user_id, server_id, mode, hits, "retro", remember=False)

    async def rarity_data(self, mode: str) -> tuple[dict[str, float], int]:
        """(% de jugadores vinculados a Dalet que tienen cada logro, cuántos vinculados hay). Cacheado 1 h."""
        cached = self._rarity.get(mode)
        if cached is not None:
            return cached
        try:
            counts = await self.repo.code_counts(mode)
            players = await self.repo.linked_players()
        except Exception:
            counts, players = {}, 0
        out = {code: round(100.0 * n / players, 1) for code, n in counts.items()} if players else {}
        self._rarity[mode] = (out, int(players or 0))
        return self._rarity[mode]

    async def rarity(self, mode: str) -> dict[str, float]:
        return (await self.rarity_data(mode))[0]

    async def summary(self, user_id: int, mode: str | None, include_osu: bool = True) -> dict:
        """Lo que necesita la tarjeta de /achievements: los de osu! del modo + los de "Con Dalet".

        `include_osu=False` (sin cuenta vinculada): solo la categoría "Con Dalet".
        """
        from services.dalet_usage import usage_achievements

        usage = self.usage
        rows = await self.repo.list_for_user(user_id, mode) if include_osu else []
        usage_rows = await usage.rows(user_id)
        all_rows = rows + usage_rows
        unlocked = {r["code"]: r for r in all_rows}
        visible = (active_achievements(self.catalog) if include_osu else []) + usage_achievements(self.catalog)
        osu_rarity, players = await self.rarity_data(mode) if include_osu else ({}, 0)
        usage_rarity, users = await usage.rarity_data()
        rarity = dict(osu_rarity)
        rarity.update(usage_rarity)
        return {
            "unlocked": unlocked,
            "visible": visible,
            "total": len(visible),
            "count": sum(1 for a in visible if a["code"] in unlocked),
            "latest": max(all_rows, key=lambda r: r["unlocked_at"]) if all_rows else None,
            "rarity": rarity,
            # Base de cada %: los de osu! sobre vinculados, los de "Con Dalet" sobre usuarios.
            "rarity_population": {"api": players, "usage": users},
        }


_shared: OsuAchievementService | None = None


def get_achievement_service() -> OsuAchievementService:
    global _shared
    if _shared is None:
        _shared = OsuAchievementService()
    return _shared
