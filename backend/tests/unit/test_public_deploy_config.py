"""Unit tests for opt-in free-tier public deployment configuration."""

from pathlib import Path

import pytest

from app.core.config import (
    ALLOW_PUBLIC_DEPLOY_REJECTED_MESSAGE,
    FRONTEND_ORIGIN_REJECTED_MESSAGE,
    PUBLIC_FRONTEND_ORIGIN_REJECTED_MESSAGE,
    PUBLIC_HOST_REJECTED_MESSAGE,
    load_settings,
    validate_public_frontend_origin,
)
from app.core.errors import ConfigError
from app.core.host_validation import HOST_REJECTED_MESSAGE

BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_DIR.parent


@pytest.fixture()
def clean_env(monkeypatch):
    for key in (
        "BITESYNC_ENV_FILE",
        "BITESYNC_ALLOW_PUBLIC_DEPLOY",
        "BITESYNC_HOST",
        "BITESYNC_PORT",
        "BITESYNC_FRONTEND_ORIGIN",
        "BITESYNC_DATABASE_PATH",
        "BITESYNC_PARTNER_API_KEY",
    ):
        monkeypatch.delenv(key, raising=False)


def test_default_keeps_loopback_only_restrictions(clean_env, monkeypatch, tmp_path):
    monkeypatch.setenv("BITESYNC_ENV_FILE", "")
    monkeypatch.setenv("BITESYNC_DATABASE_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("BITESYNC_HOST", "0.0.0.0")
    with pytest.raises(ConfigError) as exc_host:
        load_settings()
    assert HOST_REJECTED_MESSAGE in str(exc_host.value)

    monkeypatch.setenv("BITESYNC_HOST", "127.0.0.1")
    monkeypatch.setenv("BITESYNC_FRONTEND_ORIGIN", "https://bitesync-demo.vercel.app")
    with pytest.raises(ConfigError) as exc_origin:
        load_settings()
    assert FRONTEND_ORIGIN_REJECTED_MESSAGE in str(exc_origin.value)


def test_public_deploy_opt_in_accepts_render_and_vercel_exact_values(
    clean_env, monkeypatch, tmp_path
):
    monkeypatch.setenv("BITESYNC_ENV_FILE", "")
    monkeypatch.setenv("BITESYNC_ALLOW_PUBLIC_DEPLOY", "true")
    monkeypatch.setenv("BITESYNC_HOST", "0.0.0.0")
    monkeypatch.setenv("BITESYNC_PORT", "10000")
    monkeypatch.setenv("BITESYNC_FRONTEND_ORIGIN", "https://bitesync-demo.vercel.app")
    monkeypatch.setenv("BITESYNC_DATABASE_PATH", str(tmp_path / "ephemeral.db"))

    settings = load_settings()

    assert settings.allow_public_deploy is True
    assert settings.host == "0.0.0.0"
    assert settings.port == 10000
    assert settings.frontend_origin == "https://bitesync-demo.vercel.app"
    assert settings.swiggy_mcp_enabled is False


def test_public_deploy_still_rejects_unsafe_hosts_and_origins(
    clean_env, monkeypatch, tmp_path
):
    monkeypatch.setenv("BITESYNC_ENV_FILE", "")
    monkeypatch.setenv("BITESYNC_ALLOW_PUBLIC_DEPLOY", "true")
    monkeypatch.setenv("BITESYNC_DATABASE_PATH", str(tmp_path / "ephemeral.db"))

    for bad_host in ("localhost", "::", "192.168.1.10", "example.com"):
        monkeypatch.setenv("BITESYNC_HOST", bad_host)
        with pytest.raises(ConfigError) as exc_info:
            load_settings()
        assert PUBLIC_HOST_REJECTED_MESSAGE in str(exc_info.value)

    monkeypatch.setenv("BITESYNC_HOST", "0.0.0.0")
    for bad_origin in (
        "*",
        "https://*.vercel.app",
        "http://bitesync-demo.vercel.app",
        "https://bitesync-demo.vercel.app/",
        "https://bitesync-demo.vercel.app/app",
        "https://bitesync-demo.vercel.app?x=1",
        "https://user:pass@bitesync-demo.vercel.app",
        "https://BITESYNC-DEMO.vercel.app",
    ):
        monkeypatch.setenv("BITESYNC_FRONTEND_ORIGIN", bad_origin)
        with pytest.raises(ConfigError) as exc_info:
            load_settings()
        assert PUBLIC_FRONTEND_ORIGIN_REJECTED_MESSAGE in str(exc_info.value)


def test_public_origin_validator_preserves_local_loopback():
    assert validate_public_frontend_origin("http://127.0.0.1:5173") == "http://127.0.0.1:5173"
    assert (
        validate_public_frontend_origin("https://bitesync-demo.vercel.app")
        == "https://bitesync-demo.vercel.app"
    )


def test_invalid_allow_public_deploy_bool_fails_closed(clean_env, monkeypatch, tmp_path):
    monkeypatch.setenv("BITESYNC_ENV_FILE", "")
    monkeypatch.setenv("BITESYNC_ALLOW_PUBLIC_DEPLOY", "maybe")
    monkeypatch.setenv("BITESYNC_DATABASE_PATH", str(tmp_path / "ephemeral.db"))

    with pytest.raises(ConfigError) as exc_info:
        load_settings()
    assert ALLOW_PUBLIC_DEPLOY_REJECTED_MESSAGE in str(exc_info.value)


def test_render_yaml_uses_free_plan_without_persistent_disk():
    text = (REPO_ROOT / "render.yaml").read_text(encoding="utf-8")
    assert "plan: free" in text
    assert "numInstances: 1" in text
    assert "BITESYNC_ALLOW_PUBLIC_DEPLOY" in text
    assert "BITESYNC_DATABASE_PATH" in text
    assert "/tmp/bitesync.db" in text
    assert "\n    disk:" not in text
    assert "\n    disks:" not in text
