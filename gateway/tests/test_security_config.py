import importlib
import sys
from pathlib import Path

import pytest

GATEWAY_ROOT = Path(__file__).resolve().parents[1]
if str(GATEWAY_ROOT) not in sys.path:
    sys.path.insert(0, str(GATEWAY_ROOT))

from app import config as config_module


def _reload_settings(monkeypatch, **env_vars):
    import dotenv

    monkeypatch.setattr(dotenv, "load_dotenv", lambda *args, **kwargs: False)
    for key in (
        "APP_PASSCODE",
        "SESSION_SECRET_KEY",
        "GEXDEX_API_KEY",
        "IBKR_GATEWAY_HOST",
        "ALLOWED_ORIGINS",
        "ENVIRONMENT",
    ):
        monkeypatch.delenv(key, raising=False)
    for key, val in env_vars.items():
        monkeypatch.setenv(key, val)
    importlib.reload(config_module)
    return config_module.Settings()


def test_no_hardcoded_demo_or_lan_defaults(monkeypatch):
    s = _reload_settings(monkeypatch)
    assert s.APP_PASSCODE == ""
    assert s.SESSION_SECRET_KEY == ""
    assert s.GEXDEX_API_KEY == ""
    assert s.IBKR_GATEWAY_HOST == ""
    assert "*" not in s.ALLOWED_ORIGINS


def test_validate_required_settings_fails_when_missing(monkeypatch):
    s = _reload_settings(monkeypatch, ENVIRONMENT="production")
    with pytest.raises(RuntimeError, match="APP_PASSCODE"):
        s.validate_required_settings()


def test_validate_required_settings_rejects_wildcard_cors(monkeypatch):
    s = _reload_settings(
        monkeypatch,
        ENVIRONMENT="production",
        APP_PASSCODE="strong-pass",
        SESSION_SECRET_KEY="strong-secret",
        ALLOWED_ORIGINS="*",
    )
    with pytest.raises(RuntimeError, match="ALLOWED_ORIGINS"):
        s.validate_required_settings()


def test_validate_required_settings_passes_with_explicit_config(monkeypatch):
    s = _reload_settings(
        monkeypatch,
        ENVIRONMENT="production",
        APP_PASSCODE="strong-pass",
        SESSION_SECRET_KEY="strong-secret",
        ALLOWED_ORIGINS="https://quant.example.com,http://localhost:8096",
    )
    s.validate_required_settings()
    assert s.ALLOWED_ORIGINS == ["https://quant.example.com", "http://localhost:8096"]


def test_auth_fails_closed_when_unconfigured(monkeypatch):
    auth = pytest.importorskip("app.core.auth")
    monkeypatch.setattr(auth.settings, "APP_PASSCODE", "")
    monkeypatch.setattr(auth.settings, "SESSION_SECRET_KEY", "")
    assert auth.validate_master_password("") is False
    assert auth.validate_master_password("RichQuantDemo") is False
    with pytest.raises(RuntimeError, match="SESSION_SECRET_KEY"):
        auth._get_signing_key()
