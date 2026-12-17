"""Spec-031: supporters de Ko-fi (topes x2 con bolsa aparte, verificación por rol, grant/revoke, privacidad)."""

import asyncio
import sqlite3
from types import SimpleNamespace

import discord
import pytest

from services import supporters as mod
from services.ai_budget import AiBudget, AiScope


def run(coro):
    return asyncio.run(coro)


def _budget(monkeypatch, **env):
    defaults = {
        "AI_DAILY_TOKENS_PER_SERVER": "1000",
        "AI_DAILY_TOKENS_PER_USER": "100",
        "AI_REPLIES_PER_CHANNEL_PER_MINUTE": "0",
        "AI_UNLIMITED_SERVERS": "",
        "AI_DAILY_IMAGES_PER_USER": "2",
        "AI_DAILY_IMAGES_PER_SERVER": "40",
        "SUPPORTER_TOKEN_MULTIPLIER": "2",
        "SUPPORTER_IMAGE_MULTIPLIER": "2",
        "SUPPORTER_POOL_DAILY_TOKENS": "500",
    }
    defaults.update(env)
    for k, v in defaults.items():
        monkeypatch.setenv(k, v)
    return AiBudget()


# ---------------- presupuesto ----------------
def test_free_user_limits_unchanged(monkeypatch):
    b = _budget(monkeypatch)
    s = AiScope(server_id=1, user_id=10)
    b.record(100, s)
    assert b.check(s) == "user"
    assert b.server_tokens[1] == 100
    assert b.supporter_pool_tokens == 0
    assert b.images_allowed(5, s) == 2


def test_supporter_gets_double_and_extra_goes_to_pool(monkeypatch):
    b = _budget(monkeypatch)
    b.set_supporter(10, True)
    s = AiScope(server_id=1, user_id=10)
    b.record(80, s)
    b.record(60, s)  # 20 cuentan al servidor, 40 a la bolsa
    assert b.check(s) is None
    assert b.server_tokens[1] == 100
    assert b.supporter_pool_tokens == 40
    b.record(60, s)
    assert b.check(s) == "user"  # 200 = 100 x2
    assert b.server_tokens[1] == 100  # el extra nunca tocó el servidor
    rows = {(k, i): (t, r) for _, k, i, t, r in b.drain_pending()}
    assert rows[("supporter_pool", 0)][0] == 100


def test_pool_full_falls_back_to_free_limit(monkeypatch):
    b = _budget(monkeypatch, SUPPORTER_POOL_DAILY_TOKENS="30")
    b.set_supporter(10, True)
    s = AiScope(server_id=1, user_id=10)
    b.record(130, s)  # 30 extra: bolsa llena
    assert not b.pool_open()
    assert b.check(s) == "user"


def test_server_cap_still_applies_to_supporters(monkeypatch):
    b = _budget(monkeypatch)
    b.set_supporter(10, True)
    b.record(1000, AiScope(server_id=1, user_id=99))
    assert b.check(AiScope(server_id=1, user_id=10)) == "server"


def test_supporter_images(monkeypatch):
    b = _budget(monkeypatch)
    b.set_supporter(10, True)
    s = AiScope(server_id=1, user_id=10)
    assert b.images_allowed(5, s) == 4
    b.record_images(3, s)
    assert b.server_images[1] == 2  # solo las gratis cuentan al servidor
    assert b.supporter_pool_images == 1
    assert b.images_allowed(5, s) == 1
    # usuario gratis en el mismo servidor no pierde nada
    assert b.images_allowed(5, AiScope(server_id=1, user_id=11)) == 2


def test_pool_is_restored_from_db(monkeypatch):
    b = _budget(monkeypatch)
    b.load(b.day, [("supporter_pool", 0, 400, 3), ("supporter_img", 0, 0, 2)])
    assert b.supporter_pool_tokens == 400 and b.supporter_pool_images == 2


# ---------------- servicio ----------------
class _FakeRepo(mod.SupportersRepository):
    def __init__(self):
        super().__init__()
        self.conn = sqlite3.connect(":memory:")

    async def execute(self, query, *args):
        cur = self.conn.execute(query, args)
        self.conn.commit()
        return cur

    async def fetch_one(self, query, *args):
        return self.conn.execute(query, args).fetchone()

    async def fetch_all(self, query, *args):
        return self.conn.execute(query, args).fetchall()


