import pytest

from new_app_agent.config import Config, ConfigError


def test_config_loads_required(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-x")
    monkeypatch.setenv("TEST_MODE_HMAC_SECRET", "shh")
    cfg = Config.from_env()
    assert cfg.anthropic_api_key == "sk-ant-x"
    assert cfg.test_mode_hmac_secret == "shh"
    assert cfg.claude_model.startswith("claude-")  # default model picked


def test_config_missing_required(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("TEST_MODE_HMAC_SECRET", raising=False)
    with pytest.raises(ConfigError):
        Config.from_env()
