"""Spec-034 fase 1: las acciones de osu! compartidas por / y d."""

import asyncio
import inspect
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from handlers.dalet_osucommands import OsuHandler
from handlers.dalet_slash_commands import SlashCommands
from handlers.modules import osu_actions

USER = {"id": 7, "username": "Kuro", "statistics": {"pp": 5000, "global_rank": 900, "hit_accuracy": 98.5}}
PLAY = {"pp": 300, "beatmap": {"id": 123}}


def make_bot(recent=None, best=None):
    osu = SimpleNamespace(
        get_user=AsyncMock(return_value=USER),
        get_user_recent_scores=AsyncMock(return_value=recent if recent is not None else [PLAY]),
        get_user_best_scores=AsyncMock(return_value=best if best is not None else [PLAY]),
        enrich_scores_with_attributes=AsyncMock(),
        enrich_scores_with_pp=AsyncMock(),
        remember_channel_map=MagicMock(),
    )
    repo = SimpleNamespace(get_linked_username=AsyncMock(return_value="kuro"), update_cached_stats=AsyncMock())
    analytics = SimpleNamespace(record_osu_snapshot=AsyncMock())
    return SimpleNamespace(osu_service=osu, osu_repo=repo, analytics_repo=analytics)


@pytest.fixture
def presenter(monkeypatch):
    p = osu_actions.OsuPresenter
    monkeypatch.setattr(p, "filter_recent_scores", staticmethod(lambda scores, **kw: list(scores)))
    monkeypatch.setattr(p, "filter_and_sort_top_scores", staticmethod(lambda scores, **kw: list(scores)))
    monkeypatch.setattr(p, "build_recent_card", staticmethod(lambda *a, **kw: discord.Embed(title="recent")))
    monkeypatch.setattr(p, "build_top_card", staticmethod(lambda *a, **kw: discord.Embed(title="top")))
    monkeypatch.setattr(p, "build_profile_card", staticmethod(lambda *a, **kw: discord.Embed(title="op")))
    monkeypatch.setattr(p, "generate_pp_chart", staticmethod(lambda *a, **kw: None))
    return p


def recent(bot, **kw):
    args = dict(
        username="kuro",
        mode="osu",
        filter_by="last",
        mods=None,
        server="bancho",
        lang="es",
        discord_id=1,
        server_id=2,
        channel_id=3,
    )
    args.update(kw)
    return asyncio.run(osu_actions.recent_card(bot, **args))


def top(bot, **kw):
    args = dict(
        username="kuro", mode="osu", sort_by="pp", mods=None, server="bancho", lang="es", discord_id=1, server_id=2
    )
    args.update(kw)
    return asyncio.run(osu_actions.top_card(bot, **args))


def test_recent_returns_card_and_remembers_map(presenter):
    bot = make_bot()
    reply = recent(bot)
    assert reply.text is None and reply.embed.title == "recent" and reply.finish
    bot.osu_service.get_user_recent_scores.assert_awaited_once_with(7, "osu", limit=1, include_fails=1, server="bancho")
    bot.osu_service.remember_channel_map.assert_called_once_with(3, 123, "osu")


def test_recent_pass_filter_skips_fails_and_fetches_more(presenter):
    bot = make_bot()
    recent(bot, filter_by="pass")
    bot.osu_service.get_user_recent_scores.assert_awaited_once_with(
        7, "osu", limit=50, include_fails=0, server="bancho"
    )


def test_recent_without_plays_is_a_localized_notice(presenter):
    reply = recent(make_bot(recent=[]))
    assert reply.embed is None and "kuro" in reply.text and reply.finish is None


def test_recent_unknown_filter_falls_back_to_default(presenter):
    bot = make_bot()
    recent(bot, filter_by="weird", default_filter="pass")
    assert bot.osu_service.get_user_recent_scores.await_args.kwargs["include_fails"] == 0


def test_top_without_plays_uses_locale_in_both_languages(presenter):
    es = top(make_bot(best=[]), lang="es").text
    en = top(make_bot(best=[]), lang="en").text
    assert "no tiene top plays" in es and "has no top plays" in en


