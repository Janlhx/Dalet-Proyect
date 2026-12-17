"""Spec-029: detectar hitos de osu! y dárselos a Dalet para que se acuerde.

Solo se observan las jugadas de TU cuenta vinculada de Bancho (como el snapshot de `_maybe_snapshot`),
y solo con datos que el comando ya pidió a la API: cero llamadas extra a osu!.

Las funciones `detect_*` son puras (sin BD ni Discord) para poder probarlas solas.
`observe_*` aplica privacidad, cuenta propia y guarda con el repositorio.
`context_line()` arma la línea que se inyecta en el chat cuando le hablas.
"""

import logging
import time
from datetime import datetime, timezone

from cachetools import TTLCache

from services.osu_voice import play_facts

logger = logging.getLogger("dalet.services.osu_milestones")

RANK_MARKS = (1_000_000, 500_000, 200_000, 100_000, 50_000, 20_000, 10_000, 5_000, 2_000, 1_000, 500, 100)
NEAR_MISS_COMPLETION = 90.0
NEAR_MISS_MIN_STARS = 4.0
TOP_PLAY_POSITION = 5
RECENT_TOP_DAYS = 7
INJECT_DAYS = 14
INJECT_COOLDOWN_SEC = 24 * 3600


def _map_label(f: dict) -> str:
    mods = f" {f['mods']}" if f.get("mods") and f["mods"] != "NM" else ""
    return f"{f.get('title') or 'a map'} [{f.get('version') or '?'}]{mods}"


def _age_days(iso: str) -> float | None:
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - dt).total_seconds() / 86400
    except ValueError:
        return None


# -- detección pura -----------------------------------------------------------
def detect_from_recent(play: dict, mode: str, top_info: dict | None) -> list[dict]:
    """Hitos de una jugada reciente. `top_info` = {'pps': [...], 'top1_id': id} del top cacheado."""
    f = play_facts(play, mode)
    out = []
    if not f["passed"]:
        if f["completion"] >= NEAR_MISS_COMPLETION and f["stars"] >= NEAR_MISS_MIN_STARS:
            out.append(
                {
                    "kind": "near_miss",
                    "value": f["completion"],
                    "score_id": f["score_id"],
                    "detail": f"near_miss: failed {_map_label(f)} at {f['completion']:.1f}% ({f['stars']:.2f} stars)",
                }
            )
        return out
    if f["pp"] is None or not top_info or not top_info.get("pps"):
        return out
    pps = top_info["pps"]
    if f["pp"] > pps[0] and f["score_id"] != top_info.get("top1_id"):
        out.append(
            {
                "kind": "pp_record",
                "value": f["pp"],
                "score_id": f["score_id"],
                "detail": f"pp_record: new #1, {f['pp']:.0f}pp on {_map_label(f)}",
            }
        )
    elif f["pp"] >= pps[min(TOP_PLAY_POSITION, len(pps)) - 1]:
        out.append(
            {
                "kind": "top_play",
                "value": f["pp"],
                "score_id": f["score_id"],
                "detail": f"top_play: {f['pp']:.0f}pp on {_map_label(f)}, into their top {TOP_PLAY_POSITION}",
            }
        )
    return out


def detect_from_top(scores: list, mode: str, last_record_score_id=None) -> list[dict]:
    """Hitos del top 100 ordenado por pp: jugadas nuevas (≤7 días) en el top 5 y un #1 nuevo."""
    ranked = sorted([s for s in scores or [] if s.get("pp") is not None], key=lambda s: float(s["pp"]), reverse=True)
    out = []
    for pos, s in enumerate(ranked[:TOP_PLAY_POSITION], start=1):
        age = _age_days(s.get("ended_at") or s.get("created_at") or "")
        if age is None or age > RECENT_TOP_DAYS:
            continue
        f = play_facts(s, mode)
        if pos == 1 and f["score_id"] != last_record_score_id:
            out.append(
                {
                    "kind": "pp_record",
                    "value": f["pp"],
                    "score_id": f["score_id"],
                    "detail": f"pp_record: new #1, {f['pp']:.0f}pp on {_map_label(f)}",
                }
            )
        else:
            out.append(
                {
                    "kind": "top_play",
                    "value": f["pp"],
                    "score_id": f["score_id"],
                    "detail": f"top_play: {f['pp']:.0f}pp on {_map_label(f)}, #{pos} in their top",
                }
            )
    return out


def rank_mark(rank) -> int | None:
    """La marca redonda más exigente que ya alcanzó este rank (p. ej. 9.842 → 10.000)."""
    try:
        rank = int(rank)
    except (TypeError, ValueError):
        return None
    if rank <= 0:
        return None
    reached = [m for m in RANK_MARKS if rank <= m]
    return min(reached) if reached else None


