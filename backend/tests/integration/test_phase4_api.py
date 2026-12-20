"""Integration tests for Phase 4 FastAPI endpoints, headers, CORS, and errors.

All databases live strictly inside pytest tmp_path. No live Swiggy calls or
listening sockets are used.
"""

from pathlib import Path

from fastapi import Depends
from fastapi.testclient import TestClient

from app.api.deps import require_demo_session
from app.core.config import Settings
from app.main import create_app
from app.services.demo_session_service import DemoSessionService, VerifiedDemoSession


def _make_settings(
    tmp_path: Path,
    *,
    frontend_origin: str = "http://127.0.0.1:5173",
    token_dir: Path | None = None,
    max_active: int = 50,
    health_limit: int = 60,
    demo_limit: int = 10,
) -> Settings:
    return Settings(
        host="127.0.0.1",
        port=8000,
        frontend_origin=frontend_origin,
        database_path=tmp_path / "api_data" / "bitesync.db",
        swiggy_token_dir=token_dir,
        max_group_size=10,
        shared_charge_simulated_paise=3000,
        solo_fee_assumed_paise=3000,
        demo_session_ttl_seconds=7200,
        demo_session_max_active=max_active,
        rate_limit_health_per_min=health_limit,
        rate_limit_demo_session_per_min=demo_limit,
        env_source="disabled",
        database_is_relative_to_backend=False,
    )


def test_health_endpoint_readiness_headers_and_redaction(tmp_path):
    token_dir = tmp_path / "SECRET_TOKEN_DIR_XYZ"
    settings = _make_settings(tmp_path, token_dir=token_dir)
    app = create_app(settings)

    # Engine/database directory must not be created until lifespan startup.
    assert not settings.database_path.parent.exists()

    with TestClient(app) as client:
        assert settings.database_path.exists()
        resp = client.get("/api/health")

    assert resp.status_code == 200
    assert resp.headers.get("x-content-type-options") == "nosniff"
    body = resp.json()
    assert body == {
        "status": "ok",
        "db_ready": True,
        "env_source": "disabled",
        "swiggy_token_dir_configured": True,
        "swiggy_connected": False,
        "pooled_ordering_available": False,
        "host": "127.0.0.1",
        "port": 8000,
        "shared_charge_simulated_paise": 3000,
        "solo_fee_assumed_paise": 3000,
        "single_worker_only": True,
        "openapi_enabled": True,
    }
    assert "SECRET_TOKEN_DIR_XYZ" not in resp.text
    assert str(settings.database_path) not in resp.text


def test_health_rate_limit_returns_429_with_retry_after(tmp_path):
    settings = _make_settings(tmp_path, health_limit=2)
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/health").status_code == 200
        limited = client.get("/api/health")

    assert limited.status_code == 429
    assert int(limited.headers["retry-after"]) >= 1
    assert limited.json() == {
        "error": {
            "code": "RATE_LIMITED",
            "message": "Rate limit exceeded.",
        }
    }


def test_demo_session_create_headers_empty_body_and_limits(tmp_path):
    settings = _make_settings(tmp_path, max_active=2, demo_limit=3)
    with TestClient(create_app(settings)) as client:
        r1 = client.post("/api/demo-session")
        assert r1.status_code == 201
        assert r1.headers.get("cache-control") == "no-store"
        assert r1.headers.get("x-content-type-options") == "nosniff"
        data1 = r1.json()
        assert len(data1["demo_token"]) >= 43
        assert data1["token_kind"] == "demo"
        assert data1["expires_at"].endswith("Z")

        # Empty JSON object is accepted; extra fields and bad payloads are rejected.
        r_bad_extra = client.post(
            "/api/demo-session",
            json={"price_paise": 0, "canary": "CANARY_VAL_77"},
        )
        assert r_bad_extra.status_code == 422
        assert r_bad_extra.json() == {
            "error": {
                "code": "VALIDATION_ERROR",
                "message": "Request validation failed.",
            }
        }
        assert "CANARY_VAL_77" not in r_bad_extra.text

        r_bad_json = client.post(
            "/api/demo-session",
            content=b"not-json-CANARY",
            headers={"Content-Type": "application/json"},
        )
        assert r_bad_json.status_code == 422
        assert "CANARY" not in r_bad_json.text

        r2 = client.post("/api/demo-session", json={})
        assert r2.status_code == 201

        r_cap = client.post("/api/demo-session")
        assert r_cap.status_code == 429
        assert r_cap.json()["error"]["code"] == "DEMO_SESSION_LIMIT"

        r_rate = client.post("/api/demo-session")
        assert r_rate.status_code == 429
        assert r_rate.json()["error"]["code"] == "RATE_LIMITED"
        assert int(r_rate.headers["retry-after"]) >= 1


