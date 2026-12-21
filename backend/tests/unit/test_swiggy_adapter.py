"""Unit tests for the read-only Swiggy MCP allowlist, parsers, client, and fallback adapter."""

import asyncio

import pytest

from app.core.errors import ProviderBadResponseError, ProviderUnavailableError
from app.services.catalog_service import MenuItemRecord, RestaurantMenuResult, RestaurantRecord, RestaurantSearchResult
from app.swiggy.adapter import SwiggyCatalogAdapter
from app.swiggy.allowlist import ALLOWED_READ_ONLY_TOOLS, FORBIDDEN_TOOLS, assert_tool_allowed
from app.swiggy.client import ReadOnlySwiggyMCPClient
from app.swiggy.schemas import (
    parse_coupons_payload,
    parse_menu_payload,
    parse_restaurants_payload,
    rupees_to_paise,
)


class _FakeFallbackCatalog:
    def list_campuses(self):
        return ()

    def search_restaurants(self, *, query="", campus_id=None, offset=0, limit=20):
        return RestaurantSearchResult(
            data_source="simulated",
            fetched_at="2026-12-20T00:00:00Z",
            restaurants=(
                RestaurantRecord(
                    id="rest_sim_01",
                    campus_id="campus_main_01",
                    external_provider_id="sim_ext_rest_01",
                    name="Campus Spice Kitchen",
                    cuisine_summary="Biryani",
                    availability_status="OPEN",
                    eta_minutes=25,
                    data_source="simulated",
                    fetched_at="2026-12-20T00:00:00Z",
                ),
            ),
            next_offset=None,
        )

    def get_restaurant_menu(self, restaurant_id, *, page=1, page_size=20, veg_only=False):
        return RestaurantMenuResult(
            data_source="simulated",
            fetched_at="2026-12-20T00:00:00Z",
            restaurant=self.search_restaurants().restaurants[0],
            items=(
                MenuItemRecord(
                    id="item_sim_0101",
                    restaurant_id=restaurant_id,
                    swiggy_item_id="sim_item_0101",
                    name="Veg Dum Biryani",
                    category="Biryani",
                    price_paise=18900,
                    is_veg=True,
                    is_available=True,
                    data_source="simulated",
                    price_fetched_at="2026-12-20T00:00:00Z",
                ),
            ),
            page=1,
            page_size=20,
            has_more=False,
        )


class _FakeMCPClient:
    def __init__(self, *, configured=True, response=None, exc=None):
        self._configured = configured
        self._response = response
        self._exc = exc

    @property
    def is_configured(self):
        return self._configured

    def configuration_status(self):
        return {"enabled": self._configured, "live_ready": self._configured}

    async def call_read_only_tool(self, tool_name, arguments):
        assert_tool_allowed(tool_name)
        if self._exc is not None:
            raise self._exc
        return self._response


def test_allowlist_blocks_all_mutating_and_sensitive_tools():
    assert ALLOWED_READ_ONLY_TOOLS.isdisjoint(FORBIDDEN_TOOLS)
    for blocked in (
        "place_food_order",
        "confirm_order",
        "update_food_cart",
        "flush_food_cart",
        "apply_food_coupon",
        "get_payment_options",
        "create_address",
        "delete_address",
        "report_error",
    ):
        with pytest.raises(PermissionError):
            assert_tool_allowed(blocked)

    client = ReadOnlySwiggyMCPClient(enabled=False, server_url=None, token_dir=None)
    with pytest.raises(PermissionError):
        asyncio.run(client.call_read_only_tool("place_food_order", {}))


def test_rupees_to_paise_and_strict_payload_parsing():
    assert rupees_to_paise("189.50") == 18950
    assert rupees_to_paise(199) == 19900
    with pytest.raises(ValueError):
        rupees_to_paise(-10)
    with pytest.raises(ValueError):
        rupees_to_paise(True)

    rests = parse_restaurants_payload(
        {"restaurants": [{"restaurantId": "r1", "name": "Test Rest", "cuisines": ["South Indian"], "etaMinutes": 22}]}
    )
    assert len(rests) == 1
    assert rests[0].external_provider_id == "r1"

    items = parse_menu_payload({"items": [{"itemId": "i1", "name": "Dosa", "price": "99.25", "isVeg": True}]})
    assert items[0].price_paise == 9925

    coupons = parse_coupons_payload({"coupons": [{"couponCode": "SAVE10", "title": "Save", "coupon_discount": 0}]})
    assert coupons[0].auto_applied is False
    assert coupons[0].estimated_discount_paise is None

    with pytest.raises(ValueError):
        parse_menu_payload({"items": [{"name": "Missing ID and Price"}]})
    with pytest.raises(ValueError):
        parse_restaurants_payload("not-json-object")


def test_adapter_live_success_fallback_and_honest_coupons():
    live_adapter = SwiggyCatalogAdapter(
        client=_FakeMCPClient(
            response={"restaurants": [{"restaurantId": "sw1", "name": "Live Spot", "isOpen": True}]}
        ),
        fallback_catalog=_FakeFallbackCatalog(),
        campus_lat=13.0,
        campus_lng=80.2,
    )
    live_res = asyncio.run(live_adapter.search_restaurants("dosa"))
    assert live_res["data_source"] == "SWIGGY_MCP"
    assert live_res["fallback_used"] is False

    # Unavailable -> honest SIMULATED_CATALOG fallback (never claimed as SWIGGY_MCP)
    down_adapter = SwiggyCatalogAdapter(
        client=_FakeMCPClient(exc=ProviderUnavailableError("timeout")),
        fallback_catalog=_FakeFallbackCatalog(),
        campus_lat=13.0,
        campus_lng=80.2,
    )
    fb_res = asyncio.run(down_adapter.search_restaurants("biryani"))
    assert fb_res["data_source"] == "SIMULATED_CATALOG"
    assert fb_res["fallback_used"] is True

    # Malformed menu -> honest SIMULATED_CATALOG fallback
    bad_adapter = SwiggyCatalogAdapter(
        client=_FakeMCPClient(exc=ProviderBadResponseError("bad")),
        fallback_catalog=_FakeFallbackCatalog(),
    )
    menu_res = asyncio.run(bad_adapter.get_restaurant_menu("rest_sim_01", address_id="addr1"))
    assert menu_res["data_source"] == "SIMULATED_CATALOG"
    assert menu_res["fallback_used"] is True

    # Coupons unavailable -> NEVER fabricates coupons
    cpn_res = asyncio.run(down_adapter.fetch_food_coupons(restaurant_id="r1", address_id="addr1"))
    assert cpn_res["data_source"] == "UNAVAILABLE"
    assert cpn_res["status"] == "unavailable"
    assert cpn_res["coupons"] == []


def test_client_timeout_and_credential_isolation(tmp_path, monkeypatch):
    tok_dir = tmp_path / "toks"
    tok_dir.mkdir()
    secret = "SUPER_SECRET_OAUTH_TOKEN_CANARY"
    (tok_dir / "access_token").write_text(secret, encoding="utf-8")

    client = ReadOnlySwiggyMCPClient(
        enabled=True,
        server_url="https://mcp.swiggy.com/food",
        token_dir=tok_dir,
        timeout_seconds=0.05,
    )

    async def _slow(*_args, **_kwargs):
        await asyncio.sleep(1.0)

    monkeypatch.setattr(client, "_invoke_streamable_http", _slow)
    with pytest.raises(ProviderUnavailableError) as exc_info:
        asyncio.run(client.call_read_only_tool("search_restaurants", {"query": "idli"}))
    assert secret not in str(exc_info.value)
    assert secret not in str(client.configuration_status())
