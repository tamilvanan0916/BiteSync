"""Targeted integration tests for Stage 6F bounded empty-body validation (S-1)."""

import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from app.api.deps import MAX_EMPTY_BODY_BYTES, enforce_empty_body
from app.core.config import Settings
from app.core.errors import ValidationFailedError
from app.db.seed import seed_simulated_catalog
from app.main import MAX_JSON_BODY_BYTES, create_app


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        host="127.0.0.1",
        port=8000,
        frontend_origin="http://127.0.0.1:5173",
        database_path=tmp_path / "stage6f" / "bitesync.db",
        swiggy_token_dir=None,
        max_group_size=10,
        shared_charge_simulated_paise=3000,
        solo_fee_assumed_paise=3000,
        demo_session_ttl_seconds=7200,
        demo_session_max_active=50,
        rate_limit_health_per_min=60,
        rate_limit_demo_session_per_min=30,
        env_source="disabled",
        database_is_relative_to_backend=False,
    )


def _make_streaming_request(
    *,
    headers: list[tuple[bytes, bytes]],
    chunks: list[bytes],
) -> tuple[Request, list[int]]:
    counter = [0]
    messages = [
        {
            "type": "http.request",
            "body": chunk,
            "more_body": idx < len(chunks) - 1,
        }
        for idx, chunk in enumerate(chunks)
    ]

    async def receive():
        idx = counter[0]
        counter[0] += 1
        if idx < len(messages):
            return messages[idx]
        return {"type": "http.disconnect"}

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/demo-session",
        "raw_path": b"/api/demo-session",
        "query_string": b"",
        "headers": headers,
        "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 8000),
    }
    return Request(scope, receive=receive), counter


def test_empty_body_endpoints_handle_non_json_safely_and_preserve_json_413(tmp_path):
    app = create_app(_make_settings(tmp_path))
    with TestClient(app) as client:
        seed_simulated_catalog(app.state.session_factory)

        # Empty non-JSON requests accepted on all three endpoints.
        assert (
            client.post(
                "/api/demo-session",
                content=b"",
                headers={"Content-Type": "text/plain"},
            ).status_code
            == 201
        )
        group = client.post(
            "/api/groups",
            json={
                "campus_id": "campus_main_01",
                "restaurant_id": "rest_sim_01",
                "display_name": "Alice",
            },
        ).json()
        owner_hdr = {"X-Member-Token": group["member_token"]}
        assert (
            client.post(
                f"/api/groups/{group['group_id']}/finalize",
                content=b"",
                headers={**owner_hdr, "Content-Type": "text/plain"},
            ).status_code
            == 409
        )  # Passes empty-body check, reaches GROUP_EMPTY check.
        assert (
            client.post(
                f"/api/groups/{group['group_id']}/leave",
                content=b"   ",
                headers={**owner_hdr, "Content-Type": "text/plain"},
            ).status_code
            == 200
        )

        # Fresh group for rejection checks.
        group2 = client.post(
            "/api/groups",
            json={
                "campus_id": "campus_main_01",
                "restaurant_id": "rest_sim_01",
                "display_name": "Bob",
            },
        ).json()
        hdr2 = {"X-Member-Token": group2["member_token"]}

        # Small non-empty non-JSON and large non-JSON both return 422 VALIDATION_ERROR without echo.
        canary = b"NON_JSON_SECRET_CANARY_6F"
        for payload in (
            canary,
            canary + b"x" * (MAX_EMPTY_BODY_BYTES + 1000),
        ):
            for path, headers in (
                ("/api/demo-session", {"Content-Type": "text/plain"}),
                (f"/api/groups/{group2['group_id']}/leave", {**hdr2, "Content-Type": "text/plain"}),
                (f"/api/groups/{group2['group_id']}/finalize", {**hdr2, "Content-Type": "text/plain"}),
            ):
                resp = client.post(path, content=payload, headers=headers)
                assert resp.status_code == 422
                assert resp.json() == {
                    "error": {
                        "code": "VALIDATION_ERROR",
                        "message": "Request validation failed.",
                    }
                }
                assert b"NON_JSON_SECRET_CANARY_6F" not in resp.content

        # JSON body > 16384 bytes still returns 413 PAYLOAD_TOO_LARGE unchanged.
        over_json = b"{}" + b" " * (MAX_JSON_BODY_BYTES - 1)
        assert len(over_json) == MAX_JSON_BODY_BYTES + 1
        for content_type in ("application/json", "application/problem+json"):
            r413 = client.post(
                "/api/demo-session",
                content=over_json,
                headers={"Content-Type": content_type},
            )
            assert r413.status_code == 413
            assert r413.json() == {
                "error": {
                    "code": "PAYLOAD_TOO_LARGE",
                    "message": "Request body exceeds the maximum allowed size.",
                }
            }
            assert r413.headers.get("x-content-type-options") == "nosniff"


def test_enforce_empty_body_stops_reading_early_without_unbounded_buffering():
    assert MAX_EMPTY_BODY_BYTES == MAX_JSON_BODY_BYTES == 16384

    # Valid oversized Content-Length rejects immediately with 0 receive() calls.
    req_cl, calls_cl = _make_streaming_request(
        headers=[
            (b"content-type", b"text/plain"),
            (b"content-length", str(MAX_EMPTY_BODY_BYTES + 5000).encode("ascii")),
        ],
        chunks=[b"x" * 100],
    )
    with pytest.raises(ValidationFailedError):
        asyncio.run(enforce_empty_body(req_cl))
    assert calls_cl[0] == 0

    # Chunked/missing/misleading Content-Length stops on the first chunk exceeding 16384 bytes.
    for cl_headers in (
        [],
        [(b"content-length", b"10")],
        [(b"content-length", b"bad")],
        [(b"content-length", b"10"), (b"content-length", b"99999")],
    ):
        req_stream, calls_stream = _make_streaming_request(
            headers=[(b"content-type", b"text/plain"), *cl_headers],
            chunks=[b" " * 4096 for _ in range(10)],
        )
        with pytest.raises(ValidationFailedError):
            asyncio.run(enforce_empty_body(req_stream))
        assert calls_stream[0] == 5

    # Exact 16384-byte whitespace-only non-JSON request is accepted cleanly.
    req_exact, calls_exact = _make_streaming_request(
        headers=[(b"content-type", b"text/plain")],
        chunks=[b" " * 4096 for _ in range(4)],
    )
    asyncio.run(enforce_empty_body(req_exact))
    assert calls_exact[0] == 4
