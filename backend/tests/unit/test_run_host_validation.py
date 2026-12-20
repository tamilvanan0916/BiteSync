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
from tests.helpers import find_snapshot_changes, snapshot_tree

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


def run_launcher(
    extra_env: dict[str, str],
    tmp_path: Path,
) -> subprocess.CompletedProcess:
    env = {key: os.environ[key] for key in SAFE_ENV_KEYS if key in os.environ}
    env.update(extra_env)
    return subprocess.run(
        [sys.executable, str(BACKEND_DIR / "run.py")],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_launcher_default_exits_zero(tmp_path):
    result = run_launcher({}, tmp_path)
    assert result.returncode == 0
    assert result.stdout.startswith("Configuration valid for 127.0.0.1:8000.")
    assert result.stderr == ""


def test_launcher_accepts_valid_custom_port(tmp_path):
    result = run_launcher({"BITESYNC_PORT": "9000"}, tmp_path)
    assert result.returncode == 0
    assert "127.0.0.1:9000" in result.stdout


@pytest.mark.parametrize("host", ["0.0.0.0", "localhost", "::1", "::"])
def test_launcher_refuses_non_loopback_hosts(tmp_path, host):
    result = run_launcher({"BITESYNC_HOST": host}, tmp_path)
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr == HOST_REJECTED_MESSAGE + "\n"
    assert host not in result.stdout + result.stderr


@pytest.mark.parametrize("port", ["abc", "80", "70000"])
def test_launcher_refuses_bad_port(tmp_path, port):
    result = run_launcher({"BITESYNC_PORT": port}, tmp_path)
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr == PORT_REJECTED_MESSAGE + "\n"


@pytest.mark.parametrize("host", ["127.0.0.1", "0.0.0.0"])
def test_launcher_never_echoes_canary(tmp_path, host):
    result = run_launcher({"BITESYNC_TEST_CANARY": CANARY, "BITESYNC_HOST": host}, tmp_path)
    assert CANARY not in result.stdout + result.stderr


def _write_decoy_python_tree(
    root: Path,
    marker_dir: Path,
    prefix: str,
    canary: str,
) -> list[Path]:
    site_marker = marker_dir / f"{prefix}_sitecustomize.marker"
    app_marker = marker_dir / f"{prefix}_app.marker"
    hv_marker = marker_dir / f"{prefix}_host_validation.marker"
    core_dir = root / "app" / "core"
    core_dir.mkdir(parents=True)
    (root / "sitecustomize.py").write_text(
        f"from pathlib import Path\n"
        f"Path({str(site_marker)!r}).write_text('hit', encoding='utf-8')\n"
        f"print({canary!r})\n",
        encoding="utf-8",
    )
    (root / "app" / "__init__.py").write_text(
        f"from pathlib import Path\n"
        f"Path({str(app_marker)!r}).write_text('hit', encoding='utf-8')\n"
        f"print({canary!r})\n",
        encoding="utf-8",
    )
    (core_dir / "__init__.py").write_text("", encoding="utf-8")
    (core_dir / "host_validation.py").write_text(
        f"from pathlib import Path\n"
        f"Path({str(hv_marker)!r}).write_text('hit', encoding='utf-8')\n"
        f"print({canary!r})\n",
        encoding="utf-8",
    )
    return [site_marker, app_marker, hv_marker]


def test_launcher_ignores_polluted_parent_bind_and_canary_env(tmp_path, monkeypatch):
    monkeypatch.setenv("BITESYNC_HOST", "0.0.0.0")
    monkeypatch.setenv("BITESYNC_PORT", "9999")
    monkeypatch.setenv("BITESYNC_TEST_CANARY", CANARY)
    monkeypatch.setenv("SYSTEMDRIVE", "Z:")
    monkeypatch.setenv("WINDIR", r"C:\FakeWin")
    monkeypatch.setenv("COMSPEC", r"C:\FakeWin\cmd.exe")
    monkeypatch.setenv("PATHEXT", ".FAKE")

    result = run_launcher({}, tmp_path)

    assert result.returncode == 0
    assert result.stdout.startswith("Configuration valid for 127.0.0.1:8000.")
    assert result.stderr == ""
    assert CANARY not in result.stdout + result.stderr


def test_launcher_blocks_parent_pythonpath_and_pythonstartup(tmp_path, monkeypatch):
    canary = "decoy-canary-8e5d"
    cwd_dir = tmp_path / "cwd"
    decoy_path = tmp_path / "decoy_pythonpath"
    marker_dir = tmp_path / "markers"
    cwd_dir.mkdir()
    marker_dir.mkdir()

    markers = _write_decoy_python_tree(decoy_path, marker_dir, "pythonpath", canary)
    monkeypatch.setenv("PYTHONPATH", str(decoy_path))
    monkeypatch.setenv("PYTHONSTARTUP", str(tmp_path / "unused_startup.py"))

    result = run_launcher({}, cwd_dir)

    assert result.returncode == 0
    assert result.stdout.startswith("Configuration valid for 127.0.0.1:8000.")
    assert result.stderr == ""
    assert all(not marker.exists() for marker in markers)
    assert canary not in result.stdout + result.stderr


def test_launcher_ignores_decoy_app_and_sitecustomize_in_cwd(tmp_path):
    canary = "decoy-canary-3f9c"
    cwd_dir = tmp_path / "cwd"
    marker_dir = tmp_path / "markers"
    marker_dir.mkdir()

    markers = _write_decoy_python_tree(cwd_dir, marker_dir, "cwd", canary)

    result = run_launcher({}, cwd_dir)

    assert result.returncode == 0
    assert result.stdout.startswith("Configuration valid for 127.0.0.1:8000.")
    assert result.stderr == ""
    assert all(not marker.exists() for marker in markers)
    assert canary not in result.stdout + result.stderr


def test_launcher_subprocesses_leave_backend_tree_unchanged(tmp_path):
    ok_dir = tmp_path / "ok"
    bad_dir = tmp_path / "bad"
    ok_dir.mkdir()
    bad_dir.mkdir()

    before = snapshot_tree(BACKEND_DIR)
    ok_result = run_launcher({}, ok_dir)
    bad_result = run_launcher({"BITESYNC_HOST": "0.0.0.0"}, bad_dir)
    after = snapshot_tree(BACKEND_DIR)

    assert ok_result.returncode == 0
    assert bad_result.returncode == 2
    assert find_snapshot_changes(before, after) == []
