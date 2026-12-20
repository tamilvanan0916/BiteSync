"""Regression tests for Stage 6G CORS headers on unexpected HTTP 500 responses (S-3)."""

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.errors import _append_vary_origin, register_exception_handlers
from app.main import (
    MAX_JSON_BODY_BYTES,
    _MaxJsonBodySizeMiddleware,
    _NoSniffMiddleware,
    create_app,
)

EXPECTED_500 = {
    "error": {
        "code": "INTERNAL_ERROR",
        "message": "An unexpected error occurred.",
    }
}


def _make_settings(
    tmp_path: Path,
    *,
    frontend_origin: str = "http://127.0.0.1:5173",
) -> Settings:
    return Settings(
        host="127.0.0.1",
        port=8000,
        frontend_origin=frontend_origin,
        database_path=tmp_path / "stage6g" / "bitesync.db",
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


def test_unexpected_500_cors_headers_and_sanitization(tmp_path):
    app = create_app(_make_settings(tmp_path, frontend_origin="http://127.0.0.1:5173"))

    @app.get("/api/_test-stage6g-boom")
    def _boom():
        raise RuntimeError("SECRET_6G_TRACE SELECT secret FROM hidden")

    with TestClient(app, raise_server_exceptions=False) as client:
        # 1. Exact configured origin receives Access-Control-Allow-Origin + Vary + nosniff.
        allowed = client.get(
            "/api/_test-stage6g-boom",
            headers={"Origin": "http://127.0.0.1:5173"},
        )
        assert allowed.status_code == 500
        assert allowed.json() == EXPECTED_500
        assert allowed.headers.get("access-control-allow-origin") == "http://127.0.0.1:5173"
        assert allowed.headers.get("access-control-allow-credentials") is None
        assert allowed.headers.get("vary") == "Origin"
        assert allowed.headers.get("x-content-type-options") == "nosniff"
        assert "SECRET_6G_TRACE" not in allowed.text
        assert "SELECT secret" not in allowed.text
        assert "Traceback" not in allowed.text

        # 2. Untrusted origins never receive Access-Control-Allow-Origin.
        for bad_origin in (
            "http://localhost:5173",
            "http://127.0.0.1:9999",
            "https://127.0.0.1:5173",
            "http://evil.example",
            "HTTP://127.0.0.1:5173",
            "*",
        ):
            denied = client.get(
                "/api/_test-stage6g-boom",
                headers={"Origin": bad_origin},
            )
            assert denied.status_code == 500
            assert denied.json() == EXPECTED_500
            assert denied.headers.get("access-control-allow-origin") is None
            assert denied.headers.get("vary") == "Origin"
            assert denied.headers.get("x-content-type-options") == "nosniff"

        # 3. Duplicated Origin headers are rejected safely.
        for dup_origins in (
            [("Origin", "http://127.0.0.1:5173"), ("Origin", "http://evil.example")],
            [("Origin", "http://127.0.0.1:5173"), ("Origin", "http://127.0.0.1:5173")],
        ):
            dup = client.get("/api/_test-stage6g-boom", headers=dup_origins)
            assert dup.status_code == 500
            assert dup.json() == EXPECTED_500
            assert dup.headers.get("access-control-allow-origin") is None
            assert dup.headers.get("x-content-type-options") == "nosniff"

        # 4. Request without Origin omits Access-Control-Allow-Origin and keeps envelope/nosniff.
        no_origin = client.get("/api/_test-stage6g-boom")
        assert no_origin.status_code == 500
        assert no_origin.json() == EXPECTED_500
        assert no_origin.headers.get("access-control-allow-origin") is None
        assert no_origin.headers.get("vary") == "Origin"
        assert no_origin.headers.get("x-content-type-options") == "nosniff"


def test_custom_origin_normal_cors_preflight_and_middleware_unchanged(tmp_path):
    app = create_app(_make_settings(tmp_path, frontend_origin="http://127.0.0.1:6123"))

    @app.get("/api/_test-stage6g-custom-boom")
    def _boom():
        raise RuntimeError("CUSTOM_BOOM")

    assert [m.cls for m in app.user_middleware] == [
        _NoSniffMiddleware,
        CORSMiddleware,
        _MaxJsonBodySizeMiddleware,
    ]

    with TestClient(app, raise_server_exceptions=False) as client:
        # Custom origin allowed on 500; old default 5173 rejected.
        ok_500 = client.get(
            "/api/_test-stage6g-custom-boom",
            headers={"Origin": "http://127.0.0.1:6123"},
        )
        assert ok_500.status_code == 500
        assert ok_500.headers.get("access-control-allow-origin") == "http://127.0.0.1:6123"
        old_500 = client.get(
            "/api/_test-stage6g-custom-boom",
            headers={"Origin": "http://127.0.0.1:5173"},
        )
        assert old_500.headers.get("access-control-allow-origin") is None

        # Normal successful CORS responses remain unchanged.
        health_ok = client.get("/api/health", headers={"Origin": "http://127.0.0.1:6123"})
        assert health_ok.status_code == 200
        assert health_ok.headers.get("access-control-allow-origin") == "http://127.0.0.1:6123"
        assert health_ok.headers.get("x-content-type-options") == "nosniff"
        health_bad = client.get("/api/health", headers={"Origin": "http://localhost:6123"})
        assert health_bad.headers.get("access-control-allow-origin") is None

        # Preflight OPTIONS behaviour remains unchanged.
        pre_ok = client.options(
            "/api/groups",
            headers={
                "Origin": "http://127.0.0.1:6123",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Content-Type",
            },
        )
        assert pre_ok.status_code == 200
        assert pre_ok.headers.get("access-control-allow-origin") == "http://127.0.0.1:6123"
        assert "POST" in pre_ok.headers.get("access-control-allow-methods", "")
        pre_bad = client.options(
            "/api/groups",
            headers={
                "Origin": "http://localhost:6123",
                "Access-Control-Request-Method": "POST",
            },
        )
        assert pre_bad.status_code == 400
        assert pre_bad.headers.get("access-control-allow-origin") is None

        # 413 body-size middleware still preserves CORS and nosniff.
        over = client.post(
            "/api/demo-session",
            content=b"{}" + b" " * (MAX_JSON_BODY_BYTES - 1),
            headers={
                "Content-Type": "application/json",
                "Origin": "http://127.0.0.1:6123",
            },
        )
        assert over.status_code == 413
        assert over.headers.get("access-control-allow-origin") == "http://127.0.0.1:6123"
        assert over.headers.get("x-content-type-options") == "nosniff"


def test_append_vary_origin_and_standalone_app_without_settings():
    h1: dict[str, str] = {}
    _append_vary_origin(h1)
    assert h1 == {"Vary": "Origin"}

    h2 = {"vary": "Accept-Encoding, Origin"}
    _append_vary_origin(h2)
    assert h2 == {"vary": "Accept-Encoding, Origin"}

    h3 = {"Vary": "Accept-Encoding"}
    _append_vary_origin(h3)
    assert h3 == {"Vary": "Accept-Encoding, Origin"}

    standalone = FastAPI()
    register_exception_handlers(standalone)

    @standalone.get("/boom")
    def _boom():
        raise RuntimeError("NO_SETTINGS_BOOM")

    with TestClient(standalone, raise_server_exceptions=False) as client:
        resp = client.get("/boom", headers={"Origin": "http://127.0.0.1:5173"})
    assert resp.status_code == 500
    assert resp.json() == EXPECTED_500
    assert resp.headers.get("access-control-allow-origin") is None
    assert resp.headers.get("vary") == "Origin"
    assert resp.headers.get("x-content-type-options") == "nosniff"