class _Guild:
    def __init__(self, members: dict, fail: bool = False):
        self.members, self.fail, self.calls = members, fail, 0

    async def fetch_member(self, uid):
        self.calls += 1
        if self.fail:
            raise discord.HTTPException(SimpleNamespace(status=500, reason="boom"), "boom")
        if uid not in self.members:
            raise discord.NotFound(SimpleNamespace(status=404, reason="nf"), "nf")
        return SimpleNamespace(roles=[SimpleNamespace(id=r) for r in self.members[uid]])


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("SUPPORT_GUILD_ID", "500")
    monkeypatch.setenv("SUPPORTER_ROLE_ID", "77")
    b = _budget(monkeypatch)
    svc = mod.SupporterService(repo=_FakeRepo(), budget=b)
    guild = _Guild({10: [77], 11: [1]})
    bot = SimpleNamespace(get_guild=lambda gid: guild if gid == 500 else None)
    return svc, b, guild, bot


def test_role_makes_supporter_and_thanks_once(env):
    svc, b, guild, bot = env
    st = run(svc.verify(bot, 10, force=True))
    assert st["active"] and st["needs_thanks"] and b.is_supporter(10)
    run(svc.mark_thanked(10))
    assert not run(svc.verify(bot, 10, force=True))["needs_thanks"]


def test_non_supporter_is_not_stored_and_not_asked_in_loop(env):
    svc, b, guild, bot = env
    assert not run(svc.verify(bot, 11))["active"]
    assert not run(svc.verify(bot, 12))["active"]  # no está en el servidor
    assert run(svc.repo.get(11)) is None and run(svc.repo.get(12)) is None
    calls = guild.calls
    run(svc.maybe_recheck(bot, 11))
    assert guild.calls == calls  # verificado hace poco: no vuelve a preguntar


def test_role_removed_ends_perks(env):
    svc, b, guild, bot = env
    run(svc.verify(bot, 10, force=True))
    guild.members[10] = []
    run(svc.recheck_all(bot))
    assert not b.is_supporter(10)


def test_discord_error_keeps_last_state(env):
    svc, b, guild, bot = env
    run(svc.verify(bot, 10, force=True))
    guild.fail = True
    assert run(svc.verify(bot, 10, force=True))["active"]


def test_grant_and_revoke(env):
    svc, b, guild, bot = env
    st = run(svc.grant(20, 30))
    assert st["active"] and st["manual_until"] and b.is_supporter(20)
    assert run(svc.verify(bot, 20, force=True))["active"]  # sin rol, pero el grant sigue vigente
    run(svc.revoke(10))
    assert not run(svc.verify(bot, 10, force=True))["active"]  # revoke bloquea el rol
    run(svc.grant(10, 1))
    assert run(svc.verify(bot, 10, force=True))["active"]


def test_load_and_forget(env):
    svc, b, guild, bot = env
    run(svc.verify(bot, 10, force=True))
    b.supporters.clear()
    assert run(svc.load()) == 1 and b.is_supporter(10)
    run(svc.forget(10))
    assert run(svc.repo.get(10)) is None and not b.is_supporter(10)


def test_disabled_without_env(monkeypatch):
    monkeypatch.delenv("SUPPORT_GUILD_ID", raising=False)
    monkeypatch.delenv("SUPPORTER_ROLE_ID", raising=False)
    svc = mod.SupporterService(repo=_FakeRepo(), budget=_budget(monkeypatch))
    assert not svc.role_check_enabled()
    assert not run(svc.verify(None, 10, force=True))["active"]


def test_supporter_has_prefix_parity_and_no_color_emoji():
    from handlers import dalet_supporter as h

    names = {c.name for c in h.SupporterCog.__cog_commands__}
    app = {c.name for c in h.SupporterCog.__cog_app_commands__}
    assert "supporter" in names and "supporter" in app
    import re

    text = repr(h.TEXT) + repr(h.THANKS)
    assert not re.search(r"[\U0001F300-\U0001FAFF]", text)
