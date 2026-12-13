"""Spec-015: selección de entorno prod/dev."""
import importlib

import pytest


def _reload(monkeypatch, **env):
    for k in ("DALET_ENV", "DISCORD_TOKEN", "DISCORD_TOKEN_DEV", "DEV_GUILD_ID", "DALET_DEV_USE_TURSO"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    import config
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **kw: False)
    return importlib.reload(config)


def test_prod_defaults(monkeypatch):
    cfg = _reload(monkeypatch, DISCORD_TOKEN="prod-token")
    assert not cfg.IS_DEV
    assert cfg.get_discord_token() == "prod-token"
    assert cfg.COMMAND_PREFIXES == ("d.", "D.")
    assert cfg.turso_enabled()
    assert cfg.sqlite_filename() == "dalet_local.db"


def test_dev_mode(monkeypatch):
    cfg = _reload(monkeypatch, DALET_ENV="dev", DISCORD_TOKEN="prod-token",
                  DISCORD_TOKEN_DEV="dev-token", DEV_GUILD_ID="123")
    assert cfg.IS_DEV
    assert cfg.get_discord_token() == "dev-token"
    assert cfg.token_env_name() == "DISCORD_TOKEN_DEV"
    assert "dd." in cfg.COMMAND_PREFIXES and "d." not in cfg.COMMAND_PREFIXES
    assert cfg.get_dev_guild_id() == 123
    assert not cfg.turso_enabled()
    assert cfg.sqlite_filename() == "dalet_dev.db"


def test_dev_can_opt_into_turso(monkeypatch):
    cfg = _reload(monkeypatch, DALET_ENV="dev", DALET_DEV_USE_TURSO="1")
    assert cfg.turso_enabled()


@pytest.fixture(autouse=True)
def _restore_config(monkeypatch):
    yield
    monkeypatch.undo()
    import config
    importlib.reload(config)
