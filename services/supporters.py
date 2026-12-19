"""
Spec-031: supporters de Ko-fi.

Idea central: el rol "Supporter" del servidor de soporte de Dalet es la fuente de verdad.
- El bot oficial de Ko-fi da ese rol cuando alguien se hace miembro (y conectó su Discord en Ko-fi)
  y lo quita solo cuando la membresía se cancela o un pago se atrasa.
- Dalet solo pregunta a Discord si la persona tiene el rol (REST `fetch_member`, sin el intent
  privilegiado GUILD_MEMBERS) y guarda el resultado en la tabla `Supporters` de Turso.
- Se verifica de forma perezosa: al usar /supporter, cuando alguien llega a su tope gratis (como mucho
  una vez cada SUPPORTER_RECHECK_HOURS) y en un repaso periódico de los supporters activos.
- Si Discord falla al verificar se mantiene el último estado conocido (no castigamos por un error de red).
- jan (dueño del bot) puede dar beneficios a mano por X días (`grant`) o quitarlos (`revoke`, p. ej.
  tras un reembolso; bloquea el rol hasta un nuevo `grant`).

Variables de entorno:
    SUPPORT_GUILD_ID         servidor de soporte (vacío = verificación por rol apagada)
    SUPPORTER_ROLE_ID        rol del tier de membresía en ese servidor
    SUPPORTER_RECHECK_HOURS  cada cuánto se re-verifica (default 6)
    SUPPORT_INVITE_URL       invitación al servidor de soporte (se muestra en /supporter)

Datos guardados por persona: ID, origen, activo, fechas. Nunca email, nombre de Ko-fi ni montos.
"""

import logging
import os
import time
from datetime import datetime, timedelta, timezone

from database.repositories.base_repository import BaseRepository
from services.ai_budget import ai_budget

logger = logging.getLogger("dalet.services.supporters")

_COLS = "UserID, Source, Active, Since, LastVerifiedAt, ManualUntil, ThankedAt, Revoked"
_KEYS = ("user_id", "source", "active", "since", "last_verified_at", "manual_until", "thanked_at", "revoked")


