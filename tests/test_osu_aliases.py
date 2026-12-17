"""Spec-029: un comando con prefijo por acción; los atajos por modo son alias."""

import pytest

from handlers import dalet_osucommands as oc
from services.cooldowns import PREFIX_COMMAND_BUCKETS


@pytest.mark.parametrize(
    "cmd,alias,mode",
    [
        (oc.OsuHandler.osu_recent, "rsm", "mania"),
        (oc.OsuHandler.osu_recent, "rst", "taiko"),
        (oc.OsuHandler.osu_recent, "rsc", "fruits"),
        (oc.OsuHandler.osu_recent, "rs", "osu"),
        (oc.OsuHandler.osu_top, "topt", "taiko"),
        (oc.OsuHandler.osu_top, "topm", "mania"),
        (oc.OsuHandler.osu_top, "top", "osu"),
        (oc.OsuHandler.osu_profile, "opc", "fruits"),
        (oc.OsuHandler.osu_profile, "mania", "mania"),
        (oc.OsuHandler.osu_profile, "op", "osu"),
    ],
)
def test_alias_resolves_to_merged_command_and_mode(cmd, alias, mode):
    assert alias == cmd.name or alias in cmd.aliases
    table = {
        "orecent": oc.RECENT_MODE_ALIASES,
        "otop": oc.TOP_MODE_ALIASES,
        "op": oc.PROFILE_MODE_ALIASES,
    }[cmd.name]
    assert oc.mode_from_alias(alias, table) == mode


def test_old_per_mode_functions_are_gone():
    for name in ("osu_recent_mania", "osu_top_taiko", "osu_profile_ctb"):
        assert not hasattr(oc.OsuHandler, name)


def test_merged_commands_share_osu_card_bucket():
    for name in ("orecent", "otop", "op"):
        assert PREFIX_COMMAND_BUCKETS[name] == "osu_card"
