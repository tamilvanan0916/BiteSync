"""Isolated tests for python -m app.server (Option A launcher)."""

import os
import socket
import subprocess
import sys
import types
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app import cli, server
from app.core.config import Settings
from app.db.base import SchemaMeta
from app.db.models import Campus, MenuItem, Restaurant
from app.db.session import read_session
from app.main import create_app
from tests.helpers import find_snapshot_changes, snapshot_tree

BACKEND_DIR = Path(__file__).resolve().parents[2]
SAFE_ENV_KEYS = ("SYSTEMROOT", "PATH", "TEMP", "TMP")


@pytest.fixture()
def no_network(monkeypatch):
    def _blocked(*_args, **_kwargs):
        raise AssertionError("network access is forbidden in launcher tests")

    monkeypatch.setattr(socket, "socket", _blocked)
    monkeypatch.setattr(socket, "create_connection", _blocked)
    monkeypatch.setattr(socket, "getaddrinfo", _blocked)


def _clean_env(extra_env: dict[str, str]) -> dict[str, str]:
    env = {key: os.environ[key] for key in SAFE_ENV_KEYS if key in os.environ}
    env.update(extra_env)
    return env


def test_import_app_server_has_no_side_effects_or_heavy_imports(tmp_path, no_network):
    db_path = tmp_path / "never_created" / "bitesync.db"
    probe = """
import sys
sys.path.insert(0, sys.argv[1])
import app.server
for name in ("uvicorn", "fastapi", "sqlalchemy", "app.db.seed"):
    assert name not in sys.modules, name
"""
    before = snapshot_tree(BACKEND_DIR)
    result = subprocess.run(
        [sys.executable, "-c", probe, str(BACKEND_DIR)],
        cwd=tmp_path,
        env=_clean_env(
            {
                "BITESYNC_ENV_FILE": "",
                "BITESYNC_DATABASE_PATH": str(db_path),
            }
        ),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    after = snapshot_tree(BACKEND_DIR)

    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert not db_path.parent.exists()
    assert find_snapshot_changes(before, after) == []


def test_server_main_uses_validated_settings_factory_single_worker(
    tmp_path,
    monkeypatch,
    capsys,
    no_network,
):
    db_path = tmp_path / "srv_db" / "bitesync.db"
    canary = "SERVER_SECRET_CANARY_4242"
    monkeypatch.setenv("BITESYNC_ENV_FILE", "")
    monkeypatch.setenv("BITESYNC_HOST", "127.0.0.1")
    monkeypatch.setenv("BITESYNC_PORT", "9123")
    monkeypatch.setenv("BITESYNC_DATABASE_PATH", str(db_path))
    monkeypatch.setenv("BITESYNC_TEST_CANARY", canary)

    factory_calls: list[Settings] = []
    uvicorn_calls: list[tuple[object, dict[str, object]]] = []
    sentinel_app = object()

    import app.main as main_mod

    def _fake_create_app(settings: Settings):
        factory_calls.append(settings)
        return sentinel_app

    fake_uvicorn = types.ModuleType("uvicorn")

    def _fake_run(app, **kwargs):
        uvicorn_calls.append((app, kwargs))

    fake_uvicorn.run = _fake_run

    monkeypatch.setattr(main_mod, "create_app", _fake_create_app)
    monkeypatch.setitem(sys.modules, "uvicorn", fake_uvicorn)

    code = server.main([])
    out, err = capsys.readouterr()

    assert code == 0
    assert err == ""
    assert "Starting BiteSync backend on http://127.0.0.1:9123 (workers=1)." in out
    assert str(db_path) not in out
    assert canary not in out
    assert len(factory_calls) == 1
    assert factory_calls[0].host == "127.0.0.1"
    assert factory_calls[0].port == 9123
    assert factory_calls[0].database_path == db_path.resolve()
    assert uvicorn_calls == [
        (
            sentinel_app,
            {
                "host": "127.0.0.1",
                "port": 9123,
                "workers": 1,
                "lifespan": "on",
            },
        )
    ]
    assert not db_path.parent.exists()


@pytest.mark.parametrize(
    "bad_env,expected_field",
    [
        ({"BITESYNC_HOST": "0.0.0.0"}, "BITESYNC_HOST"),
        ({"BITESYNC_HOST": "localhost"}, "BITESYNC_HOST"),
        ({"BITESYNC_HOST": "::1"}, "BITESYNC_HOST"),
        ({"BITESYNC_PORT": "80"}, "BITESYNC_PORT"),
        ({"BITESYNC_PORT": "70000"}, "BITESYNC_PORT"),
        ({"BITESYNC_PORT": "abc"}, "BITESYNC_PORT"),
    ],
)
def test_server_main_rejects_invalid_host_and_port(
    tmp_path,
    monkeypatch,
    capsys,
    no_network,
    bad_env,
    expected_field,
):
    db_path = tmp_path / "rejected" / "bitesync.db"
    monkeypatch.setenv("BITESYNC_ENV_FILE", "")
    monkeypatch.setenv("BITESYNC_DATABASE_PATH", str(db_path))
    monkeypatch.delenv("BITESYNC_HOST", raising=False)
    monkeypatch.delenv("BITESYNC_PORT", raising=False)
    for key, value in bad_env.items():
        monkeypatch.setenv(key, value)

    called = False
    fake_uvicorn = types.ModuleType("uvicorn")

    def _fake_run(*_args, **_kwargs):
        nonlocal called
        called = True

    fake_uvicorn.run = _fake_run
    monkeypatch.setitem(sys.modules, "uvicorn", fake_uvicorn)

    code = server.main([])
    out, err = capsys.readouterr()

    assert code == 2
    assert out == ""
    assert expected_field in err
    assert called is False
    for value in bad_env.values():
        if value not in ("127.0.0.1",):
            assert value not in err
    assert not db_path.parent.exists()


def test_server_rejects_override_cli_flags_and_sanitizes_runtime_errors(
    tmp_path,
    monkeypatch,
    capsys,
    no_network,
):
    db_path = tmp_path / "flags" / "bitesync.db"
    monkeypatch.setenv("BITESYNC_ENV_FILE", "")
    monkeypatch.setenv("BITESYNC_DATABASE_PATH", str(db_path))
    monkeypatch.setenv("BITESYNC_HOST", "127.0.0.1")
    monkeypatch.setenv("BITESYNC_PORT", "8000")

    for bad_args in (["--host", "0.0.0.0"], ["--workers", "4"]):
        code = server.main(bad_args)
        out, err = capsys.readouterr()
        assert code == 2
        assert out == ""
        assert err != ""

    canary = "UVICORN_BOOM_CANARY_88"
    import app.main as main_mod

    monkeypatch.setattr(main_mod, "create_app", lambda _s: object())
    fake_uvicorn = types.ModuleType("uvicorn")

    def _boom(*_args, **_kwargs):
        raise RuntimeError(canary)

    fake_uvicorn.run = _boom
    monkeypatch.setitem(sys.modules, "uvicorn", fake_uvicorn)

    code = server.main([])
    out, err = capsys.readouterr()
    assert code == 2
    assert err.strip() == "Server startup failed."
    assert canary not in out + err


def test_app_lifespan_initializes_schema_without_auto_seeding_and_cli_unchanged(
    tmp_path,
    monkeypatch,
    capsys,
):
    db_path = tmp_path / "lifespan" / "bitesync.db"
    settings = Settings(
        host="127.0.0.1",
        port=8000,
        frontend_origin="http://127.0.0.1:5173",
        database_path=db_path,
        swiggy_token_dir=None,
        max_group_size=10,
        shared_charge_simulated_paise=3000,
        solo_fee_assumed_paise=3000,
        demo_session_ttl_seconds=7200,
        demo_session_max_active=50,
        rate_limit_health_per_min=60,
        rate_limit_demo_session_per_min=10,
        env_source="disabled",
        database_is_relative_to_backend=False,
    )
    app = create_app(settings)
    assert not db_path.exists()

    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        with read_session(app.state.session_factory) as session:
            ver = session.execute(
                select(SchemaMeta.value).where(SchemaMeta.key == "schema_version")
            ).scalar_one()
            assert ver == "5"
            assert session.execute(select(func.count(Campus.id))).scalar_one() == 0
            assert session.execute(select(func.count(Restaurant.id))).scalar_one() == 0
            assert session.execute(select(func.count(MenuItem.id))).scalar_one() == 0

    # Existing CLI --check-config remains unchanged and side-effect-free.
    chk_db = tmp_path / "chk" / "bitesync.db"
    monkeypatch.setenv("BITESYNC_ENV_FILE", "")
    monkeypatch.setenv("BITESYNC_DATABASE_PATH", str(chk_db))
    monkeypatch.delenv("BITESYNC_HOST", raising=False)
    monkeypatch.delenv("BITESYNC_PORT", raising=False)
    assert cli.main(["--check-config"]) == 0
    out, err = capsys.readouterr()
    assert out.startswith("Configuration valid for 127.0.0.1:8000.")
    assert err == ""
    assert not chk_db.parent.exists()
