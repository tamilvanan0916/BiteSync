"""Import smoke test for the Phase 3 skeleton.

Imports run in a child interpreter, so this test process stays clean.
The child also confirms that the skeleton loads no web, database, HTTP,
or MCP packages.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]

PACKAGES = [
    "app",
    "app.api",
    "app.api.routes",
    "app.core",
    "app.core.host_validation",
    "app.db",
    "app.schemas",
    "app.services",
    "app.swiggy",
]

FORBIDDEN_MODULES = [
    "uvicorn",
    "fastapi",
    "sqlalchemy",
    "httpx",
    "pydantic",
    "pydantic_settings",
    "dotenv",
    "mcp",
]

CHILD_SCRIPT = """
import importlib
import json
import sys

sys.path.insert(0, sys.argv[3])

for name in json.loads(sys.argv[1]):
    importlib.import_module(name)

host_validation = sys.modules["app.core.host_validation"]
for attr in ("validate_host", "validate_port", "load_bind_settings"):
    assert callable(getattr(host_validation, attr)), attr

forbidden = json.loads(sys.argv[2])
print(json.dumps(sorted(name for name in forbidden if name in sys.modules)))
"""


def clean_env() -> dict[str, str]:
    keys = ("SYSTEMROOT", "PATH", "TEMP", "TMP")
    return {key: os.environ[key] for key in keys if key in os.environ}


def test_skeleton_imports_cleanly_without_heavy_packages(tmp_path):
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            CHILD_SCRIPT,
            json.dumps(PACKAGES),
            json.dumps(FORBIDDEN_MODULES),
            str(BACKEND_DIR),
        ],
        cwd=tmp_path,
        env=clean_env(),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == []


def test_clean_env_strips_unallowlisted_parent_variables(monkeypatch):
    disallowed = {
        "SYSTEMDRIVE": "Z:",
        "WINDIR": r"C:\FakeWin",
        "COMSPEC": r"C:\FakeWin\cmd.exe",
        "PATHEXT": ".FAKE",
        "PYTHONPATH": r"C:\FakePath",
        "PYTHONSTARTUP": r"C:\FakePath\startup.py",
        "BITESYNC_HOST": "0.0.0.0",
        "BITESYNC_PORT": "9999",
        "BITESYNC_PARENT_CANARY": "parent-canary-7c1e",
    }
    for key, value in disallowed.items():
        monkeypatch.setenv(key, value)

    allowed = ("SYSTEMROOT", "PATH", "TEMP", "TMP")
    expected = {key: os.environ[key] for key in allowed if key in os.environ}

    result = clean_env()

    assert result == expected
    assert result is not os.environ
    assert set(result) <= set(allowed)
    assert set(disallowed).isdisjoint(result)


def test_import_smoke_child_isolates_cwd_and_strips_parent_env(tmp_path, monkeypatch):
    disallowed = {
        "SYSTEMDRIVE": "Z:",
        "WINDIR": r"C:\FakeWin",
        "COMSPEC": r"C:\FakeWin\cmd.exe",
        "PATHEXT": ".FAKE",
        "PYTHONPATH": str(tmp_path / "unused_pythonpath"),
        "PYTHONSTARTUP": str(tmp_path / "unused_startup.py"),
        "BITESYNC_PARENT_CANARY": "parent-canary-7c1e",
    }
    for key, value in disallowed.items():
        monkeypatch.setenv(key, value)

    probe_script = (
        "import json, os; "
        'print(json.dumps({"cwd": os.getcwd(), "env_keys": sorted(os.environ)}))'
    )
    result = subprocess.run(
        [sys.executable, "-c", probe_script],
        cwd=tmp_path,
        env=clean_env(),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    payload = json.loads(result.stdout)
    assert Path(payload["cwd"]).resolve() == tmp_path.resolve()
    assert set(disallowed).isdisjoint(payload["env_keys"])
    assert "parent-canary-7c1e" not in result.stdout + result.stderr


def _write_decoy_app(root: Path, marker_dir: Path, prefix: str, canary: str) -> list[Path]:
    pkg_dir = root / "app"
    core_dir = pkg_dir / "core"
    core_dir.mkdir(parents=True)
    app_marker = marker_dir / f"{prefix}_app.marker"
    hv_marker = marker_dir / f"{prefix}_host_validation.marker"
    (pkg_dir / "__init__.py").write_text(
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
    return [app_marker, hv_marker]


def test_import_smoke_loads_backend_not_decoy_cwd_or_pythonpath(tmp_path, monkeypatch):
    canary = "decoy-canary-4b2a"
    cwd_dir = tmp_path / "cwd"
    pythonpath_dir = tmp_path / "decoy_pythonpath"
    marker_dir = tmp_path / "markers"
    cwd_dir.mkdir()
    pythonpath_dir.mkdir()
    marker_dir.mkdir()

    markers = _write_decoy_app(cwd_dir, marker_dir, "cwd", canary)
    markers.extend(_write_decoy_app(pythonpath_dir, marker_dir, "pythonpath", canary))
    monkeypatch.setenv("PYTHONPATH", str(pythonpath_dir))

    resolve_script = """
import importlib
import json
import sys

sys.path.insert(0, sys.argv[2])
for name in json.loads(sys.argv[1]):
    importlib.import_module(name)

print(
    json.dumps(
        {
            "app_file": sys.modules["app"].__file__,
            "hv_file": sys.modules["app.core.host_validation"].__file__,
        }
    )
)
"""
    result = subprocess.run(
        [sys.executable, "-c", resolve_script, json.dumps(PACKAGES), str(BACKEND_DIR)],
        cwd=cwd_dir,
        env=clean_env(),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    payload = json.loads(result.stdout)
    backend_resolved = BACKEND_DIR.resolve()
    assert Path(payload["app_file"]).resolve().is_relative_to(backend_resolved)
    assert Path(payload["hv_file"]).resolve().is_relative_to(backend_resolved)
    assert all(not marker.exists() for marker in markers)
    assert canary not in result.stdout + result.stderr
