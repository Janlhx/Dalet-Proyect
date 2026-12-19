from types import SimpleNamespace

from services.nlp.capabilities import build_capabilities


def _cmd(name, desc, params=()):
    return SimpleNamespace(name=name, description=desc, parameters=list(params), commands=None)


def test_lists_real_slash_commands_and_vision(monkeypatch):
    monkeypatch.setenv("AI_VISION_ENABLED", "1")
    p = SimpleNamespace(name="username", required=False)
    tree = SimpleNamespace(get_commands=lambda: [_cmd("coach", "Replay coach", [p]), _cmd("lock", "Lock channel")])
    bot = SimpleNamespace(tree=tree, commands=[SimpleNamespace(name="top", hidden=False)])
    text = build_capabilities(bot, True)
    assert "`/coach [username]`" in text
    assert "Solo admins: `/lock`" in text
    assert "Puedes VER imágenes" in text
    assert "recordatorios" in text


def test_vision_off(monkeypatch):
    monkeypatch.setenv("AI_VISION_ENABLED", "0")
    assert "CANNOT see images" in build_capabilities(None, False)
