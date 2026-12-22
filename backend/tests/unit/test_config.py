"""Unit tests for Phase 4 Step 1 core modules.

All tests disable or isolate dotenv via BITESYNC_ENV_FILE and use tmp_path
exclusively. No database file or directory is created anywhere in backend/.
"""

import logging
import threading
from pathlib import Path

import pytest

from tests.helpers import snapshot_tree

from app.core.config import (
    BACKEND_DIR,
    DATABASE_PATH_REJECTED_MESSAGE,
    ENV_FILE_REJECTED_MESSAGE,
    FRONTEND_ORIGIN_REJECTED_MESSAGE,
    TOKEN_DIR_REJECTED_MESSAGE,
    load_settings,
    resolve_env_file,
    validate_database_path,
    validate_frontend_origin,
    validate_swiggy_token_dir,
)
from app.core.errors import ConfigError, error_payload
from app.core.host_validation import HOST_REJECTED_MESSAGE, PORT_REJECTED_MESSAGE
from app.core.logging import DEFAULT_LOG_LEVEL, get_logger, log_event
from app.core.rate_limit import SlidingWindowRateLimiter
from app.core.security import (
    DEMO_TOKEN_KIND,
    MEMBER_TOKEN_KIND,
    generate_token,
    hash_token,
    verify_token_digest,
    verify_token_kind,
)

ENV_KEYS = (
    "BITESYNC_ENV_FILE",
    "BITESYNC_HOST",
    "BITESYNC_PORT",
    "BITESYNC_FRONTEND_ORIGIN",
    "BITESYNC_DATABASE_PATH",
    "BITESYNC_SWIGGY_TOKEN_DIR",
    "BITESYNC_MAX_GROUP_SIZE",
    "BITESYNC_SHARED_CHARGE_SIMULATED_PAISE",
    "BITESYNC_SOLO_FEE_ASSUMED_PAISE",
    "BITESYNC_DEMO_SESSION_TTL_SECONDS",
    "BITESYNC_DEMO_SESSION_MAX_ACTIVE",
    "BITESYNC_RATE_LIMIT_HEALTH_PER_MIN",
    "BITESYNC_RATE_LIMIT_DEMO_SESSION_PER_MIN",
)


@pytest.fixture
def clean_bitesync_env(monkeypatch):
    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def _make_fake_repo(tmp_path: Path) -> tuple[Path, Path]:
    repo_root = tmp_path / "repo"
    backend_dir = repo_root / "backend"
    backend_dir.mkdir(parents=True)
    return repo_root, backend_dir


# --- config precedence & BITESYNC_ENV_FILE ---------------------------------


