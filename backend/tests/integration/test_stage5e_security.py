"""Integration tests for Stage 5E JSON body-size guard and HTTP 500 nosniff header."""

import asyncio
import json
from pathlib import Path

import pytest
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.db.seed import seed_simulated_catalog
from app.main import (
    MAX_JSON_BODY_BYTES,
    _MaxJsonBodySizeMiddleware,
    _NoSniffMiddleware,
    create_app,
)


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        host="127.0.0.1",
        port=8000,
        frontend_origin="http://127.0.0.1:5173",
        database_path=tmp_path / "stage5e" / "bitesync.db",
        swiggy_token_dir=None,
        max_group_size=10,
        shared_charge_simulated_paise=3000,
        solo_fee_assumed_paise=3000,
        demo_session_ttl_seconds=7200,
        demo_session_max_active=50,
        rate_limit_health_per_min=60,
        rate_limit_demo_session_per_min=20,
        env_source="disabled",
        database_is_relative_to_backend=False,
    )


def _run_raw_asgi(
    asgi_app,
    *,
    headers: list[tuple[bytes, bytes]],
    chunks: list[bytes],
    method: str = "POST",
    path: str = "/probe",
    disconnect_first: bool = False,
) -> tuple[int | None, dict[bytes, bytes], bytes, int]:
    """Send raw ASGI messages and return (status, headers, body, receive_calls)."""
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "headers": headers,
        "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 8000),
    }

    receive_calls = 0
    messages: list[dict[str, object]] = []
    if disconnect_first:
        messages.append({"type": "http.disconnect"})
    else:
        for idx, chunk in enumerate(chunks):
            messages.append(
                {
                    "type": "http.request",
                    "body": chunk,
                    "more_body": idx < len(chunks) - 1,
                }
            )
        messages.append({"type": "http.disconnect"})

    async def receive():
        nonlocal receive_calls
        if receive_calls < len(messages):
            msg = messages[receive_calls]
            receive_calls += 1
            return msg
        receive_calls += 1
        return {"type": "http.disconnect"}

    status_code: int | None = None
    resp_headers: dict[bytes, bytes] = {}
    body_parts: list[bytes] = []

    async def send(message):
        nonlocal status_code
        if message["type"] == "http.response.start":
            status_code = message["status"]
            for k, v in message.get("headers", ()):
                resp_headers[k.lower()] = v
        elif message["type"] == "http.response.body":
            body_parts.append(message.get("body", b""))

    asyncio.run(asgi_app(scope, receive, send))
    return status_code, resp_headers, b"".join(body_parts), receive_calls


def _assert_413_envelope(status_code: int, headers: dict[str, str] | dict[bytes, bytes], body_bytes: bytes) -> None:
    assert status_code == 413
    norm = {
        (k.decode("latin-1").lower() if isinstance(k, bytes) else k.lower()): (
            v.decode("latin-1") if isinstance(v, bytes) else v
        )
        for k, v in headers.items()
    }
    assert norm.get("content-type", "").startswith("application/json")
    assert norm.get("x-content-type-options") == "nosniff"
    assert json.loads(body_bytes.decode("utf-8")) == {
        "error": {
            "code": "PAYLOAD_TOO_LARGE",
            "message": "Request body exceeds the maximum allowed size.",
        }
    }


def test_middleware_ordering_matches_approved_stack(tmp_path):
    app = create_app(_make_settings(tmp_path))
    assert [m.cls for m in app.user_middleware] == [
        _NoSniffMiddleware,
        CORSMiddleware,
        _MaxJsonBodySizeMiddleware,
    ]
    assert app.user_middleware[2].kwargs["max_bytes"] == MAX_JSON_BODY_BYTES == 16384


