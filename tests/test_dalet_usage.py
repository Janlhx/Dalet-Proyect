"""Logros "Con Dalet": días distintos, rachas y avisos (services/dalet_usage.py)."""

import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest

from services import dalet_usage as du
from services import osu_achievements as oa
from tests.test_osu_achievements import _repos
from ui.locales import t


def run(coro):
    return asyncio.run(coro)


def day(n: int) -> datetime:
    return datetime(2026, 12, 1, 12, tzinfo=timezone.utc) + timedelta(days=n)


@pytest.fixture
def usage(monkeypatch):
    r, m, db = _repos()
    db.conn.execute("CREATE TABLE UserPersonas (UserID INTEGER PRIMARY KEY)")
    db.conn.execute("CREATE TABLE UserMemories (MemoryID INTEGER PRIMARY KEY, UserID INTEGER)")
    s = du.DaletUsageService(repo=r, milestone_repo=m)
    allowed = {"value": True}

    async def can_store(uid, sid):
        return allowed["value"]

    from services.privacy_service import privacy

    monkeypatch.setattr(privacy, "can_store", can_store)
    s._allowed_flag, s._db = allowed, db
    return s


def fresh(svc):
    """Mismo repo, sin caché en memoria (como tras un reinicio)."""
    n = du.DaletUsageService(repo=svc.repo, milestone_repo=svc._milestone_repo)
    n._db = svc._db
    return n


# -- lógica pura ------------------------------------------------------------------------
def test_streak_consecutive_gap_and_same_day():
    row, ch = du.advance(None, "2026-12-01")
    assert ch and row == {"days": 1, "streak": 1, "best": 1, "last_day": "2026-12-01", "first_at": "2026-12-01"}
    same, ch = du.advance(row, "2026-12-01")
    assert not ch and same["days"] == 1 and same["streak"] == 1
    row, _ = du.advance(row, "2026-12-02")
    row, _ = du.advance(row, "2026-12-03")
    assert row["streak"] == 3 and row["days"] == 3 and row["best"] == 3
    row, _ = du.advance(row, "2026-12-05")  # faltó el 4
    assert row["streak"] == 1 and row["days"] == 4 and row["best"] == 3
    row, _ = du.advance(row, "2027-01-01")
    assert row["streak"] == 1


def test_month_boundary_is_consecutive():
    row, _ = du.advance(None, "2026-11-30")
    row, _ = du.advance(row, "2026-12-01")
    assert row["streak"] == 2


def test_command_keys_share_slash_and_prefix():
    assert du.command_key("/recent") == du.command_key("d.orecent") == du.command_key("d.recentpass") == "recent"
    assert du.command_key("/top") == du.command_key("d.otop") == "top"
    assert du.command_key("/ping") is None and du.command_key(None) is None


def test_catalog_usage_entries_localized_and_ordered():
    cat = oa.load_catalog()
    codes = [a["code"] for a in du.usage_achievements(cat)]
    assert codes == [
        "use_recent",
        "use_top",
        "use_op",
        "use_usercompare",
        "use_skills",
        "linked",
        "first_chat",
        "explorer",
        "regular",
        "streak_progress",
        "streak_recent",
        "streak_chat",
        "veteran",
    ]
    cats = cat["categories"]
    assert cats.index("dalet_use") == cats.index("dalet") - 1
    assert t("ach.cat.dalet_use", "es") == "Con Dalet" and t("ach.cat.dalet_use", "en") == "With Dalet"
    assert t("ach.streak_progress.name", "es") == "/progress 5 días seguidos"
    from handlers.modules.osu_achievements_view import CATEGORY_ORDER

    assert CATEGORY_ORDER == ("progress", "plays", "dalet_use", "coach", "dalet")


# -- con BD ------------------------------------------------------------------------------
def test_first_use_unlocks_once_and_spam_earns_nothing(usage):
    assert run(usage.record(1, 5, "/recent", now=day(0))) == ["use_recent"]
    for _ in range(20):
        assert run(usage.record(1, 5, "d.orecent", now=day(0))) == []
    row = run(usage.repo.get_usage(1, "cmd:recent"))
    assert row["days"] == 1 and row["streak"] == 1
    assert run(usage.repo.get_usage(1, "any"))["days"] == 1
    # Tras un reinicio (sin caché) el mismo día sigue sin sumar.
    assert run(fresh(usage).record(1, 5, "/recent", now=day(0))) == []
    assert run(usage.repo.get_usage(1, "cmd:recent"))["days"] == 1


def test_same_day_costs_no_db(usage):
    run(usage.record(1, 5, "/top", now=day(0)))
    calls = {"n": 0}
    orig = usage.repo.fetch_all

    async def counting(q, *a):
        calls["n"] += 1
        return await orig(q, *a)

    usage.repo.fetch_all = counting
    run(usage.record(1, 5, "/top", now=day(0)))
    assert calls["n"] == 0


