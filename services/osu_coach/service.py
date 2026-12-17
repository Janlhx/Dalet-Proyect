"""Servicio del coach de replays (Spec-032, fase 1): lo que corre `/coach` y `d.coach`.

Orden (sección 4):
1. Tamaño <= 3 MB (el comando ya lo miró antes de descargar), caché por hash del replay (24 h).
2. Topes diarios (`ai_budget.coach_block`): 5 por usuario y 50 por servidor, guardados en AiUsageDaily
   (sin tope para el dueño del bot ni en DALET_ENV=dev; el cooldown sigue).
3. Un análisis a la vez en todo el bot (`asyncio.Semaphore(1)`), con cola máxima de 3.
4. Lectura segura del .osr y simulación en `asyncio.to_thread` con 20 s de timeout (fuera del event loop).
5. Mapa por MD5 con el cliente compartido de osu! (`OsuService._request`, limitador y Retry-After) y
   descarga del .osu con verificación del MD5.
6. Hechos -> comentario de Dalet validado (`commentary.comment`) -> tarjeta.
7. Si el replay es tuyo (nombre o UserID de lazer = tu cuenta de Bancho vinculada) y la privacidad lo
   permite: se guardan las métricas (nunca el replay) y, con nivel completo y el puntaje encontrado en
   osu!, se revisan los logros del coach (sección 13.2).
"""

import asyncio
import hashlib
import logging
import time
from dataclasses import dataclass, field

from cachetools import TTLCache

from services.osu_coach import commentary, engine
from services.osu_coach import facts as fmod
from services.osu_coach.engine import CoachInputError
from services.osu_coach.osr import MAX_FILE_BYTES

logger = logging.getLogger("dalet.services.osu_coach")

ANALYSIS_TIMEOUT = 20.0
QUEUE_MAX = 3
CACHE_TTL = 24 * 3600


class CoachBusy(Exception):
    """La cola está llena."""


class CoachLimit(Exception):
    def __init__(self, scope: str):
        super().__init__(scope)
        self.scope = scope  # "user" | "server"


@dataclass
class CoachReport:
    ev: dict
    payload: dict
    beatmap: dict
    replay_hash: str
    comment: str = ""
    comment_source: str = "template"
    strengths: list = field(default_factory=list)
    history: dict | None = None
    own: bool = False
    saved: bool = False
    achievements: list = field(default_factory=list)
    score_verified: bool | None = None
    cached: bool = False


def _mods_key(mods) -> frozenset:
    out = set()
    for m in mods or []:
        if isinstance(m, dict):
            m = m.get("acronym")
        m = str(m or "").upper()
        if m and m not in ("CL", "NM"):
            out.add("DT" if m == "NC" else m)
    return frozenset(out)


def score_matches(score: dict, ev: dict) -> bool:
    """¿Este puntaje de osu! es el del replay? Mismos mods, 300/100/50/miss y combo (sección 13.2)."""
    st = score.get("statistics") or {}

    def g(old, new):
        v = st.get(old)
        return int(v if v is not None else st.get(new) or 0)

    c = ev["counts"]
    same_counts = (g("count_300", "great"), g("count_100", "ok"), g("count_50", "meh"), g("count_miss", "miss")) == (
        c["300"],
        c["100"],
        c["50"],
        c["miss"],
    )
    return (
        same_counts
        and int(score.get("max_combo") or 0) == int(ev["max_combo"])
        and _mods_key(score.get("mods")) == _mods_key(ev.get("mods"))
    )


def history_stats(ev: dict) -> dict:
    """Lo que se guarda en StatsJson: lo que hace falta para comparar y para los logros. Sin el replay."""
    m = ev.get("metrics") or {}
    st = m.get("timing") or {}
    misses = m.get("misses") or []
    alt = m.get("stream_alternation") or {}
    return {
        "hits": st.get("n"),
        "bias": m.get("bias"),
        "ci95": [round(x, 2) for x in st["ci95"]] if st.get("ci95") else None,
        "thirds_ur": [round(t["ur"], 1) if t.get("ur") is not None else None for t in m.get("thirds") or []],
        "misses_classified": len(misses),
        "aim_over": sum(1 for x in misses if x["type"] == "aim_over"),
        "miss_types": fmod.miss_type_counts(misses),
        "stream_alternation": round(alt["ratio"], 3) if alt.get("ratio") is not None else None,
        "alternation": round(m["keys"]["alternation"], 3)
        if (m.get("keys") or {}).get("alternation") is not None
        else None,
        "engine": ev.get("engine"),
    }