def test_body_size_limits_via_http_client_and_cors(tmp_path):
    app = create_app(_make_settings(tmp_path))
    with TestClient(app) as client:
        seed_simulated_catalog(app.state.session_factory)

        # 1. Valid JSON below limit on POST /api/groups succeeds.
        ok_group = client.post(
            "/api/groups",
            json={
                "campus_id": "campus_main_01",
                "restaurant_id": "rest_sim_01",
                "display_name": "Alice",
                "title": "Security Check",
            },
        )
        assert ok_group.status_code == 201
        g = ok_group.json()
        owner_hdr = {"X-Member-Token": g["member_token"]}

        # 2. JSON exactly at 16384 bytes is accepted (padded empty object on demo-session).
        exact_payload = b"{}" + b" " * (MAX_JSON_BODY_BYTES - 2)
        assert len(exact_payload) == MAX_JSON_BODY_BYTES
        exact_resp = client.post(
            "/api/demo-session",
            content=exact_payload,
            headers={"Content-Type": "application/json"},
        )
        assert exact_resp.status_code == 201

        # 3. JSON 1 byte over limit (16385 bytes) is rejected with 413 and no body echo.
        canary = b"SECRET_BODY_CANARY_XYZ"
        over_payload = b'{"x":"' + canary + b'"' + b" " * (MAX_JSON_BODY_BYTES + 1 - 8 - len(canary)) + b"}"
        assert len(over_payload) == MAX_JSON_BODY_BYTES + 1
        over_resp = client.post(
            "/api/demo-session",
            content=over_payload,
            headers={
                "Content-Type": "application/json",
                "Origin": "http://127.0.0.1:5173",
            },
        )
        _assert_413_envelope(over_resp.status_code, dict(over_resp.headers), over_resp.content)
        assert b"SECRET_BODY_CANARY_XYZ" not in over_resp.content
        assert over_resp.headers.get("access-control-allow-origin") == "http://127.0.0.1:5173"

        # Disallowed Origin still gets no CORS allow header on 413.
        bad_origin_resp = client.post(
            "/api/demo-session",
            content=over_payload,
            headers={
                "Content-Type": "application/json",
                "Origin": "http://localhost:5173",
            },
        )
        _assert_413_envelope(
            bad_origin_resp.status_code,
            dict(bad_origin_resp.headers),
            bad_origin_resp.content,
        )
        assert bad_origin_resp.headers.get("access-control-allow-origin") is None

        # 4. Empty JSON body and empty-body endpoints work cleanly.
        empty_json = client.post(
            "/api/demo-session",
            content=b"",
            headers={"Content-Type": "application/json"},
        )
        assert empty_json.status_code == 201
        assert client.post("/api/demo-session").status_code == 201
        assert client.post(f"/api/groups/{g['group_id']}/finalize", headers=owner_hdr).status_code == 409
        assert client.post(f"/api/groups/{g['group_id']}/leave", headers=owner_hdr).status_code == 200

        # 5. Case-insensitive media type, charset param, and +json suffix are enforced.
        for content_type in (
            "APPLICATION/JSON; charset=utf-8",
            "application/problem+json",
            "Application/Vnd.Api+Json; Charset=UTF-8",
        ):
            r = client.post(
                "/api/demo-session",
                content=over_payload,
                headers={"Content-Type": content_type},
            )
            _assert_413_envelope(r.status_code, dict(r.headers), r.content)

        # 6. Non-JSON request bypasses JSON body-size guard (not rejected with 413).
        non_json = client.post(
            "/api/groups",
            content=b"a" * (MAX_JSON_BODY_BYTES + 2000),
            headers={"Content-Type": "text/plain"},
        )
        assert non_json.status_code != 413
        assert non_json.status_code == 422

        # 7. Existing auth and validation remain intact for valid-sized JSON payloads.
        auth_err = client.post(
            f"/api/groups/{g['group_id']}/items",
            json={"swiggy_item_id": "sim_item_0101", "quantity": 1},
        )
        assert auth_err.status_code == 401
        val_err = client.post(
            "/api/demo-session",
            json={"unexpected": "CANARY_VAL"},
        )
        assert val_err.status_code == 422
        assert "CANARY_VAL" not in val_err.text


@pytest.mark.parametrize(
    "cl_headers",
    [
        [(b"content-length", str(MAX_JSON_BODY_BYTES + 1).encode("ascii"))],
        [(b"content-length", b"999999")],
    ],
)
def test_oversized_valid_content_length_rejects_without_reading_body(cl_headers):
    downstream_called = False

    async def downstream(_scope, _receive, _send):
        nonlocal downstream_called
        downstream_called = True

    mw = _MaxJsonBodySizeMiddleware(downstream, max_bytes=MAX_JSON_BODY_BYTES)
    status, headers, body, receive_calls = _run_raw_asgi(
        mw,
        headers=[(b"content-type", b"application/json"), *cl_headers],
        chunks=[b"{}"],
    )
    _assert_413_envelope(status, headers, body)
    assert receive_calls == 0
    assert downstream_called is False