def test_demo_token_auth_missing_invalid_and_expired_codes(tmp_path):
    mono = [10.0]
    settings = _make_settings(tmp_path)
    app = create_app(settings)
    app.state.demo_session_service = DemoSessionService(
        ttl_seconds=30,
        max_active_sessions=10,
        monotonic_clock=lambda: mono[0],
    )

    @app.get("/api/_test-protected")
    def _protected(session: VerifiedDemoSession = Depends(require_demo_session)):
        return {"ok": True, "token_kind": session.token_kind}

    with TestClient(app) as client:
        assert client.get("/api/_test-protected").status_code == 401
        assert client.get("/api/_test-protected").json()["error"]["code"] == "UNAUTHORIZED"

        bad = client.get(
            "/api/_test-protected",
            headers={"X-Demo-Token": "invalid-token"},
        )
        assert bad.status_code == 401
        assert bad.json()["error"]["code"] == "UNAUTHORIZED"

        member_only = client.get(
            "/api/_test-protected",
            headers={"X-Member-Token": "some-member-token"},
        )
        assert member_only.status_code == 401
        assert member_only.json()["error"]["code"] == "UNAUTHORIZED"

        issued_token = client.post("/api/demo-session").json()["demo_token"]
        ok = client.get(
            "/api/_test-protected",
            headers={"X-Demo-Token": issued_token},
        )
        assert ok.status_code == 200
        assert ok.json() == {"ok": True, "token_kind": "demo"}

        mono[0] += 30.0
        expired = client.get(
            "/api/_test-protected",
            headers={"X-Demo-Token": issued_token},
        )
        assert expired.status_code == 401
        assert expired.json() == {
            "error": {
                "code": "DEMO_SESSION_EXPIRED",
                "message": "Demo session has expired.",
            }
        }


def test_cors_exact_origin_and_openapi_enabled(tmp_path):
    settings = _make_settings(tmp_path, frontend_origin="http://127.0.0.1:5173")
    with TestClient(create_app(settings)) as client:
        allowed = client.get(
            "/api/health",
            headers={"Origin": "http://127.0.0.1:5173"},
        )
        assert allowed.headers.get("access-control-allow-origin") == "http://127.0.0.1:5173"

        for bad_origin in (
            "http://localhost:5173",
            "http://127.0.0.1:9999",
            "https://127.0.0.1:5173",
            "http://evil.example",
        ):
            denied = client.get("/api/health", headers={"Origin": bad_origin})
            assert denied.headers.get("access-control-allow-origin") is None

        openapi = client.get("/openapi.json")
        assert openapi.status_code == 200
        paths = openapi.json()["paths"]
        assert "/api/health" in paths
        assert "/api/demo-session" in paths
        assert client.get("/docs").status_code == 200


def test_unhandled_exception_returns_generic_500_without_details(tmp_path):
    settings = _make_settings(tmp_path)
    app = create_app(settings)

    @app.get("/api/_test-boom")
    def _boom():
        raise RuntimeError("INTERNAL_SECRET_TRACE_999")

    with TestClient(app, raise_server_exceptions=False) as client:
        resp = client.get("/api/_test-boom")

    assert resp.status_code == 500
    assert resp.json() == {
        "error": {
            "code": "INTERNAL_ERROR",
            "message": "An unexpected error occurred.",
        }
    }
    assert "INTERNAL_SECRET_TRACE_999" not in resp.text
    assert "Traceback" not in resp.text
