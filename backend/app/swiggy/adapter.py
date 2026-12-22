"""High-level read-only Swiggy MCP adapter with honest fallback labeling.

Never silently labels fallback simulated data as live Swiggy data.
Never invokes mutating, ordering, payment, address, or error-reporting tools.
"""

from typing import Protocol

from app.core.errors import ProviderBadResponseError, ProviderUnavailableError
from app.services.catalog_service import CatalogProvider
from app.swiggy.allowlist import ALLOWED_READ_ONLY_TOOLS, FORBIDDEN_TOOLS
from app.swiggy.schemas import (
    NormalizedSwiggyCoupon,
    NormalizedSwiggyMenuItem,
    NormalizedSwiggyRestaurant,
    parse_coupons_payload,
    parse_menu_payload,
    parse_restaurants_payload,
)


class MCPToolInvoker(Protocol):
    @property
    def is_configured(self) -> bool: ...

    def configuration_status(self) -> dict[str, object]: ...

    async def call_read_only_tool(
        self,
        tool_name: str,
        arguments: dict[str, object],
    ) -> object: ...


class SwiggyCatalogAdapter:
    """Adapter exposing safe read-only Swiggy MCP operations and status."""

    def __init__(
        self,
        *,
        client: MCPToolInvoker,
        fallback_catalog: CatalogProvider,
        campus_lat: float | None = None,
        campus_lng: float | None = None,
    ) -> None:
        self._client = client
        self._fallback_catalog = fallback_catalog
        self._campus_lat = campus_lat
        self._campus_lng = campus_lng

    def get_status(self) -> dict[str, object]:
        cfg = self._client.configuration_status()
        live_ready = bool(cfg.get("live_ready"))
        return {
            "integration": "swiggy_food_mcp",
            "mode": "READ_ONLY",
            "backend_connected": live_ready,
            "antigravity_ide_connection_reusable": False,
            "active_catalog_source": "SWIGGY_MCP" if live_ready else "SIMULATED_CATALOG",
            "fallback_available": True,
            "allowed_read_only_tools": sorted(ALLOWED_READ_ONLY_TOOLS),
            "blocked_tool_count": len(FORBIDDEN_TOOLS),
            "coordinates_configured": (
                self._campus_lat is not None and self._campus_lng is not None
            ),
            "configuration": cfg,
            "capabilities": {
                "restaurant_search": live_ready,
                "menu_lookup": live_ready,
                "coupon_lookup": live_ready,
                "cart_sync": False,
                "checkout_and_payment": False,
                "order_placement": False,
                "delivery_tracking": False,
            },
            "note": (
                "Backend live Swiggy MCP connectivity requires an independently "
                "authorized OAuth token outside the repository. When unavailable, "
                "BiteSync serves clearly labelled SIMULATED_CATALOG data."
            ),
        }

    async def search_restaurants(
        self,
        query: str,
        *,
        campus_id: str | None = None,
        latitude: float | None = None,
        longitude: float | None = None,
        address_id: str | None = None,
    ) -> dict[str, object]:
        """Try read-only Swiggy MCP search; honestly fall back to simulated catalog."""
        lat = self._campus_lat if latitude is None else latitude
        lng = self._campus_lng if longitude is None else longitude
        args: dict[str, object] = {"query": query.strip() or "biryani"}
        if address_id:
            args["addressId"] = address_id
        elif lat is not None and lng is not None:
            args["latitude"] = lat
            args["longitude"] = lng

        if self._client.is_configured and ("addressId" in args or ("latitude" in args and "longitude" in args)):
            try:
                raw = await self._client.call_read_only_tool("search_restaurants", args)
                parsed: tuple[NormalizedSwiggyRestaurant, ...] = parse_restaurants_payload(raw)
                return {
                    "data_source": "SWIGGY_MCP",
                    "fallback_used": False,
                    "restaurants": [r.model_dump() for r in parsed],
                }
            except (ProviderUnavailableError, ProviderBadResponseError, ValueError):
                fallback_reason = "Swiggy MCP unavailable or returned an invalid payload."
        else:
            fallback_reason = "Backend Swiggy MCP is not configured with live OAuth credentials."

        sim = self._fallback_catalog.search_restaurants(
            query=query,
            campus_id=campus_id,
            offset=0,
            limit=20,
        )
        return {
            "data_source": "SIMULATED_CATALOG",
            "fallback_used": True,
            "fallback_reason": fallback_reason,
            "restaurants": [
                {
                    "external_provider_id": r.external_provider_id,
                    "name": r.name,
                    "cuisine_summary": r.cuisine_summary,
                    "eta_minutes": r.eta_minutes,
                    "availability_status": r.availability_status,
                }
                for r in sim.restaurants
            ],
        }

    async def get_restaurant_menu(
        self,
        restaurant_id: str,
        *,
        address_id: str | None = None,
        page_size: int = 8,
    ) -> dict[str, object]:
        """Try read-only Swiggy MCP menu lookup; fall back honestly if unavailable."""
        if self._client.is_configured and address_id:
            try:
                raw = await self._client.call_read_only_tool(
                    "get_restaurant_menu",
                    {
                        "restaurantId": restaurant_id,
                        "addressId": address_id,
                        "pageSize": max(1, min(8, page_size)),
                    },
                )
                parsed: tuple[NormalizedSwiggyMenuItem, ...] = parse_menu_payload(raw)
                return {
                    "data_source": "SWIGGY_MCP",
                    "fallback_used": False,
                    "items": [it.model_dump() for it in parsed],
                }
            except (ProviderUnavailableError, ProviderBadResponseError, ValueError):
                fallback_reason = "Swiggy MCP menu lookup unavailable or returned malformed data."
        else:
            fallback_reason = (
                "Backend Swiggy MCP menu lookup requires live OAuth credentials and an addressId."
            )

        sim = self._fallback_catalog.get_restaurant_menu(restaurant_id, page=1, page_size=50)
        return {
            "data_source": "SIMULATED_CATALOG",
            "fallback_used": True,
            "fallback_reason": fallback_reason,
            "items": [
                {
                    "swiggy_item_id": it.swiggy_item_id,
                    "name": it.name,
                    "category": it.category,
                    "price_paise": it.price_paise,
                    "is_veg": it.is_veg,
                    "is_available": it.is_available,
                }
                for it in sim.items
            ],
        }

    async def fetch_food_coupons(
        self,
        *,
        restaurant_id: str,
        address_id: str | None = None,
    ) -> dict[str, object]:
        """Fetch live coupons when configured; NEVER fabricate simulated Swiggy coupons."""
        if not self._client.is_configured or not address_id:
            return {
                "data_source": "UNAVAILABLE",
                "status": "unavailable",
                "coupons": [],
                "reason": (
                    "Live Swiggy coupon lookup requires configured backend OAuth credentials "
                    "and an authenticated addressId. BiteSync never fabricates Swiggy coupons."
                ),
            }
        try:
            raw = await self._client.call_read_only_tool(
                "fetch_food_coupons",
                {"restaurantId": restaurant_id, "addressId": address_id},
            )
            parsed: tuple[NormalizedSwiggyCoupon, ...] = parse_coupons_payload(raw)
        except ProviderUnavailableError:
            return {
                "data_source": "UNAVAILABLE",
                "status": "unavailable",
                "coupons": [],
                "reason": "Swiggy MCP provider is currently unavailable or timed out.",
            }
        except (ProviderBadResponseError, ValueError):
            return {
                "data_source": "UNAVAILABLE",
                "status": "bad_response",
                "coupons": [],
                "reason": "Swiggy MCP returned malformed coupon data.",
            }

        return {
            "data_source": "SWIGGY_MCP",
            "status": "ok",
            "coupons": [c.model_dump() for c in parsed],
            "note": "Coupon metadata from Swiggy MCP; applicability and discounts are not guaranteed.",
        }