@pytest.mark.parametrize(
    "cl_headers",
    [
        [],  # missing Content-Length
        [(b"content-length", b"10")],  # misleading undersized Content-Length
        [(b"content-length", b"abc")],  # malformed non-numeric
        [(b"content-length", b"-5")],  # malformed negative
        [(b"content-length", b"+100")],  # malformed signed
        [(b"content-length", b"10"), (b"content-length", b"50000")],  # duplicated
    ],
)
def test_unreliable_content_length_falls_back_to_actual_byte_counting(cl_headers):
    received_bodies: list[bytes] = []

    async def downstream(_scope, receive, send):
        parts: list[bytes] = []
        while True:
            msg = await receive()
            if msg["type"] == "http.request":
                parts.append(msg.get("body", b""))
                if not msg.get("more_body", False):
                    break
            else:
                break
        received_bodies.append(b"".join(parts))
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok", "more_body": False})

    mw = _MaxJsonBodySizeMiddleware(downstream, max_bytes=MAX_JSON_BODY_BYTES)

    # Oversized streamed body (5 x 4096 = 20480 > 16384); chunks 6..10 must NEVER be read.
    chunks_over = [b"x" * 4096 for _ in range(10)]
    status, headers, body, receive_calls = _run_raw_asgi(
        mw,
        headers=[(b"content-type", b"application/json"), *cl_headers],
        chunks=chunks_over,
    )
    _assert_413_envelope(status, headers, body)
    assert receive_calls == 5
    assert received_bodies == []

    # Valid streamed body within limit (4 x 4096 = 16384) reaches downstream exactly once.
    exact_chunks = [b"a" * 4096 for _ in range(4)]
    status_ok, _hdr_ok, body_ok, _calls_ok = _run_raw_asgi(
        mw,
        headers=[(b"content-type", b"application/json"), *cl_headers],
        chunks=exact_chunks,
    )
    assert status_ok == 200
    assert body_ok == b"ok"
    assert received_bodies == [b"a" * MAX_JSON_BODY_BYTES]


def test_single_huge_chunk_and_disconnect_and_single_delivery():
    downstream_called = False
    delivery_events: list[dict[str, object]] = []

    async def downstream(_scope, receive, send):
        nonlocal downstream_called
        downstream_called = True
        first = await receive()
        second = await receive()
        delivery_events.extend([first, second])
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok", "more_body": False})

    mw = _MaxJsonBodySizeMiddleware(downstream, max_bytes=MAX_JSON_BODY_BYTES)

    # Single oversized chunk stops immediately without calling downstream or reading further.
    status, headers, body, receive_calls = _run_raw_asgi(
        mw,
        headers=[(b"content-type", b"application/json")],
        chunks=[b"Z" * 200000, b"NEVER_READ"],
    )
    _assert_413_envelope(status, headers, body)
    assert receive_calls == 1
    assert downstream_called is False

    # Disconnect before body returns cleanly without invoking downstream.
    status_dc, _hdr_dc, body_dc, calls_dc = _run_raw_asgi(
        mw,
        headers=[(b"content-type", b"application/json")],
        chunks=[],
        disconnect_first=True,
    )
    assert status_dc is None
    assert body_dc == b""
    assert calls_dc == 1
    assert downstream_called is False

    # Multi-chunk valid body is delivered completely and exactly once, then disconnect passes through.
    status_ok, _hdr_ok, _body_ok, _calls_ok = _run_raw_asgi(
        mw,
        headers=[(b"content-type", b"application/json")],
        chunks=[b'{"a":', b"123", b"}"],
    )
    assert status_ok == 200
    assert delivery_events == [
        {"type": "http.request", "body": b'{"a":123}', "more_body": False},
        {"type": "http.disconnect"},
    ]


def test_unexpected_500_includes_nosniff_and_preserves_sanitization(tmp_path):
    app = create_app(_make_settings(tmp_path))

    @app.get("/api/_test-stage5e-boom")
    def _boom():
        raise RuntimeError("INTERNAL_SECRET_999 SELECT secret FROM hidden /secret/path.db")

    with TestClient(app, raise_server_exceptions=False) as client:
        boom = client.get("/api/_test-stage5e-boom")
        assert boom.status_code == 500
        assert boom.headers.get("x-content-type-options") == "nosniff"
        assert boom.json() == {
            "error": {
                "code": "INTERNAL_ERROR",
                "message": "An unexpected error occurred.",
            }
        }
        assert "INTERNAL_SECRET_999" not in boom.text
        assert "SELECT secret" not in boom.text
        assert "/secret/path.db" not in boom.text
        assert "Traceback" not in boom.text

        # Normal response keeps expected behavior and single nosniff header.
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.headers.get_list("x-content-type-options") == ["nosniff"]
        assert health.json()["status"] == "ok"
