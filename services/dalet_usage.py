"""Logros "Con Dalet": premian usar a Dalet (comandos y chat), no jugar mejor.

Cómo se cuenta (sin premiar el spam):
- Todo se mide en DÍAS UTC distintos (el mismo día que usa el presupuesto de IA), nunca en usos totales.
- Por usuario y clave se guarda una fila en `DaletUsageStats` (Turso): días distintos, racha actual,
  mejor racha y último día. Claves: 'any' (cualquier comando o chat), 'chat' (ella te respondió) y
  'cmd:<comando>' para los comandos de osu! (slash y prefijo comparten clave).
- Racha = días UTC seguidos. Si falta un día, vuelve a 1. Usarlo dos veces el mismo día no suma.
- Caché en memoria de (usuario, clave, día): después del primer uso del día, los demás no tocan la BD.

Por qué Turso y no CommandUsage: CommandUsage es SQLite local y Render la borra en cada deploy;
una racha de 7 días se perdería con cualquier push.

Los logros se guardan en `OsuAchievements` con Mode = 'dalet' (no dependen del modo de juego), así que
rareza, `/privacy me` y `forget_user` funcionan igual que con los de osu!.
"""

import logging
from datetime import date, datetime, timedelta, timezone

from cachetools import TTLCache

from database.repositories.osu_achievement_repository import USAGE_MODE

logger = logging.getLogger("dalet.services.dalet_usage")

RARITY_TTL_SEC = 3600

# Nombre que da command_telemetry (`/x` o `d.<qualified_name>`) -> clave de comando de osu!.
COMMAND_KEYS = {
    "/recent": "recent",
    "d.orecent": "recent",
    "d.recentpass": "recent",
    "/top": "top",
    "d.otop": "top",
    "d.recentbest": "top",
    "/op": "op",
    "d.op": "op",
    "/usercompare": "usercompare",
    "d.usercompare": "usercompare",
    "/skills": "skills",
    "d.skills": "skills",
    "/progress": "progress",
    "d.progress": "progress",
    "/rank": "rank",
    "d.rank": "rank",
    "/achievements": "achievements",
    "d.achievements": "achievements",
    "/firsts": "firsts",
    "d.op1s": "firsts",
    "/map": "map",
    "d.m": "map",
    "/compare": "compare",
    "d.c": "compare",
    "/recommend": "recommend",
    "d.rec": "recommend",
}
# /link no cuenta como comando de osu! distinto: solo dispara el logro "Cuenta vinculada".
LINK_COMMANDS = {"/link", "d.link"}


def command_key(command_name: str | None) -> str | None:
    return COMMAND_KEYS.get(str(command_name or ""))