class CoachService:
    def __init__(self, osu_service=None, nlp_service=None, repo=None, achievements=None):
        self.osu = osu_service
        self.nlp = nlp_service
        self._repo = repo
        self._achievements = achievements
        self._sem = asyncio.Semaphore(1)
        self._waiting = 0
        self._ev_cache: TTLCache = TTLCache(maxsize=256, ttl=CACHE_TTL)  # hash -> (ev, beatmap)
        self._report_cache: TTLCache = TTLCache(maxsize=512, ttl=CACHE_TTL)  # (hash, user, lang) -> report
        self._map_cache: TTLCache = TTLCache(maxsize=128, ttl=CACHE_TTL)  # md5 -> (beatmap, text)
        self.stats = {"analyses": 0, "full": 0, "timing": 0, "global": 0, "ms": []}

    @property
    def repo(self):
        if self._repo is None:
            from database.repositories.osu_coach_repository import osu_coach_repo

            self._repo = osu_coach_repo
        return self._repo

    @property
    def achievements(self):
        if self._achievements is None:
            from services.osu_achievements import get_achievement_service

            self._achievements = get_achievement_service()
        return self._achievements

    # -- mapa -------------------------------------------------------------------------
    async def fetch_map(self, md5: str) -> tuple[dict, str]:
        if md5 in self._map_cache:
            return self._map_cache[md5]
        if self.osu is None:
            raise CoachInputError("map_not_found")
        try:
            bm = await self.osu._get("beatmaps/lookup", params={"checksum": md5})
        except Exception as e:
            status = getattr(getattr(e, "response", None), "status_code", None)
            if status in (404, 422):
                raise CoachInputError("map_not_found") from e
            raise
        bid = (bm or {}).get("id")
        if not bid:
            raise CoachInputError("map_not_found")
        if (bm.get("mode") or "osu") != "osu":
            raise CoachInputError("mode")
        raw = await self.osu.get_osu_file_bytes(int(bid))
        if not raw:
            raise CoachInputError("map_download")
        if hashlib.md5(raw).hexdigest() != md5:
            raise CoachInputError("map_changed")
        text = raw.decode("utf-8", errors="replace")
        self._map_cache[md5] = (bm, text)
        return bm, text

    # -- cuenta propia ------------------------------------------------------------------
    async def own_account(self, osu_repo, user_id: int, ev: dict) -> tuple[bool, int | None]:
        """(es tuyo, tu osu user id). Nombre del replay o UserID de lazer = tu cuenta de Bancho vinculada."""
        if osu_repo is None:
            return False, None
        try:
            linked = await osu_repo.get_linked_username(user_id, server="bancho")
        except Exception:
            return False, None
        if not linked:
            return False, None
        name_match = str(linked).lower() == str(ev.get("player") or "").lower()
        if not name_match and not ev.get("lazer_user_id"):
            return False, None
        osu_id = None
        try:
            user = await self.osu.get_user(linked, "osu") if self.osu else None
            osu_id = int((user or {}).get("id") or 0) or None
        except Exception:
            osu_id = None
        if name_match:
            return True, osu_id
        return bool(osu_id and int(ev["lazer_user_id"]) == osu_id), osu_id

    # -- principal ---------------------------------------------------------------------
    async def analyze(
        self, data: bytes, *, user_id: int, server_id: int | None, lang: str, osu_repo=None, exempt: bool = False
    ) -> CoachReport:
        if len(data) > MAX_FILE_BYTES:
            raise CoachInputError("too_big")
        h = hashlib.sha256(data).hexdigest()
        rkey = (h, int(user_id), lang)
        if rkey in self._report_cache:
            rep = self._report_cache[rkey]
            rep.cached = True
            return rep
        cached = self._ev_cache.get(h)
        if cached is None:
            from services.ai_budget import ai_budget

            block = ai_budget.coach_block(exempt=exempt)
            if block:
                raise CoachLimit(block)
            if self._sem.locked() and self._waiting >= QUEUE_MAX:
                raise CoachBusy()
            self._waiting += 1
            try:
                await self._sem.acquire()
            finally:
                self._waiting -= 1
            try:
                cached = await self._run_engine(data)
            finally:
                self._sem.release()
            self._ev_cache[h] = cached
            ai_budget.record_coach()
        ev, bm = cached
        report = await self._finish(ev, bm, h, user_id=user_id, server_id=server_id, lang=lang, osu_repo=osu_repo)
        self._report_cache[rkey] = report
        return report

    async def _run_engine(self, data: bytes) -> tuple[dict, dict]:
        t0 = time.perf_counter()
        try:
            info = await asyncio.wait_for(asyncio.to_thread(engine.inspect, data), timeout=ANALYSIS_TIMEOUT)
            bm, text = await self.fetch_map(info.beatmap_md5)
            left = max(1.0, ANALYSIS_TIMEOUT - (time.perf_counter() - t0))
            ev = await asyncio.wait_for(asyncio.to_thread(engine.evaluate, info, text), timeout=left)
        except asyncio.TimeoutError as e:
            raise CoachInputError("timeout") from e
        ms = (time.perf_counter() - t0) * 1000
        self.stats["analyses"] += 1
        self.stats[ev["level"]] = self.stats.get(ev["level"], 0) + 1
        self.stats["ms"] = (self.stats["ms"] + [ms])[-200:]
        logger.info(
            f"[Spec-032] coach: {ev['engine']} nivel={ev['level']} sim={ev['sim_counts']} replay={ev['counts']} "
            f"{ms:.0f} ms"
        )
        return ev, bm

    async def _finish(self, ev, bm, h, *, user_id, server_id, lang, osu_repo) -> CoachReport:
        from services.privacy_service import privacy

        own, osu_id = await self.own_account(osu_repo, user_id, ev)
        can_store = False
        if own:
            try:
                can_store = await privacy.can_store(user_id, server_id)
            except Exception:
                can_store = False
        history_rows = []
        if own and can_store:
            try:
                history_rows = [r for r in await self.repo.history(user_id) if r.get("replay_hash") != h]
            except Exception as e:
                logger.warning(f"[Spec-032] no se pudo leer el historial del coach: {e}")
        hist = fmod.history_compare(ev, history_rows) if own and can_store else None
        payload = fmod.build(ev, hist, history_rows)
        text, source = await commentary.comment(self.nlp, payload, lang, ev.get("player") or "player")
        report = CoachReport(
            ev=ev,
            payload=payload,
            beatmap=bm or {},
            replay_hash=h,
            comment=text,
            comment_source=source,
            strengths=fmod.strengths(ev, hist),
            history=hist,
            own=own,
        )
        if own and can_store and ev["level"] != "global":
            try:
                report.saved = await self.repo.save(
                    {
                        "user_id": user_id,
                        "osu_user_id": osu_id,
                        "beatmap_id": (bm or {}).get("id"),
                        "beatmap_md5": ev["beatmap_md5"],
                        "replay_hash": h,
                        "mods": "".join(ev.get("mods") or []) or "NM",
                        "clock_rate": ev.get("rate"),
                        "stars": ev.get("stars"),
                        "played_at": None,
                        "level": ev["level"],
                        "acc": ev.get("accuracy"),
                        "misses": ev["counts"]["miss"],
                        "ur_real": round(ev["metrics"]["timing"]["ur"], 2)
                        if (ev["metrics"].get("timing") or {}).get("ur") is not None
                        else None,
                        "mean_error": round(ev["metrics"]["timing"]["mean"], 2)
                        if (ev["metrics"].get("timing") or {}).get("mean") is not None
                        else None,
                        "stats": history_stats(ev),
                        "engine_version": ev.get("engine_version"),
                    }
                )
            except Exception as e:
                logger.error(f"[Spec-032] no se pudo guardar el análisis del coach: {e}", exc_info=e)
        if own and can_store and ev["level"] == "full" and osu_id and (bm or {}).get("id") and report.saved:
            report.achievements, report.score_verified = await self._coach_achievements(
                ev,
                bm,
                h,
                user_id,
                server_id,
                osu_id,
                history_rows,
            )
        return report

    async def _coach_achievements(self, ev, bm, h, user_id, server_id, osu_id, history_rows):
        """Sección 13.2: solo si el puntaje existe en osu! (1 llamada a /beatmaps/{b}/scores/users/{u}/all)."""
        try:
            scores = await self.osu.get_user_beatmap_scores(int(bm["id"]), int(osu_id), mode="osu")
        except Exception as e:
            logger.warning(f"[Spec-032] coach: no se pudieron leer tus puntajes del mapa: {e}")
            return [], None
        match = next((s for s in scores or [] if score_matches(s, ev)), None)
        if match is None:
            return [], False
        from services.osu_achievements import score_date

        evidence_data = {
            "score_id": match.get("id") or match.get("best_id"),
            "beatmap_id": bm["id"],
            "mods": "".join(ev.get("mods") or []) or "NM",
            "replay_hash": h[:16],
        }
        try:
            codes = await self.achievements.observe_coach(
                user_id,
                server_id,
                ev,
                history_rows,
                evidence_data,
                when=score_date(match),
            )
        except Exception as e:
            logger.error(f"[Spec-032] coach: fallo al revisar logros: {e}", exc_info=e)
            codes = []
        return codes, True


_shared: CoachService | None = None


def get_coach_service(bot=None) -> CoachService:
    """Instancia compartida (una sola cola y un solo semáforo para todo el bot)."""
    global _shared
    if _shared is None:
        _shared = CoachService()
    if bot is not None:
        _shared.osu = _shared.osu or getattr(bot, "osu_service", None)
        _shared.nlp = _shared.nlp or getattr(bot, "nlp_service", None)
    return _shared