def test_config_precedence_env_over_dotenv_over_defaults(
    tmp_path,
    monkeypatch,
    clean_bitesync_env,
):
    repo_root, backend_dir = _make_fake_repo(tmp_path)
    dotenv_file = backend_dir / ".env"
    dotenv_file.write_text(
        "BITESYNC_HOST=\n"
        "BITESYNC_PORT=9001\n"
        "BITESYNC_FRONTEND_ORIGIN=http://127.0.0.1:5174\n"
        "BITESYNC_SWIGGY_TOKEN_DIR=\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("BITESYNC_HOST", "127.0.0.1")
    monkeypatch.setenv("BITESYNC_PORT", "9002")

    settings = load_settings(backend_dir=backend_dir, repo_root=repo_root)

    assert settings.env_source == "default_env"
    assert settings.host == "127.0.0.1"
    assert settings.port == 9002
    assert settings.frontend_origin == "http://127.0.0.1:5174"
    assert settings.max_group_size == 10
    assert settings.shared_charge_simulated_paise == 3000
    assert settings.solo_fee_assumed_paise == 3000
    assert settings.swiggy_token_dir is None
    assert "BITESYNC_FRONTEND_ORIGIN" not in __import__("os").environ


def test_env_file_unset_missing_default_uses_defaults(tmp_path, clean_bitesync_env):
    repo_root, backend_dir = _make_fake_repo(tmp_path)

    settings = load_settings(backend_dir=backend_dir, repo_root=repo_root)

    assert settings.env_source == "absent"
    assert settings.host == "127.0.0.1"
    assert settings.port == 8000
    assert settings.frontend_origin == "http://127.0.0.1:5173"
    assert settings.database_path == (backend_dir / "data" / "bitesync.db").resolve()
    assert not (backend_dir / "data").exists()
    assert not settings.database_path.exists()


def test_env_file_empty_string_disables_dotenv(
    tmp_path,
    monkeypatch,
    clean_bitesync_env,
):
    repo_root, backend_dir = _make_fake_repo(tmp_path)
    (backend_dir / ".env").write_text("BITESYNC_PORT=9123\n", encoding="utf-8")
    monkeypatch.setenv("BITESYNC_ENV_FILE", "")

    settings = load_settings(backend_dir=backend_dir, repo_root=repo_root)

    assert settings.env_source == "disabled"
    assert settings.port == 8000


def test_env_file_relative_resolves_against_backend_dir_not_cwd(
    tmp_path,
    monkeypatch,
    clean_bitesync_env,
):
    repo_root, backend_dir = _make_fake_repo(tmp_path)
    other_cwd = tmp_path / "other_cwd"
    other_cwd.mkdir()
    (backend_dir / "custom.env").write_text("BITESYNC_PORT=8111\n", encoding="utf-8")
    (other_cwd / "custom.env").write_text("BITESYNC_PORT=9999\n", encoding="utf-8")
    monkeypatch.chdir(other_cwd)
    monkeypatch.setenv("BITESYNC_ENV_FILE", "custom.env")

    settings = load_settings(backend_dir=backend_dir, repo_root=repo_root)

    assert settings.env_source == "custom_env"
    assert settings.port == 8111


def test_env_file_missing_directory_whitespace_or_bad_utf8_fails_closed(
    tmp_path,
    monkeypatch,
    clean_bitesync_env,
):
    repo_root, backend_dir = _make_fake_repo(tmp_path)
    subdir = tmp_path / "adir"
    subdir.mkdir()
    bad_utf8 = tmp_path / "bad.env"
    bad_utf8.write_bytes(b"\xff\xfeSECRET_VALUE")

    for bad_value in ("   ", str(tmp_path / "missing_secret_name.env"), str(subdir), str(bad_utf8)):
        monkeypatch.setenv("BITESYNC_ENV_FILE", bad_value)
        with pytest.raises(ConfigError) as exc_info:
            load_settings(backend_dir=backend_dir, repo_root=repo_root)
        assert exc_info.value.issues == (("BITESYNC_ENV_FILE", ENV_FILE_REJECTED_MESSAGE),)
        assert "SECRET_VALUE" not in str(exc_info.value)
        assert "missing_secret_name" not in str(exc_info.value)


def test_env_file_inside_dotenv_is_not_loaded_recursively(
    tmp_path,
    monkeypatch,
    clean_bitesync_env,
):
    repo_root, backend_dir = _make_fake_repo(tmp_path)
    nested = tmp_path / "nested.env"
    nested.write_text("BITESYNC_PORT=9444\n", encoding="utf-8")
    outer = tmp_path / "outer.env"
    outer.write_text(f"BITESYNC_ENV_FILE={nested}\n", encoding="utf-8")
    monkeypatch.setenv("BITESYNC_ENV_FILE", str(outer))

    settings = load_settings(backend_dir=backend_dir, repo_root=repo_root)

    assert settings.env_source == "custom_env"
    assert settings.port == 8000


def test_env_example_parses_cleanly(clean_bitesync_env, monkeypatch):
    monkeypatch.setenv("BITESYNC_ENV_FILE", str(BACKEND_DIR / ".env.example"))

    before = snapshot_tree(BACKEND_DIR)
    settings = load_settings()

    assert settings.env_source == "custom_env"
    assert settings.host == "127.0.0.1"
    assert settings.port == 8000
    assert settings.frontend_origin == "http://127.0.0.1:5173"
    assert settings.database_path == (BACKEND_DIR / "data" / "bitesync.db").resolve()
    assert settings.swiggy_token_dir is None
    assert snapshot_tree(BACKEND_DIR) == before


# --- BITESYNC_DATABASE_PATH ------------------------------------------------


def test_database_path_resolution_and_no_disk_creation(
    tmp_path,
    monkeypatch,
    clean_bitesync_env,
):
    repo_root, backend_dir = _make_fake_repo(tmp_path)
    other_cwd = tmp_path / "cwd"
    other_cwd.mkdir()
    monkeypatch.chdir(other_cwd)
    monkeypatch.setenv("BITESYNC_ENV_FILE", "")
    monkeypatch.setenv("BITESYNC_DATABASE_PATH", "./nested/test.db")

    settings = load_settings(backend_dir=backend_dir, repo_root=repo_root)

    expected = (backend_dir / "nested" / "test.db").resolve()
    assert settings.database_path == expected
    assert settings.database_is_relative_to_backend is True
    assert not (backend_dir / "nested").exists()
    assert not (other_cwd / "nested").exists()


def test_database_path_allows_absolute_path_without_creating_it(
    tmp_path,
    monkeypatch,
    clean_bitesync_env,
):
    repo_root, backend_dir = _make_fake_repo(tmp_path)
    abs_db = tmp_path / "external_dir" / "bitesync.db"
    monkeypatch.setenv("BITESYNC_ENV_FILE", "")
    monkeypatch.setenv("BITESYNC_DATABASE_PATH", str(abs_db))

    settings = load_settings(backend_dir=backend_dir, repo_root=repo_root)

    assert settings.database_path == abs_db.resolve()
    assert settings.database_is_relative_to_backend is False
    assert not abs_db.parent.exists()


@pytest.mark.parametrize(
    "bad_db",
    [
        "",
        "   ",
        ":memory:",
        ":MEMORY:",
        "file::memory:?cache=shared",
        "../outside.db",
        "data/../../outside.db",
        ".",
        "data/",
        "bad\x00.db",
        " ./data/bitesync.db",
    ],
)
def test_database_path_rejects_invalid_values(tmp_path, bad_db):
    _repo_root, backend_dir = _make_fake_repo(tmp_path)
    with pytest.raises(ValueError) as exc_info:
        validate_database_path(bad_db, backend_dir=backend_dir)
    assert str(exc_info.value) == DATABASE_PATH_REJECTED_MESSAGE


def test_database_path_rejects_existing_directory(tmp_path):
    _repo_root, backend_dir = _make_fake_repo(tmp_path)
    existing_dir = backend_dir / "data"
    existing_dir.mkdir()
    with pytest.raises(ValueError) as exc_info:
        validate_database_path("./data", backend_dir=backend_dir)
    assert str(exc_info.value) == DATABASE_PATH_REJECTED_MESSAGE


# --- host, port, origin, token dir & redaction -----------------------------


@pytest.mark.parametrize(
    "bad_origin",
    [
        "http://localhost:5173",
        "https://127.0.0.1:5173",
        "http://0.0.0.0:5173",
        "http://[::1]:5173",
        "http://127.0.0.1:80",
        "http://127.0.0.1:70000",
        "http://127.0.0.1:05173",
        "http://127.0.0.1:5173/",
        "http://127.0.0.1:5173/app",
        "http://127.0.0.1:5173?x=1",
        "http://user@127.0.0.1:5173",
        " http://127.0.0.1:5173",
        "",
    ],
)
def test_frontend_origin_rejects_invalid_values(bad_origin):
    with pytest.raises(ValueError) as exc_info:
        validate_frontend_origin(bad_origin)
    assert str(exc_info.value) == FRONTEND_ORIGIN_REJECTED_MESSAGE


def test_swiggy_token_dir_validation_never_reads_or_creates(tmp_path):
    repo_root, backend_dir = _make_fake_repo(tmp_path)
    outside = tmp_path / "external_tokens_not_created"

    assert validate_swiggy_token_dir(None, backend_dir=backend_dir, repo_root=repo_root) is None
    assert validate_swiggy_token_dir("", backend_dir=backend_dir, repo_root=repo_root) is None
    resolved = validate_swiggy_token_dir(
        str(outside),
        backend_dir=backend_dir,
        repo_root=repo_root,
    )
    assert resolved == outside.resolve()
    assert not outside.exists()

    for inside in (str(repo_root), str(backend_dir / "tokens"), "tokens"):
        with pytest.raises(ValueError) as exc_info:
            validate_swiggy_token_dir(inside, backend_dir=backend_dir, repo_root=repo_root)
        assert str(exc_info.value) == TOKEN_DIR_REJECTED_MESSAGE


def test_config_errors_and_repr_never_leak_canary(
    tmp_path,
    monkeypatch,
    clean_bitesync_env,
):
    repo_root, backend_dir = _make_fake_repo(tmp_path)
    canary = "SUPER_SECRET_CANARY_9821"
    monkeypatch.setenv("BITESYNC_ENV_FILE", "")
    monkeypatch.setenv("BITESYNC_HOST", canary)
    monkeypatch.setenv("BITESYNC_PORT", canary)

    with pytest.raises(ConfigError) as exc_info:
        load_settings(backend_dir=backend_dir, repo_root=repo_root)

    message = str(exc_info.value)
    assert canary not in message
    assert HOST_REJECTED_MESSAGE in message
    assert PORT_REJECTED_MESSAGE in message

    monkeypatch.setenv("BITESYNC_HOST", "127.0.0.1")
    monkeypatch.setenv("BITESYNC_PORT", "8000")
    token_dir = tmp_path / f"tok_{canary}"
    monkeypatch.setenv("BITESYNC_SWIGGY_TOKEN_DIR", str(token_dir))
    settings = load_settings(backend_dir=backend_dir, repo_root=repo_root)

    assert canary not in repr(settings)
    assert canary not in str(settings)
    summary = settings.safe_summary()
    assert canary not in str(summary)
    assert summary["swiggy_token_dir_configured"] is True


def test_resolve_env_file_uses_explicit_mapping(tmp_path):
    _repo_root, backend_dir = _make_fake_repo(tmp_path)
    assert resolve_env_file({}, backend_dir=backend_dir) == (None, "absent")
    assert resolve_env_file({"BITESYNC_ENV_FILE": ""}, backend_dir=backend_dir) == (
        None,
        "disabled",
    )


# --- logging, errors, security, rate_limit ---------------------------------


def test_logging_defaults_to_warning_and_filters_fields(caplog):
    assert DEFAULT_LOG_LEVEL == logging.WARNING
    log = get_logger("test_step1")
    with caplog.at_level(logging.INFO, logger=log.name):
        log_event(
            log,
            logging.WARNING,
            "config_checked",
            component="cli",
            status="ok",
            token="SECRET_TOKEN_123",
            secret="SECRET_VAL_456",
            path=r"C:\secret\path",
            env="SECRET_ENV_789",
        )
    assert len(caplog.records) == 1
    msg = caplog.records[0].getMessage()
    assert "event=config_checked" in msg
    assert "component=cli" in msg
    assert "status=ok" in msg
    assert "SECRET_TOKEN_123" not in msg
    assert "SECRET_VAL_456" not in msg
    assert "SECRET_ENV_789" not in msg
    assert "secret\\path" not in msg


def test_error_payload_envelope():
    assert error_payload("UNAUTHORIZED", "Authentication required.") == {
        "error": {"code": "UNAUTHORIZED", "message": "Authentication required."}
    }


def test_security_token_generation_hashing_and_kind():
    token = generate_token()
    assert len(token) >= 43
    digest = hash_token(token)
    assert len(digest) == 64
    assert token not in digest
    assert verify_token_digest(token, digest) is True
    assert verify_token_digest("wrong", digest) is False
    assert verify_token_digest("", digest) is False
    assert verify_token_kind(DEMO_TOKEN_KIND, DEMO_TOKEN_KIND) is True
    assert verify_token_kind(DEMO_TOKEN_KIND, MEMBER_TOKEN_KIND) is False


def test_rate_limiter_sliding_window_and_thread_safety():
    now = [100.0]
    limiter = SlidingWindowRateLimiter(clock=lambda: now[0])

    assert limiter.check("k", limit=2, window_seconds=60.0) == (True, 0)
    assert limiter.check("k", limit=2, window_seconds=60.0) == (True, 0)
    allowed, retry_after = limiter.check("k", limit=2, window_seconds=60.0)
    assert allowed is False
    assert retry_after == 60

    now[0] += 60.0
    assert limiter.check("k", limit=2, window_seconds=60.0) == (True, 0)

    # Concurrent calls must never allow more than limit.
    concurrent = SlidingWindowRateLimiter(clock=lambda: 500.0)
    results: list[bool] = []
    lock = threading.Lock()

    def worker() -> None:
        ok, _ = concurrent.check("shared", limit=5, window_seconds=60.0)
        with lock:
            results.append(ok)

    threads = [threading.Thread(target=worker) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sum(results) == 5