def detect_from_stats(old_rank, new_rank, old_pp, new_pp, last_rank_mark=None, last_pp_mark=None) -> list[dict]:
    out = []
    new_mark, old_mark = rank_mark(new_rank), rank_mark(old_rank)
    if new_mark and old_rank and (old_mark is None or new_mark < old_mark):
        if last_rank_mark is None or new_mark < last_rank_mark:
            out.append(
                {
                    "kind": "rank_jump",
                    "value": new_mark,
                    "score_id": None,
                    "detail": f"rank_jump: global rank {int(new_rank):,} (passed {new_mark:,})",
                }
            )
    try:
        old_k, new_k = int(float(old_pp or 0) // 1000), int(float(new_pp or 0) // 1000)
    except (TypeError, ValueError):
        old_k = new_k = 0
    if old_pp and new_k > old_k and new_k > 0:
        mark = new_k * 1000
        if last_pp_mark is None or mark > last_pp_mark:
            out.append(
                {
                    "kind": "pp_mark",
                    "value": mark,
                    "score_id": None,
                    "detail": f"pp_mark: reached {mark:,}pp total",
                }
            )
    return out


# -- con BD -------------------------------------------------------------------
class OsuMilestoneService:
    def __init__(self, repo=None):
        if repo is None:
            from database.repositories.osu_milestone_repository import osu_milestones

            repo = osu_milestones
        self.repo = repo
        self._last_injected: TTLCache = TTLCache(maxsize=5000, ttl=INJECT_COOLDOWN_SEC)

    @staticmethod
    async def _allowed(user_id: int, server_id) -> bool:
        try:
            from services.privacy_service import privacy

            return await privacy.can_store(user_id, server_id)
        except Exception:
            return False

    @staticmethod
    async def is_own_account(osu_repo, discord_id: int, queried_username: str, server: str) -> bool:
        if server != "bancho" or osu_repo is None or not queried_username:
            return False
        try:
            linked = await osu_repo.get_linked_username(discord_id, server="bancho")
        except Exception:
            return False
        return bool(linked) and linked.lower() == str(queried_username).lower()

    async def _save(self, user_id, server_id, mode, items) -> int:
        saved = 0
        for it in items:
            if await self.repo.add(
                user_id, server_id, mode, it["kind"], it.get("value"), it["detail"], it.get("score_id")
            ):
                saved += 1
        return saved

    async def observe_stats(self, osu_repo, user_id, server_id, mode, user_data) -> int:
        """Compara el rank/pp de ahora con el cacheado en OsuAccounts (el del último /op)."""
        stats = (user_data or {}).get("statistics") or {}
        try:
            cached = await osu_repo.get_cached_stats(user_id, mode) if hasattr(osu_repo, "get_cached_stats") else None
        except Exception:
            cached = None
        if not cached:
            return 0
        last_rank = await self.repo.last_of_kind(user_id, "rank_jump", mode)
        last_pp = await self.repo.last_of_kind(user_id, "pp_mark", mode)
        items = detect_from_stats(
            cached.get("global_rank"),
            stats.get("global_rank"),
            cached.get("pp"),
            stats.get("pp"),
            last_rank["value"] if last_rank else None,
            last_pp["value"] if last_pp else None,
        )
        return await self._save(user_id, server_id, mode, items)

    async def observe_recent(
        self, osu_repo, user_id, server_id, queried_username, server, mode, play, user_data, top_info
    ) -> int:
        if not await self.is_own_account(osu_repo, user_id, queried_username, server):
            return 0
        if not await self._allowed(user_id, server_id):
            return 0
        saved = await self._save(user_id, server_id, mode, detect_from_recent(play, mode, top_info))
        return saved + await self.observe_stats(osu_repo, user_id, server_id, mode, user_data)

    async def observe_top(self, osu_repo, user_id, server_id, queried_username, server, mode, scores, user_data) -> int:
        if not await self.is_own_account(osu_repo, user_id, queried_username, server):
            return 0
        if not await self._allowed(user_id, server_id):
            return 0
        last = await self.repo.last_of_kind(user_id, "pp_record", mode)
        saved = await self._save(
            user_id, server_id, mode, detect_from_top(scores, mode, last["score_id"] if last else None)
        )
        return saved + await self.observe_stats(osu_repo, user_id, server_id, mode, user_data)

    # -- para el chat --------------------------------------------------------
    async def context_line(
        self, user_id: int, server_id, user_name: str, message_is_osu: bool, now: float | None = None
    ) -> str | None:
        """Una línea con hitos recientes para el contexto del chat (solo menciones directas)."""
        if not user_id:
            return None
        now = time.time() if now is None else now
        try:
            rows = await self.repo.recent_for_user(user_id, server_id, days=INJECT_DAYS, limit=3)
        except Exception as e:
            logger.debug(f"No se pudieron leer hitos de osu!: {e}")
            return None
        if not rows:
            return None
        if message_is_osu:
            chosen = rows[:3]
        else:
            last = self._last_injected.get(user_id)
            if last is not None and now - last < INJECT_COOLDOWN_SEC:
                return None
            fresh = [r for r in rows if not r.get("surfaced_at")]
            if not fresh:
                return None
            chosen = fresh[:1]
            self._last_injected[user_id] = now
        for r in chosen:
            if not r.get("surfaced_at"):
                try:
                    await self.repo.mark_surfaced(r["id"])
                except Exception:
                    pass
        parts = []
        for r in chosen:
            age = _age_days(str(r.get("created_at") or "").replace(" ", "T"))
            when = f" (hace {int(age)} días)" if age and age >= 1 else " (hoy)"
            parts.append(f"{r['detail']}{when}")
        return f"[osu! de {user_name}, reciente] " + " | ".join(parts) + ". Puedes sacarlo si encaja; si no, ignóralo."


_shared: OsuMilestoneService | None = None


def get_milestone_service() -> OsuMilestoneService:
    """Instancia compartida (se crea al primer uso)."""
    global _shared
    if _shared is None:
        _shared = OsuMilestoneService()
    return _shared