def test_progress_streak_and_reset(usage):
    for n in range(4):
        got = run(usage.record(1, 5, "/progress", now=day(n)))
        assert "streak_progress" not in got
    assert "streak_progress" in run(usage.record(1, 5, "d.progress", now=day(4)))
    # Ya lo tiene: una racha nueva no lo repite.
    for n in range(6, 12):
        assert "streak_progress" not in run(usage.record(1, 5, "/progress", now=day(n)))


def test_gap_resets_recent_streak(usage):
    for n in (0, 1, 2, 3, 4, 5):
        run(usage.record(2, 5, "/recent", now=day(n)))
    run(usage.record(2, 5, "/recent", now=day(7)))  # faltó el día 6
    assert run(usage.repo.get_usage(2, "cmd:recent"))["streak"] == 1
    got = []
    for n in range(8, 14):
        got += run(usage.record(2, 5, "/recent", now=day(n)))
    assert "streak_recent" in got
    assert run(usage.repo.get_usage(2, "cmd:recent"))["best"] == 7


def test_explorer_counts_distinct_commands(usage):
    for cmd in ("/recent", "d.orecent", "d.recentpass", "/top", "/op", "/skills"):
        assert "explorer" not in run(usage.record(1, 5, cmd, now=day(0)))
    assert "explorer" in run(usage.record(1, 5, "d.m", now=day(0)))
    assert run(usage.repo.count_usage_keys(1, "cmd:")) == 5


def test_regular_and_veteran_by_distinct_days(usage):
    got = []
    for n in range(30):
        got += run(usage.record(1, 5, "/ping", now=day(n * 2)))  # días sueltos, sin racha
    assert "regular" in got and "veteran" in got
    assert got.index("regular") < got.index("veteran")
    assert not any(c.startswith("use_") for c in got)  # /ping no es de osu!


def test_chat_first_and_streak(usage):
    assert run(usage.record(1, 5, chat=True, now=day(0))) == ["first_chat"]
    assert run(usage.record(1, 5, chat=True, now=day(1))) == []
    assert run(usage.record(1, 5, chat=True, now=day(2))) == ["streak_chat"]
    assert run(usage.repo.get_usage(1, "any"))["days"] == 3  # el chat cuenta para "días distintos"
    rows = usage._db.conn.execute("SELECT Mode, Kind, Detail FROM OsuMilestones WHERE UserID = 1").fetchall()
    assert rows and all(r[0] == "dalet" and r[1] == "achievement" for r in rows)


def test_optout_stores_nothing(usage):
    usage._allowed_flag["value"] = False
    assert run(usage.record(1, 5, "/recent", now=day(0))) == []
    assert run(usage.record(1, 5, chat=True, now=day(0))) == []
    assert run(usage.repo.get_usage(1, "any")) is None
    assert run(usage.repo.count_for_user(1)) == 0


def test_backfill_linked_and_chat_silently(usage):
    usage._db.conn.execute("INSERT INTO OsuAccounts (UserID, OsuUsername) VALUES (7, 'x')")
    usage._db.conn.execute("INSERT INTO UserPersonas (UserID) VALUES (7)")
    got = run(usage.record(7, 5, "/ping", now=day(0)))
    assert "linked" not in got and "first_chat" not in got  # retroactivo: no se anuncia
    codes = {r["code"]: r for r in run(usage.repo.list_for_user(7, "dalet"))}
    assert codes["linked"]["source"] == "retro" and "first_chat" in codes


def test_link_command_awards_linked_live(usage):
    assert run(usage.record(8, 5, "/link", now=day(0))) == []  # el /link falló: sin fila
    usage._db.conn.execute("INSERT INTO OsuAccounts (UserID, OsuUsername) VALUES (8, 'x')")
    assert run(usage.record(8, 5, "d.link", now=day(0))) == ["linked"]


def test_forget_user_deletes_usage(monkeypatch, usage):
    import database.repositories.osu_achievement_repository as mod
    from services.privacy_service import PrivacyService

    run(usage.record(1, 5, "/recent", now=day(0)))
    monkeypatch.setattr(mod, "osu_achievements", usage.repo)
    p = PrivacyService()

    async def noop(*a, **k):
        return None

    p.execute = noop
    run(p.forget_user(1))
    assert run(usage.repo.get_usage(1, "any")) is None
    assert run(usage.repo.count_for_user(1)) == 0


def test_privacy_me_counts_usage_achievements(usage):
    run(usage.record(1, 5, "/recent", now=day(0)))
    assert run(usage.repo.count_for_user(1)) == 1  # /privacy me usa count_for_user sin modo


