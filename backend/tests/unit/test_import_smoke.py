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


def test_skeleton_imports_cleanly_without_heavy_packages():
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            CHILD_SCRIPT,
            json.dumps(PACKAGES),
            json.dumps(FORBIDDEN_MODULES),
        ],
        cwd=BACKEND_DIR,
        env=clean_env(),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == []
