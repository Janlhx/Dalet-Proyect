"""Spec-023: easter eggs."""

import json

from handlers import dalet_eastereggs as eggs


def test_default_data_file_has_the_two_first_eggs():
    cmds, kws = eggs.load_eggs()
    assert cmds["ol"] == ["JAI JELOU"]
    assert cmds["jelou"] == ["JAI JELOU"]
    assert "Iba a decir algo pero mejor hago silencio" in cmds["silencio"]


def test_prefixed_and_keyword_matching(monkeypatch):
    # Fijar los prefijos de prod: el resultado no debe depender del .env local (DALET_ENV=dev usa dd.)
    monkeypatch.setattr(eggs.config, "COMMAND_PREFIXES", ("d.", "D."))
    assert eggs.match_prefixed("d.ol") == ["JAI JELOU"]
    assert eggs.match_prefixed("D.OL extra words") == ["JAI JELOU"]
    assert eggs.match_prefixed("d.recent") is None
    assert eggs.match_prefixed("hola") is None
    assert eggs.match_keyword("  Jai   JELOU!! ") == ["JAI JELOU"]
    assert eggs.match_keyword("jai jelou a todos") is None  # solo frase exacta


def test_load_skips_empty_entries(tmp_path):
    p = tmp_path / "e.json"
    p.write_text(
        json.dumps(
            {
                "commands": {"x": {"responses": []}, "y": {"aliases": ["z"], "responses": ["hi"]}},
                "keywords": {"A  b": ["ok"], "empty": []},
            }
        ),
        encoding="utf-8",
    )
    cmds, kws = eggs.load_eggs(str(p))
    assert "x" not in cmds and cmds["z"] == ["hi"]
    assert kws == {"a b": ["ok"]}


def test_cooldown_per_user_and_channel():
    cog = eggs.EasterEggs.__new__(eggs.EasterEggs)
    cog._user_until, cog._channel_until = {}, {}
    assert cog._take_cooldown(1, 10, now=0)
    assert not cog._take_cooldown(1, 11, now=1)  # mismo usuario, otro canal
    assert not cog._take_cooldown(2, 10, now=1)  # otro usuario, mismo canal (5s)
    assert cog._take_cooldown(2, 10, now=6)
    assert cog._take_cooldown(1, 12, now=16)
