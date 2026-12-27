import pytest
from samer.config import Settings

def test_defaults_are_non_live(monkeypatch):
    for key in ("SAMER_MODE", "SAMER_LIVE_TRADING_ENABLED", "TOOBIT_API_KEY", "TOOBIT_API_SECRET"):
        monkeypatch.delenv(key, raising=False)
    cfg = Settings.from_env()
    assert cfg.mode == "paper"
    assert cfg.live_trading_enabled is False
    assert cfg.live_prerequisites_present() is False

def test_rejects_invalid_mode(monkeypatch):
    monkeypatch.setenv("SAMER_MODE", "automatic")
    with pytest.raises(ValueError):
        Settings.from_env()