def _env_id(name: str) -> int | None:
    raw = (os.getenv(name) or "").strip()
    return int(raw) if raw.isdigit() else None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _fmt(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _parse(ts) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.strptime(str(ts)[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _row(r) -> dict | None:
    if r is None:
        return None
    d = dict(zip(_KEYS, tuple(r)))
    d["active"] = bool(d.get("active"))
    d["revoked"] = bool(d.get("revoked"))
    return d


class SupportersRepository(BaseRepository):
    def __init__(self):
        self._schema_ready = False

    async def ensure_schema(self) -> bool:
        if self._schema_ready:
            return True
        res = await self.execute(
            "CREATE TABLE IF NOT EXISTS Supporters ("
            "UserID INTEGER PRIMARY KEY, Source TEXT NOT NULL, Active INTEGER NOT NULL DEFAULT 0, "
            "Since TEXT, LastVerifiedAt TEXT, ManualUntil TEXT, ThankedAt TEXT, Revoked INTEGER NOT NULL DEFAULT 0)"
        )
        self._schema_ready = res is not None
        return self._schema_ready

    async def get(self, user_id: int) -> dict | None:
        return _row(await self.fetch_one(f"SELECT {_COLS} FROM Supporters WHERE UserID = ?", int(user_id)))

    async def save(self, d: dict) -> None:
        await self.execute(
            "INSERT INTO Supporters (UserID, Source, Active, Since, LastVerifiedAt, ManualUntil, ThankedAt, Revoked) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(UserID) DO UPDATE SET "
            "Source = excluded.Source, Active = excluded.Active, Since = excluded.Since, "
            "LastVerifiedAt = excluded.LastVerifiedAt, ManualUntil = excluded.ManualUntil, "
            "ThankedAt = excluded.ThankedAt, Revoked = excluded.Revoked",
            int(d["user_id"]),
            d.get("source") or "kofi_role",
            1 if d.get("active") else 0,
            d.get("since"),
            d.get("last_verified_at"),
            d.get("manual_until"),
            d.get("thanked_at"),
            1 if d.get("revoked") else 0,
        )

    async def list_active(self) -> list[dict]:
        return [_row(r) for r in await self.fetch_all(f"SELECT {_COLS} FROM Supporters WHERE Active = 1")]

    async def delete(self, user_id: int) -> None:
        await self.execute("DELETE FROM Supporters WHERE UserID = ?", int(user_id))


class SupporterService:
    def __init__(self, repo: SupportersRepository | None = None, budget=ai_budget):
        self.repo = repo or SupportersRepository()
        self.budget = budget
        self.guild_id = _env_id("SUPPORT_GUILD_ID")
        self.role_id = _env_id("SUPPORTER_ROLE_ID")
        try:
            self.recheck_hours = max(1, int(os.getenv("SUPPORTER_RECHECK_HOURS") or 6))
        except ValueError:
            self.recheck_hours = 6
        self.invite_url = (os.getenv("SUPPORT_INVITE_URL") or "").strip()
        # Personas SIN rol verificadas hace poco (solo en RAM: no se guarda nada de quien no es supporter)
        self._negative: dict[int, float] = {}

    def role_check_enabled(self) -> bool:
        return bool(self.guild_id and self.role_id)

    async def load(self) -> int:
        """Al arrancar: marca en el presupuesto a los supporters activos guardados."""
        if not await self.repo.ensure_schema():
            return 0
        count = 0
        now = _now()
        for d in await self.repo.list_active():
            manual_until = _parse(d.get("manual_until"))
            if d["source"] == "manual" and (not manual_until or manual_until <= now):
                continue  # vence en el próximo repaso
            self.budget.set_supporter(d["user_id"], True)
            count += 1
        logger.info(f"[SUPPORTERS] {count} supporter(s) activo(s) cargados.")
        return count

    async def _role_status(self, bot, user_id: int) -> bool | None:
        """True/False si Discord respondió; None si no se pudo saber (se mantiene el último estado)."""
        if not self.role_check_enabled() or bot is None:
            return None
        import discord

        guild = bot.get_guild(self.guild_id)
        if guild is None:
            return None
        try:
            member = await guild.fetch_member(int(user_id))
        except discord.NotFound:
            return False  # no está en el servidor de soporte
        except (discord.HTTPException, discord.Forbidden) as e:
            logger.warning(f"[SUPPORTERS] No se pudo verificar a {user_id}: {e}")
            return None
        return any(r.id == self.role_id for r in getattr(member, "roles", []))

    async def verify(self, bot, user_id: int, force: bool = False) -> dict:
        """
        Devuelve el estado de la persona: {active, source, since, manual_until, needs_thanks}.
        Sin `force`, usa lo guardado si se verificó hace menos de SUPPORTER_RECHECK_HOURS.
        """
        uid = int(user_id)
        await self.repo.ensure_schema()
        row = await self.repo.get(uid)
        now = _now()
        fresh = timedelta(hours=self.recheck_hours)
        if not force:
            if row and (_parse(row.get("last_verified_at")) or now - 2 * fresh) > now - fresh:
                return self._status(row, now)
            if not row and time.monotonic() - self._negative.get(uid, -1e12) < fresh.total_seconds():
                return self._status(None, now)

        has_role = await self._role_status(bot, uid)
        if has_role is None:
            has_role = bool(row and row["active"] and row["source"] == "kofi_role")
        if row and row["revoked"]:
            has_role = False
        manual_until = _parse(row.get("manual_until")) if row else None
        manual = bool(manual_until and manual_until > now)
        active = has_role or manual

        if not row and not active:
            # No se guarda nada de quien no es supporter; solo se recuerda en RAM para no preguntar en bucle
            self._negative[uid] = time.monotonic()
            self.budget.set_supporter(uid, False)
            return self._status(None, now)

        row = dict(row or {"user_id": uid, "thanked_at": None, "revoked": False, "manual_until": None})
        row["source"] = "kofi_role" if has_role else ("manual" if manual else row.get("source") or "kofi_role")
        if active and not row.get("since"):
            row["since"] = _fmt(now)
        row["active"] = active
        row["last_verified_at"] = _fmt(now)
        await self.repo.save(row)
        self.budget.set_supporter(uid, active)
        self._negative.pop(uid, None)
        return self._status(row, now)

    @staticmethod
    def _status(row: dict | None, now: datetime) -> dict:
        if not row:
            return {"active": False, "source": None, "since": None, "manual_until": None, "needs_thanks": False}
        return {
            "active": bool(row["active"]),
            "source": row.get("source"),
            "since": row.get("since"),
            "manual_until": row.get("manual_until"),
            "needs_thanks": bool(row["active"]) and not row.get("thanked_at"),
        }

    async def maybe_recheck(self, bot, user_id: int) -> bool:
        """Se llama cuando alguien llega a su tope gratis. Devuelve True si ahora es supporter."""
        try:
            return (await self.verify(bot, user_id))["active"]
        except Exception as e:
            logger.warning(f"[SUPPORTERS] Falló la verificación perezosa de {user_id}: {e}")
            return self.budget.is_supporter(user_id)

    async def recheck_all(self, bot) -> int:
        """Repaso periódico: re-verifica a los activos (así se notan cancelaciones y grants vencidos)."""
        if not await self.repo.ensure_schema():
            return 0
        n = 0
        for d in await self.repo.list_active():
            await self.verify(bot, d["user_id"], force=True)
            n += 1
        return n

    async def mark_thanked(self, user_id: int) -> None:
        row = await self.repo.get(user_id)
        if row:
            row["thanked_at"] = _fmt(_now())
            await self.repo.save(row)

    async def grant(self, user_id: int, days: int) -> dict:
        """[Dueño] Da beneficios a mano por `days` días (y quita un revoke previo)."""
        uid, now = int(user_id), _now()
        await self.repo.ensure_schema()
        row = await self.repo.get(uid) or {"user_id": uid, "thanked_at": None, "since": None}
        current = _parse(row.get("manual_until"))
        start = current if current and current > now else now
        row.update(
            manual_until=_fmt(start + timedelta(days=max(1, int(days)))),
            revoked=False,
            active=True,
            source="manual" if not (row.get("active") and row.get("source") == "kofi_role") else "kofi_role",
            last_verified_at=_fmt(now),
        )
        row["since"] = row.get("since") or _fmt(now)
        await self.repo.save(row)
        self.budget.set_supporter(uid, True)
        self._negative.pop(uid, None)
        return self._status(row, now)

    async def revoke(self, user_id: int) -> None:
        """[Dueño] Quita los beneficios ya y bloquea el rol hasta un nuevo grant (p. ej. tras un reembolso)."""
        uid, now = int(user_id), _now()
        await self.repo.ensure_schema()
        row = await self.repo.get(uid) or {"user_id": uid, "thanked_at": None, "since": None, "source": "manual"}
        row.update(active=False, revoked=True, manual_until=None, last_verified_at=_fmt(now))
        await self.repo.save(row)
        self.budget.set_supporter(uid, False)

    async def forget(self, user_id: int) -> None:
        """/privacy forget: borra la fila. Si sigue con el rol, se vuelve a detectar en la próxima verificación."""
        uid = int(user_id)
        if await self.repo.ensure_schema():
            await self.repo.delete(uid)
        self.budget.set_supporter(uid, False)
        self._negative.pop(uid, None)


supporters = SupporterService()
