import discord

from services.changelog_service import ChangelogService
from ui.embed_limits import (
    EMBED_TOTAL_MAX,
    FIELD_VALUE_MAX,
    add_long_field,
    fit_embed,
    split_text,
)


def _assert_valid(embed):
    assert len(embed) <= EMBED_TOTAL_MAX
    assert len(embed.fields) <= 25
    for f in embed.fields:
        assert 0 < len(f.value) <= FIELD_VALUE_MAX
        assert len(f.name) <= 256


def test_split_text_respects_limit_and_keeps_lines():
    text = "\n".join(f"linea {i} " + "x" * 90 for i in range(40))
    chunks = split_text(text, 1024)
    assert len(chunks) > 1
    assert all(len(c) <= 1024 for c in chunks)
    assert "\n".join(chunks) == text


def test_split_text_truncates_a_single_huge_line():
    chunks = split_text("y" * 5000, 1024)
    assert chunks == ["y" * 1023 + "…"]


def test_add_long_field_splits_and_stays_under_total():
    embed = discord.Embed(title="t")
    add_long_field(embed, "nombre", "\n".join("z" * 500 for _ in range(30)))
    _assert_valid(embed)
    assert embed.fields[0].name == "nombre"


def test_fit_embed_drops_trailing_fields():
    embed = discord.Embed(title="t", description="d" * 5000)
    for _ in range(6):
        embed.add_field(name="n", value="v" * 1000)
    fit_embed(embed)
    _assert_valid(embed)


def test_changelog_embed_is_valid_in_both_languages():
    for lang in ("es", "en"):
        for banner in (None, "banner largo " * 600):
            _assert_valid(ChangelogService.build_embed(server_lang=lang, custom_banner=banner))


def test_changelog_survives_very_long_commit_messages(monkeypatch):
    long_commits = [
        {"hash": f"{i:07x}", "url": "https://example.com", "message": "m" * 900, "glyph": "✦"}
        for i in range(6)
    ]
    monkeypatch.setattr(ChangelogService, "get_recent_commits", classmethod(lambda cls, limit=6: long_commits))
    _assert_valid(ChangelogService.build_embed(server_lang="es"))


def test_recent_commits_use_pr_title_from_merge_body(monkeypatch):
    import subprocess

    out = (
        "abc1234\x1fMerge pull request #41 from Janlhx/x\x1f2026-12-14\x1ffix(chat): real title\n\nmore\x1e\n"
        "def5678\x1ffeat(ui): direct commit\x1f2026-12-13\x1f\x1e"
    )

    class R:
        returncode = 0
        stdout = out

    monkeypatch.setattr(subprocess, "run", lambda *a, **k: R())
    monkeypatch.setattr(ChangelogService, "_cached_commits", None)
    commits = ChangelogService.get_recent_commits(limit=6)
    monkeypatch.setattr(ChangelogService, "_cached_commits", None)
    assert [c["message"] for c in commits] == ["fix(chat): real title", "feat(ui): direct commit"]
    assert [c["category"] for c in commits] == ["fix", "feat"]
