"""Isolated tests for explicit python -m app.cli --seed behavior."""

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

from sqlalchemy import func, select

from app import cli
from app.core.errors import DatabaseBusyError
from app.db.base import SchemaMeta
from app.db.models import Campus, MenuItem, Restaurant
from app.db.session import create_session_factory, create_sqlite_engine, read_session, write_transaction
from tests.helpers import find_snapshot_changes, snapshot_tree

BACKEND_DIR = Path(__file__).resolve().parents[2]
SAFE_ENV_KEYS = ("SYSTEMROOT", "PATH", "TEMP", "TMP")


def _clean_env(extra_env: dict[str, str]) -> dict[str, str]:
    env = {key: os.environ[key] for key in SAFE_ENV_KEYS if key in os.environ}
    env.update(extra_env)
    return env


def test_cli_seed_initializes_is_idempotent_and_preserves_edits(tmp_path):
    db_path = tmp_path / "seed_cli" / "bitesync.db"
    env = _clean_env(
        {
            "BITESYNC_ENV_FILE": "",
            "BITESYNC_DATABASE_PATH": str(db_path),
            "PYTHONPATH": str(BACKEND_DIR),
        }
    )

    before = snapshot_tree(BACKEND_DIR)
    first = subprocess.run(
        [sys.executable, "-m", "app.cli", "--seed"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    after = snapshot_tree(BACKEND_DIR)

    assert first.returncode == 0, first.stderr
    assert first.stderr == ""
    assert first.stdout.startswith("Simulated catalog seed completed. ")
    assert str(db_path) not in first.stdout
    payload1 = json.loads(first.stdout.split(". ", 1)[1])
    assert payload1 == {
        "data_source": "simulated",
        "inserted": {"campuses": 1, "menu_items": 18, "restaurants": 4},
    }
    assert db_path.exists()
    assert find_snapshot_changes(before, after) == []

    # Verify schema version and simulated rows, then edit two rows.
    engine = create_sqlite_engine(db_path)
    try:
        sf = create_session_factory(engine)
        with read_session(sf) as session:
            ver = session.execute(
                select(SchemaMeta.value).where(SchemaMeta.key == "schema_version")
            ).scalar_one()
            assert ver == "5"
            assert session.execute(select(func.count(Campus.id))).scalar_one() == 1
            assert session.execute(select(func.count(Restaurant.id))).scalar_one() == 4
            assert session.execute(select(func.count(MenuItem.id))).scalar_one() == 18

        with write_transaction(sf) as session:
            session.get(Campus, "campus_main_01").name = "Custom Campus Name"
            session.get(MenuItem, "item_sim_0101").unit_price_paise = 19900
    finally:
        engine.dispose()

    # Re-running --seed must insert 0 rows and preserve existing edits.
    second = subprocess.run(
        [sys.executable, "-m", "app.cli", "--seed"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert second.returncode == 0, second.stderr
    assert second.stderr == ""
    payload2 = json.loads(second.stdout.split(". ", 1)[1])
    assert payload2 == {
        "data_source": "simulated",
        "inserted": {"campuses": 0, "menu_items": 0, "restaurants": 0},
    }

    engine = create_sqlite_engine(db_path)
    try:
        sf = create_session_factory(engine)
        with read_session(sf) as session:
            assert session.get(Campus, "campus_main_01").name == "Custom Campus Name"
            assert session.get(MenuItem, "item_sim_0101").unit_price_paise == 19900
            assert session.execute(select(func.count(MenuItem.id))).scalar_one() == 18
    finally:
        engine.dispose()


def test_cli_import_no_action_check_config_and_conflicts_do_not_seed(tmp_path):
    db_path = tmp_path / "untouched" / "bitesync.db"
    env = _clean_env(
        {
            "BITESYNC_ENV_FILE": "",
            "BITESYNC_DATABASE_PATH": str(db_path),
            "PYTHONPATH": str(BACKEND_DIR),
        }
    )

    # Importing app.cli and app.db.seed causes zero DB or directory creation.
    imp = subprocess.run(
        [
            sys.executable,
            "-c",
            "import app.cli, app.db.seed, sys; "
            "assert 'fastapi' not in sys.modules; "
            "assert 'uvicorn' not in sys.modules",
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert imp.returncode == 0, imp.stderr
    assert not db_path.parent.exists()

    # --check-config remains side-effect-free.
    chk = subprocess.run(
        [sys.executable, "-m", "app.cli", "--check-config"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert chk.returncode == 0, chk.stderr
    assert not db_path.parent.exists()

    # No action, conflicting flags, and invalid flag all exit 2 with no DB side effects.
    for args in ([], ["--seed", "--check-config"], ["--unknown-flag"]):
        res = subprocess.run(
            [sys.executable, "-m", "app.cli", *args],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert res.returncode == 2
        assert res.stdout == ""
        assert res.stderr != ""
        assert not db_path.parent.exists()


def test_cli_seed_schema_version_mismatch_is_non_destructive(tmp_path):
    db_path = tmp_path / "legacy_incompatible" / "bitesync.db"
    db_path.parent.mkdir(parents=True)
    with sqlite3.connect(db_path) as conn:
        conn.execute("CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.execute("INSERT INTO schema_meta (key, value) VALUES ('schema_version', '99')")
        conn.execute("CREATE TABLE sentinel (id INTEGER PRIMARY KEY, label TEXT NOT NULL)")
        conn.execute("INSERT INTO sentinel (id, label) VALUES (1, 'keep_me')")
        conn.commit()

    env = _clean_env(
        {
            "BITESYNC_ENV_FILE": "",
            "BITESYNC_DATABASE_PATH": str(db_path),
            "PYTHONPATH": str(BACKEND_DIR),
        }
    )
    res = subprocess.run(
        [sys.executable, "-m", "app.cli", "--seed"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert res.returncode == 2
    assert res.stdout == ""
    assert "Unsupported database schema version" in res.stderr
    assert str(db_path) not in res.stderr

    with sqlite3.connect(db_path) as conn:
        ver = conn.execute("SELECT value FROM schema_meta WHERE key = 'schema_version'").fetchone()
        label = conn.execute("SELECT label FROM sentinel WHERE id = 1").fetchone()
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
    assert ver == ("99",)
    assert label == ("keep_me",)
    assert "campuses" not in tables


def test_cli_seed_config_and_runtime_failures_are_sanitized(tmp_path, monkeypatch, capsys):
    # Invalid config fails closed without creating the database or leaking canary values.
    canary = "SEED_SECRET_CANARY_9876"
    db_path = tmp_path / "bad_cfg" / "bitesync.db"
    monkeypatch.setenv("BITESYNC_ENV_FILE", "")
    monkeypatch.setenv("BITESYNC_HOST", canary)
    monkeypatch.setenv("BITESYNC_DATABASE_PATH", str(db_path))

    code_cfg = cli.main(["--seed"])
    captured = capsys.readouterr()
    assert code_cfg == 2
    assert captured.out == ""
    assert "BITESYNC_HOST" in captured.err
    assert canary not in captured.err
    assert not db_path.parent.exists()

    # Valid config with runtime failures inside seed_simulated_catalog() disposes engine safely.
    monkeypatch.setenv("BITESYNC_HOST", "127.0.0.1")
    disposed = []

    class _FakeEngine:
        def dispose(self) -> None:
            disposed.append(True)

    import app.db.seed as seed_mod
    import app.db.session as session_mod

    monkeypatch.setattr(session_mod, "create_sqlite_engine", lambda _p: _FakeEngine())
    monkeypatch.setattr(session_mod, "init_db", lambda _e: None)
    monkeypatch.setattr(session_mod, "create_session_factory", lambda _e: object())

    def _boom(_sf):
        raise RuntimeError(f"SECRET_PATH_{canary}")

    monkeypatch.setattr(seed_mod, "seed_simulated_catalog", _boom)
    assert cli.main(["--seed"]) == 2
    captured_err = capsys.readouterr()
    assert captured_err.out == ""
    assert captured_err.err.strip() == "Simulated catalog seeding failed."
    assert canary not in captured_err.err
    assert disposed == [True]

    def _busy(_sf):
        raise DatabaseBusyError()

    monkeypatch.setattr(seed_mod, "seed_simulated_catalog", _busy)
    assert cli.main(["--seed"]) == 2
    captured_busy = capsys.readouterr()
    assert captured_busy.out == ""
    assert captured_busy.err.strip() == "Database is temporarily busy."
    assert disposed == [True, True]


def test_demo_seed_survives_repeat_start_and_rebuilds_empty_database(tmp_path):
    for filename, expected in [("first.db", 1600), ("first.db", 0), ("fresh.db", 1600)]:
        env = _clean_env({
            "BITESYNC_ENV_FILE": "",
            "BITESYNC_DATABASE_PATH": str(tmp_path / filename),
        })
        result = subprocess.run(
            [sys.executable, "-m", "app.cli", "--seed-demo"],
            cwd=BACKEND_DIR, env=env, capture_output=True, text=True, timeout=60,
        )
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout.split(". ", 1)[1])["inserted"]["synthetic_baskets"] == expected