def utc_day(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime("%Y-%m-%d")


def advance(row: dict | None, day: str) -> tuple[dict, bool]:
    """Suma el día `day` a la fila. Devuelve (fila, cambió). Mismo día = sin cambios."""
    if not row:
        return {"days": 1, "streak": 1, "best": 1, "last_day": day, "first_at": day}, True
    last = row.get("last_day")
    if last == day:
        return dict(row), False
    out = dict(row)
    try:
        consecutive = last is not None and date.fromisoformat(day) - date.fromisoformat(str(last)) == timedelta(days=1)
    except ValueError:
        consecutive = False
    out["streak"] = int(row.get("streak") or 0) + 1 if consecutive else 1
    out["days"] = int(row.get("days") or 0) + 1
    out["best"] = max(int(row.get("best") or 0), out["streak"])
    out["last_day"] = day
    out["first_at"] = row.get("first_at") or day
    return out, True


def usage_achievements(catalog: dict | None = None) -> list[dict]:
    from services.osu_achievements import load_catalog

    return [a for a in (catalog or load_catalog())["achievements"] if a.get("source") == "usage"]


def evaluate_usage(
    stats: dict, distinct_cmds: int | None = None, linked: bool = False, catalog: dict | None = None
) -> list[dict]:
    """Logros que cumplen las filas en `stats` ({clave: fila}). Pura: sin BD ni Discord.

    Solo mira las claves presentes; `distinct_cmds` None = no se sabe (no evalúa 'explorer').
    """
    out = []
    for a in usage_achievements(catalog):
        r = a["rule"]
        t = r["type"]
        row = stats.get(r.get("key")) if r.get("key") else None
        if t == "usage_first" and row:
            out.append({"code": a["code"], "value": None})
        elif t == "usage_days" and row and int(row.get("days") or 0) >= int(r["min"]):
            out.append({"code": a["code"], "value": int(row["days"])})
        elif t == "usage_streak" and row and int(row.get("streak") or 0) >= int(r["min"]):
            out.append({"code": a["code"], "value": int(row["streak"])})
        elif t == "usage_distinct" and distinct_cmds is not None and distinct_cmds >= int(r["min"]):
            out.append({"code": a["code"], "value": int(distinct_cmds)})
        elif t == "linked" and linked:
            out.append({"code": a["code"], "value": None})
    return out


def _now_str() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


class DaletUsageService:
    def __init__(self, repo=None, milestone_repo=None, catalog: dict | None = None):
        if repo is None:
            from database.repositories.osu_achievement_repository import osu_achievements

            repo = osu_achievements
        self.repo = repo
        self._milestone_repo = milestone_repo
        self.catalog = catalog
        self._seen: TTLCache = TTLCache(maxsize=50000, ttl=26 * 3600)  # (uid, clave, día)
        self._unlocked: TTLCache = TTLCache(maxsize=20000, ttl=6 * 3600)  # uid -> set(códigos)
        self._backfilled: TTLCache = TTLCache(maxsize=20000, ttl=24 * 3600)
        self._rarity: TTLCache = TTLCache(maxsize=2, ttl=RARITY_TTL_SEC)

    @property
    def milestone_repo(self):
        if self._milestone_repo is None:
            from database.repositories.osu_milestone_repository import osu_milestones

            self._milestone_repo = osu_milestones
        return self._milestone_repo

    @staticmethod
    async def _allowed(user_id: int, server_id) -> bool:
        try:
            from services.privacy_service import privacy

            return await privacy.can_store(user_id, server_id)
        except Exception:
            return False

    async def _unlocked_codes(self, uid: int) -> set:
        cached = self._unlocked.get(uid)
        if cached is None:
            try:
                rows = await self.repo.list_for_user(uid, USAGE_MODE)
            except Exception:
                rows = []
            cached = {r["code"] for r in rows}
            self._unlocked[uid] = cached
        return cached

    async def _unlock(self, uid: int, server_id, hits: list[dict], source: str) -> list[str]:
        have = await self._unlocked_codes(uid)
        new = []
        for h in hits:
            if h["code"] in have:
                continue
            ok = await self.repo.unlock(uid, USAGE_MODE, h["code"], h.get("value"), {}, source, server_id, _now_str())
            have.add(h["code"])  # ya estaba o se acaba de guardar: no se vuelve a intentar
            if ok:
                new.append(h["code"])
        return new

    async def _remember(self, uid: int, server_id, codes: list[str]) -> None:
        """Hito de Spec-029 para que ella lo pueda sacar en el chat cuando encaje."""
        from services.osu_achievements import name

        for code in codes:
            try:
                await self.milestone_repo.add(
                    uid, server_id, USAGE_MODE, "achievement", None, f"achievement: unlocked '{name(code, 'en')}'"
                )
            except Exception as e:
                logger.debug(f"[Con Dalet] no se pudo crear el hito de {code}: {e}")

    async def _backfill(self, uid: int, server_id) -> None:
        """Una vez por proceso y usuario: lo que ya tenía antes de existir estos logros (sin anunciar)."""
        if self._backfilled.get(uid):
            return
        self._backfilled[uid] = True
        have = await self._unlocked_codes(uid)
        hits = []
        try:
            if "linked" not in have and await self.repo.has_bancho_link(uid):
                hits += evaluate_usage({}, linked=True, catalog=self.catalog)
            if "first_chat" not in have and await self.repo.has_chat_history(uid):
                hits += [
                    h for h in evaluate_usage({"chat": {"days": 1}}, catalog=self.catalog) if h["code"] == "first_chat"
                ]
        except Exception as e:
            logger.debug(f"[Con Dalet] retroactivo falló para {uid}: {e}")
            return
        if hits:
            await self._unlock(uid, server_id, hits, "retro")

    async def record(
        self, user_id, server_id, command_name: str | None = None, chat: bool = False, now: datetime | None = None
    ) -> list[str]:
        """Registra un uso y devuelve los logros NUEVOS ganados en vivo (para la línea de la tarjeta)."""
        uid = int(user_id or 0)
        if not uid:
            return []
        cmd = command_key(command_name)
        is_link = str(command_name or "") in LINK_COMMANDS
        keys = ["any"] + ([f"cmd:{cmd}"] if cmd else []) + (["chat"] if chat else [])
        day = utc_day(now)
        todo = [k for k in keys if (uid, k, day) not in self._seen]
        if not todo and not is_link and self._backfilled.get(uid):
            return []  # ya contado hoy: cero consultas
        if not await self._allowed(uid, server_id):
            return []
        await self._backfill(uid, server_id)
        stats, new_cmd = {}, False
        for k in todo:
            row = await self.repo.get_usage(uid, k)
            updated, changed = advance(row, day)
            if changed:
                await self.repo.set_usage(uid, k, updated)
                if row is None and k.startswith("cmd:"):
                    new_cmd = True
            stats[k] = updated
            self._seen[(uid, k, day)] = True
        distinct = await self.repo.count_usage_keys(uid, "cmd:") if new_cmd else None
        linked = is_link and await self.repo.has_bancho_link(uid)
        hits = evaluate_usage(stats, distinct, linked, self.catalog)
        new = await self._unlock(uid, server_id, hits, "usage") if hits else []
        if new:
            await self._remember(uid, server_id, new)
            logger.info(f"[Con Dalet] {uid} desbloqueó {new}")
        return new

    async def rarity_data(self) -> tuple[dict[str, float], int]:
        """(% de usuarios de Dalet que tienen cada logro "Con Dalet", cuántos usuarios hay). Cacheado 1 h."""
        cached = self._rarity.get("all")
        if cached is not None:
            return cached
        try:
            counts = await self.repo.code_counts(USAGE_MODE)
            users = await self.repo.usage_users()
        except Exception:
            counts, users = {}, 0
        out = {c: min(100.0, round(100.0 * n / users, 1)) for c, n in counts.items()} if users else {}
        self._rarity["all"] = (out, int(users or 0))
        return self._rarity["all"]

    async def rarity(self) -> dict[str, float]:
        return (await self.rarity_data())[0]

    async def rows(self, user_id: int) -> list[dict]:
        try:
            return await self.repo.list_for_user(int(user_id), USAGE_MODE)
        except Exception:
            return []


_shared: DaletUsageService | None = None


def get_usage_service() -> DaletUsageService:
    global _shared
    if _shared is None:
        _shared = DaletUsageService()
    return _shared
