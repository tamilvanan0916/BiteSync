"""Integration tests for Stage 5B campus and simulated catalog read APIs."""

from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.core.config import Settings
from app.db.seed import seed_simulated_catalog
from app.main import create_app


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        host="127.0.0.1",
        port=8000,
        frontend_origin="http://127.0.0.1:5173",
        database_path=tmp_path / "catalog_api" / "bitesync.db",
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


def _issue_demo_headers(client: TestClient) -> dict[str, str]:
    resp = client.post("/api/demo-session")
    assert resp.status_code == 201
    return {"X-Demo-Token": resp.json()["demo_token"]}


def test_catalog_endpoints_require_demo_session_auth(tmp_path):
    app = create_app(_make_settings(tmp_path))
    with TestClient(app) as client:
        for path in (
            "/api/campuses",
            "/api/restaurants/search",
            "/api/restaurants/rest_sim_01/menu",
        ):
            missing = client.get(path)
            assert missing.status_code == 401
            assert missing.json() == {
                "error": {
                    "code": "UNAUTHORIZED",
                    "message": "Authentication required.",
                }
            }

            wrong_header = client.get(
                path,
                headers={"X-Member-Token": "not-accepted-here"},
            )
            assert wrong_header.status_code == 401
            assert wrong_header.json()["error"]["code"] == "UNAUTHORIZED"


def test_campuses_search_and_menu_endpoints_return_simulated_catalog(tmp_path):
    app = create_app(_make_settings(tmp_path))
    with TestClient(app) as client:
        seed_simulated_catalog(app.state.session_factory)
        headers = _issue_demo_headers(client)

        campuses = client.get("/api/campuses", headers=headers)
        assert campuses.status_code == 200
        assert campuses.headers.get("x-content-type-options") == "nosniff"
        assert campuses.json() == {
            "data_source": "simulated",
            "campuses": [
                {
                    "id": "campus_main_01",
                    "code": "CAMPUS-MAIN",
                    "name": "BiteSync Demo Campus",
                    "city": "Chennai",
                    "is_active": True,
                }
            ],
        }

        search = client.get(
            "/api/restaurants/search",
            params={"q": "pizza", "campus_id": "campus_main_01"},
            headers=headers,
        )
        assert search.status_code == 200
        search_body = search.json()
        assert search_body["data_source"] == "simulated"
        assert [r["id"] for r in search_body["restaurants"]] == ["rest_sim_03"]

        menu = client.get(
            "/api/restaurants/rest_sim_03/menu",
            params={"veg_only": "true"},
            headers=headers,
        )
        assert menu.status_code == 200
        menu_body = menu.json()
        assert menu_body["data_source"] == "simulated"
        assert menu_body["restaurant"]["id"] == "rest_sim_03"
        assert len(menu_body["items"]) == 3
        assert all(item["is_veg"] is True for item in menu_body["items"])
        assert all(type(item["price_paise"]) is int for item in menu_body["items"])
        assert all(item["data_source"] == "simulated" for item in menu_body["items"])


def test_unknown_ids_validation_errors_and_sanitized_db_error(tmp_path):
    app = create_app(_make_settings(tmp_path))
    with TestClient(app, raise_server_exceptions=False) as client:
        seed_simulated_catalog(app.state.session_factory)
        headers = _issue_demo_headers(client)

        bad_campus = client.get(
            "/api/restaurants/search",
            params={"campus_id": "missing_campus"},
            headers=headers,
        )
        assert bad_campus.status_code == 404
        assert bad_campus.json() == {
            "error": {"code": "NOT_FOUND", "message": "Campus not found."}
        }

        bad_rest = client.get("/api/restaurants/missing_rest/menu", headers=headers)
        assert bad_rest.status_code == 404
        assert bad_rest.json() == {
            "error": {"code": "NOT_FOUND", "message": "Restaurant not found."}
        }

        bad_param = client.get(
            "/api/restaurants/search",
            params={"campus_id": "bad$id", "limit": 999},
            headers=headers,
        )
        assert bad_param.status_code == 422
        assert bad_param.json() == {
            "error": {
                "code": "VALIDATION_ERROR",
                "message": "Request validation failed.",
            }
        }
        assert "bad$id" not in bad_param.text

        # OpenAPI contains Stage 5B endpoints and excludes later-stage endpoints.
        paths = client.get("/openapi.json").json()["paths"]
        assert "/api/campuses" in paths
        assert "/api/restaurants/search" in paths
        assert "/api/restaurants/{restaurant_id}/menu" in paths
        assert "get" not in paths.get("/api/groups", {})

        # Simulated internal DB error never leaks SQL or exception details.
        class _BrokenProvider:
            def list_campuses(self):
                raise OperationalError("SELECT secret", {}, Exception("SECRET_DB_PATH_XYZ"))

            def search_restaurants(self, **kwargs):
                raise OperationalError("SELECT secret", {}, Exception("SECRET_DB_PATH_XYZ"))

            def get_restaurant_menu(self, restaurant_id, **kwargs):
                raise OperationalError("SELECT secret", {}, Exception("SECRET_DB_PATH_XYZ"))

        app.state.catalog_provider = _BrokenProvider()
        db_err = client.get("/api/campuses", headers=headers)
        assert db_err.status_code == 500
        assert db_err.json() == {
            "error": {
                "code": "INTERNAL_ERROR",
                "message": "An unexpected error occurred.",
            }
        }
        assert "SECRET_DB_PATH_XYZ" not in db_err.text
        assert "SELECT secret" not in db_err.text