def test_summary_and_rarity_without_link(usage):
    svc = oa.OsuAchievementService(repo=usage.repo, milestone_repo=usage._milestone_repo)
    run(usage.record(1, 5, "/recent", now=day(0)))
    run(usage.record(2, 5, "/ping", now=day(0)))
    s = run(svc.summary(1, None, include_osu=False))
    assert {a["category"] for a in s["visible"]} == {"dalet_use"}
    assert s["count"] == 1 and s["total"] == 13
    assert s["rarity"]["use_recent"] == 50.0
    from handlers.modules.osu_achievements_view import build_achievement_pages

    pages = build_achievement_pages("jan", "osu!", s, "es", viewer_is_owner=True, no_link_name="jan")
    assert [k for k, _ in pages] == ["summary", "dalet_use"]
    text = json.dumps([e.to_dict() for _, e in pages], ensure_ascii=False)
    assert "Con Dalet" in text and "Primer /recent" in text
    # 2 usuarios: menos que ACH_RARITY_MIN_POPULATION, así que sin % y "El más difícil que tienes"
    assert s["rarity_population"]["usage"] == 2
    assert "50%" not in text and "El más difícil que tienes: **Primer /recent**" in text
    assert "Logros de jan" in text and "/link" in text


@pytest.mark.asyncio
async def test_achievements_command_shows_usage_without_link(monkeypatch, usage):
    from unittest.mock import AsyncMock, MagicMock

    from handlers.modules import osu_achievements_view as view

    svc = oa.OsuAchievementService(repo=usage.repo, milestone_repo=usage._milestone_repo)
    monkeypatch.setattr(oa, "get_achievement_service", lambda: svc)
    bot = MagicMock()
    bot.osu_repo.get_linked_username = AsyncMock(return_value=None)
    paged, text = await view.achievements_response(
        bot,
        target_id=1,
        target_name="jan",
        caller_id=1,
        server_id=5,
        mode="osu",
        lang="en",
        mode_title="osu!",
        category="dalet_use",
    )
    assert text is None and paged is not None
    assert "With Dalet" in paged.embed.description and paged.needs_controls


# -- avisos ------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_card_line_added_once_to_command_card():
    from unittest.mock import AsyncMock, MagicMock

    import discord

    from services.command_telemetry import announce_usage_achievements

    msg = MagicMock()
    msg.embeds = [discord.Embed(title="card")]
    msg.edit = AsyncMock()
    bot = MagicMock()
    bot.admin_repo.resolve_language = AsyncMock(return_value="es")

    async def card():
        return msg

    await announce_usage_achievements(bot, ["streak_progress"], MagicMock(id=1), 5, card)
    msg.edit.assert_awaited_once()
    emb = msg.edit.await_args.kwargs["embed"]
    assert emb.fields[-1].value.endswith("Logro: /progress 5 días seguidos")
    # Sin tarjeta (respuesta de solo texto) o sin logros: no se edita nada.
    plain = MagicMock(embeds=[], edit=AsyncMock())

    async def plain_card():
        return plain

    await announce_usage_achievements(bot, ["use_top"], MagicMock(id=1), 5, plain_card)
    plain.edit.assert_not_awaited()
    await announce_usage_achievements(bot, [], MagicMock(id=1), 5, card)
    msg.edit.assert_awaited_once()


def test_chat_usage_never_in_proactive_turns():
    import inspect

    from handlers import dalet_nlpchat

    # Spec-034: el chat está partido en mixins; se revisa la clase y todas sus bases.
    src = "".join(
        inspect.getsource(c) for c in dalet_nlpchat.DaletNLPChat.__mro__ if c.__module__.startswith("handlers.")
    )
    i = src.index("_record_chat_usage(message.author")
    guard = src[max(0, i - 400) : i]
    assert 'if trigger_type != "proactive":' in guard


@pytest.mark.asyncio
async def test_slash_prefix_parity_for_usage_keys():
    from unittest.mock import MagicMock

    import discord
    from discord.ext import commands

    bot = commands.Bot(command_prefix=["d."], intents=discord.Intents.default())
    for attr in (
        "user_repo",
        "osu_repo",
        "admin_repo",
        "analytics_repo",
        "osu_service",
        "nlp_service",
        "memory_service",
    ):
        setattr(bot, attr, MagicMock())
    await bot.load_extension("handlers.dalet_slash_commands")
    await bot.load_extension("handlers.dalet_osucommands")
    slash = {f"/{c.name}" for c in bot.tree.get_commands()}
    prefix = {f"d.{c.qualified_name}" for c in bot.commands}
    keys_slash = {du.COMMAND_KEYS[n] for n in du.COMMAND_KEYS if n.startswith("/")}
    keys_prefix = {du.COMMAND_KEYS[n] for n in du.COMMAND_KEYS if n.startswith("d.")}
    assert keys_slash == keys_prefix
    for name in du.COMMAND_KEYS:
        assert name in (slash if name.startswith("/") else prefix), name
    # Los alias de prefijo resuelven al nombre canónico que usa la telemetría.
    assert f"d.{bot.get_command('rs').qualified_name}" == "d.orecent"
    assert f"d.{bot.get_command('rb').qualified_name}" == "d.recentbest"
