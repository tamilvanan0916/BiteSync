"""Host and port validation tests for the Phase 3 launcher.

No test here opens a network socket. An autouse fixture makes socket
creation fail, and launcher subprocess tests use a clean environment.
"""

import ast
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

import run
from app.core.host_validation import (
    HOST_REJECTED_MESSAGE,
    PORT_REJECTED_MESSAGE,
    load_bind_settings,
    validate_host,
    validate_port,
)

BACKEND_DIR = Path(__file__).resolve().parents[2]
CANARY = "canary-9f3a"
LAUNCHER_IMPORTS_ALLOWED = {
    "os",
    "sys",
    "collections.abc",
    "typing",
    "app.core.host_validation",
}

REJECTED_HOSTS = [
    "localhost",
    "LOCALHOST",
    "Localhost",
    "0.0.0.0",
    "::",
    "::1",
    "::ffff:127.0.0.1",
    "127.0.0.2",
    "127.1",
    "127.0.0.01",
    "10.0.0.1",
    "192.168.1.5",
    "169.254.1.1",
    "8.8.8.8",
    "example.com",
    "",
    " 127.0.0.1",
    "127.0.0.1 ",
    "127.0.0.1\n",
    "127.0.0.1:8000",
    "127.0.0.1/",
    "http://127.0.0.1",
    "0",
]

REJECTED_PORT_TEXT = ["", " 8000", "+8000", "8_000", "08000", "80", "abc", "70000", "1023", "65536"]


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("network access is forbidden in these tests")

    monkeypatch.setattr(socket, "socket", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)


# --- validate_host -------------------------------------------------------

def test_validate_host_accepts_exact_loopback():
    assert validate_host("127.0.0.1") == "127.0.0.1"


@pytest.mark.parametrize("value", REJECTED_HOSTS)
def test_validate_host_rejects_everything_else(value):
    with pytest.raises(ValueError) as exc:
        validate_host(value)
    assert str(exc.value) == HOST_REJECTED_MESSAGE


@pytest.mark.parametrize("value", [None, 127, b"127.0.0.1", ["127.0.0.1"]])
def test_validate_host_rejects_non_strings(value):
    with pytest.raises(ValueError) as exc:
        validate_host(value)
    assert str(exc.value) == HOST_REJECTED_MESSAGE


def test_validate_host_error_never_echoes_input():
    with pytest.raises(ValueError) as exc:
        validate_host("sentinel-host-xyz")
    assert "sentinel-host-xyz" not in str(exc.value)


# --- validate_port -------------------------------------------------------

@pytest.mark.parametrize("value", [1024, 8000, 65535])
def test_validate_port_accepts_range(value):
    assert validate_port(value) == value


@pytest.mark.parametrize("value", [1023, 65536, 0, -1, True, False, "8000", 8000.0, None])
def test_validate_port_rejects_out_of_range_and_wrong_types(value):
    with pytest.raises(ValueError) as exc:
        validate_port(value)
    assert str(exc.value) == PORT_REJECTED_MESSAGE


# --- load_bind_settings --------------------------------------------------

def test_settings_defaults_when_unset():
    assert load_bind_settings({}) == ("127.0.0.1", 8000)


def test_settings_accept_explicit_valid_values():
    env = {"BITESYNC_HOST": "127.0.0.1", "BITESYNC_PORT": "9000"}
    assert load_bind_settings(env) == ("127.0.0.1", 9000)


@pytest.mark.parametrize("host", ["0.0.0.0", "localhost", ""])
def test_settings_reject_bad_host(host):
    with pytest.raises(ValueError) as exc:
        load_bind_settings({"BITESYNC_HOST": host})
    assert str(exc.value) == HOST_REJECTED_MESSAGE


@pytest.mark.parametrize("port", REJECTED_PORT_TEXT)
def test_settings_reject_bad_port(port):
    with pytest.raises(ValueError) as exc:
        load_bind_settings({"BITESYNC_PORT": port})
    assert str(exc.value) == PORT_REJECTED_MESSAGE


# --- run.main (in process) -----------------------------------------------

def test_main_valid_default_configuration(capsys):
    assert run.main({}) == 0
    out, err = capsys.readouterr()
    assert out.startswith("Configuration valid for 127.0.0.1:8000.")
    assert "Server not started" in out
    assert err == ""


def test_main_rejects_wide_bind_with_fixed_message(capsys):
    assert run.main({"BITESYNC_HOST": "0.0.0.0"}) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert err == HOST_REJECTED_MESSAGE + "\n"


def test_main_never_echoes_environment(capsys):
    env = {"BITESYNC_TEST_CANARY": CANARY, "BITESYNC_HOST": "0.0.0.0"}
    assert run.main(env) == 2
    out, err = capsys.readouterr()
    assert CANARY not in out + err


def test_main_success_never_echoes_environment(capsys):
    assert run.main({"BITESYNC_TEST_CANARY": CANARY}) == 0
    out, err = capsys.readouterr()
    assert CANARY not in out + err


# --- static check of the launcher's imports ------------------------------

def test_launcher_imports_are_restricted_to_allowlist():
    source = (BACKEND_DIR / "run.py").read_text(encoding="utf-8")
    imported = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    assert imported <= LAUNCHER_IMPORTS_ALLOWED


# --- subprocess tests against the real launcher --------------------------

SAFE_ENV_KEYS = ("SYSTEMROOT", "PATH", "TEMP", "TMP")


def run_launcher(extra_env: dict[str, str]) -> subprocess.CompletedProcess:
    env = {key: os.environ[key] for key in SAFE_ENV_KEYS if key in os.environ}
    env.update(extra_env)
    return subprocess.run(
        [sys.executable, "run.py"],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_launcher_default_exits_zero():
    result = run_launcher({})
    assert result.returncode == 0
    assert result.stdout.startswith("Configuration valid for 127.0.0.1:8000.")
    assert result.stderr == ""


def test_launcher_accepts_valid_custom_port():
    result = run_launcher({"BITESYNC_PORT": "9000"})
    assert result.returncode == 0
    assert "127.0.0.1:9000" in result.stdout


@pytest.mark.parametrize("host", ["0.0.0.0", "localhost", "::1", "::"])
def test_launcher_refuses_non_loopback_hosts(host):
    result = run_launcher({"BITESYNC_HOST": host})
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr == HOST_REJECTED_MESSAGE + "\n"
    assert host not in result.stdout + result.stderr


@pytest.mark.parametrize("port", ["abc", "80", "70000"])
def test_launcher_refuses_bad_port(port):
    result = run_launcher({"BITESYNC_PORT": port})
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr == PORT_REJECTED_MESSAGE + "\n"


@pytest.mark.parametrize("host", ["127.0.0.1", "0.0.0.0"])
def test_launcher_never_echoes_canary(host):
    result = run_launcher({"BITESYNC_TEST_CANARY": CANARY, "BITESYNC_HOST": host})
    assert CANARY not in result.stdout + result.stderr