def test_top_best_alias_sorts_by_pp(presenter, monkeypatch):
    seen = {}
    monkeypatch.setattr(
        presenter, "filter_and_sort_top_scores", staticmethod(lambda s, **kw: seen.update(kw) or list(s))
    )
    top(make_bot(), sort_by="best")
    assert seen["sort_by"] == "pp"


def test_profile_finish_syncs_snapshot_once_per_cooldown(presenter, monkeypatch):
    monkeypatch.setattr(osu_actions, "finish_profile_card", AsyncMock())
    monkeypatch.setattr(osu_actions, "_snapshot_cooldowns", {})
    bot = make_bot()

    async def run():
        for _ in range(2):
            reply = await osu_actions.profile_card(
                bot, username="kuro", mode="osu", server="bancho", lang="es", discord_id=1, server_id=2
            )
            await reply.finish(MagicMock())

    asyncio.run(run())
    assert bot.osu_repo.update_cached_stats.await_count == 2
    assert bot.analytics_repo.record_osu_snapshot.await_count == 1


@pytest.mark.parametrize(
    "prefix_fn, slash_cmd, action",
    [
        (OsuHandler._run_recent, SlashCommands.slash_recent, "recent_card"),
        (OsuHandler._run_top, SlashCommands.slash_top, "top_card"),
        (OsuHandler._run_profile, SlashCommands.slash_op, "profile_card"),
        (OsuHandler.osu_firsts.callback, SlashCommands.slash_firsts, "firsts_card"),
        (OsuHandler.osu_server_rank.callback, SlashCommands.slash_rank, "rank_card"),
        (OsuHandler.osu_progress.callback, SlashCommands.slash_progress, "progress_card"),
        (OsuHandler.osu_map.callback, SlashCommands.slash_map, "map_card"),
        (OsuHandler.osu_map_compare.callback, SlashCommands.slash_map_compare, "compare_card"),
        (OsuHandler.osu_skills.callback, SlashCommands.slash_skills, "skills_card"),
        (OsuHandler.osu_usercompare.callback, SlashCommands.slash_usercompare, "usercompare_card"),
    ],
)
def test_slash_and_prefix_share_the_same_action(prefix_fn, slash_cmd, action):
    """Paridad (AGENTS.md): / y d. llaman a la misma acción, no a dos copias."""
    assert f"osu_actions.{action}" in inspect.getsource(prefix_fn)
    assert f"osu_actions.{action}" in inspect.getsource(slash_cmd.callback)


def test_rank_only_lists_members_of_this_server():
    rows = [
        {"UserID": "1", "OsuUsername": "aqui", "PP": 5000, "Accuracy": 98.0},
        {"UserID": "99", "OsuUsername": "fuera", "PP": 9000, "Accuracy": 99.0},
    ]
    bot = SimpleNamespace(osu_repo=SimpleNamespace(get_ranking=AsyncMock(return_value=rows)))
    guild = SimpleNamespace(members=[SimpleNamespace(id=1, bot=False), SimpleNamespace(id=2, bot=True)])
    reply = asyncio.run(osu_actions.rank_card(bot, guild=guild, mode="osu", lang="es"))
    assert "aqui" in reply.embed.description and "fuera" not in reply.embed.description


def test_progress_with_one_snapshot_asks_for_more():
    analytics = SimpleNamespace(get_osu_progress=AsyncMock(return_value=[{"pp": 1}]))
    bot = SimpleNamespace(
        analytics_repo=analytics, osu_repo=SimpleNamespace(get_linked_username=AsyncMock(return_value=None))
    )
    member = SimpleNamespace(id=1, display_name="kuro")
    reply = asyncio.run(osu_actions.progress_card(bot, member=member, mode="ctb", lang="es"))
    assert reply.embed is None and "`1/2`" in reply.text
    analytics.get_osu_progress.assert_awaited_with(1, mode="fruits", limit=30)


@pytest.mark.parametrize(
    "text, ok",
    [
        ("tu aim es bueno pero tu lectura no.", True),
        ("muy corto.", False),
        ("tu aim es bueno pero sin final", False),
        ("tu aim es bueno pero le falta mucho de.", False),
        (None, False),
    ],
)
def test_skill_verdict_must_be_a_full_sentence(text, ok):
    assert osu_actions.is_valid_verdict(text) is ok
