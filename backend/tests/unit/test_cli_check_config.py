"""Isolated subprocess tests for python -m app.cli --check-config."""

import json
import os
import subprocess
import sys
from pathlib import Path

from tests.helpers import find_snapshot_changes, snapshot_tree

BACKEND_DIR = Path(__file__).resolve().parents[2]
SAFE_ENV_KEYS = ("SYSTEMROOT", "PATH", "TEMP", "TMP")


def _clean_env(extra_env: dict[str, str]) -> dict[str, str]:
    env = {key: os.environ[key] for key in SAFE_ENV_KEYS if key in os.environ}
    env.update(extra_env)
    return env


def test_cli_check_config_succeeds_without_server_db_or_sockets(tmp_path):
    db_path = tmp_path / "db_parent" / "bitesync.db"
    probe = """
import json, socket, sys

class _BlockedSocket(socket.socket):
    def __init__(self, *args, **kwargs):
        raise AssertionError("socket access forbidden during --check-config")

def _blocked(*args, **kwargs):
    raise AssertionError("socket access forbidden during --check-config")

socket.socket = _BlockedSocket
socket.create_connection = _blocked
socket.getaddrinfo = _blocked

sys.path.insert(0, sys.argv[1])
from app import cli

code = cli.main(["--check-config"])
forbidden_loaded = sorted(
    name for name in ("uvicorn", "fastapi", "sqlalchemy") if name in sys.modules
)
assert forbidden_loaded == [], forbidden_loaded
raise SystemExit(code)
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
    assert result.stdout.startswith("Configuration valid for 127.0.0.1:8000. ")
    payload = json.loads(result.stdout.split(". ", 1)[1])
    assert payload["host"] == "127.0.0.1"
    assert payload["port"] == 8000
    assert payload["env_source"] == "disabled"
    assert payload["swiggy_token_dir_configured"] is False
    assert str(db_path) not in result.stdout
    assert not db_path.parent.exists()
    assert not db_path.exists()
    assert find_snapshot_changes(before, after) == []


def test_cli_module_invocation_and_failure_modes(tmp_path):
    canary = "CLI_SECRET_CANARY_4041"
    db_path = tmp_path / "never_created" / "bitesync.db"

    env = _clean_env(
        {
            "BITESYNC_ENV_FILE": "",
            "BITESYNC_DATABASE_PATH": str(db_path),
            "PYTHONPATH": str(BACKEND_DIR),
        }
    )
    ok = subprocess.run(
        [sys.executable, "-m", "app.cli", "--check-config"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert ok.returncode == 0, ok.stderr
    assert ok.stderr == ""
    assert not db_path.parent.exists()

    no_flag = subprocess.run(
        [sys.executable, "-m", "app.cli"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert no_flag.returncode == 2
    assert no_flag.stdout == ""
    assert "--check-config" in no_flag.stderr

    bad_env = _clean_env(
        {
            "BITESYNC_ENV_FILE": "",
            "BITESYNC_HOST": canary,
            "BITESYNC_DATABASE_PATH": str(db_path),
            "PYTHONPATH": str(BACKEND_DIR),
        }
    )
    bad = subprocess.run(
        [sys.executable, "-m", "app.cli", "--check-config"],
        cwd=tmp_path,
        env=bad_env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert bad.returncode == 2
    assert bad.stdout == ""
    assert "BITESYNC_HOST" in bad.stderr
    assert canary not in bad.stdout + bad.stderr
    assert not db_path.parent.exists()


def test_cli_missing_custom_env_file_exits_two(tmp_path):
    missing = tmp_path / "missing_canary_file.env"
    result = subprocess.run(
        [sys.executable, "-m", "app.cli", "--check-config"],
        cwd=tmp_path,
        env=_clean_env(
            {
                "BITESYNC_ENV_FILE": str(missing),
                "PYTHONPATH": str(BACKEND_DIR),
            }
        ),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 2
    assert result.stdout == ""
    assert "BITESYNC_ENV_FILE" in result.stderr
    assert "missing_canary_file" not in result.stderr
