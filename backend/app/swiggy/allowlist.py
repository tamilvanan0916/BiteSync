"""Strict read-only allowlist for Swiggy Food MCP tools.

All cart mutation, address mutation, checkout, payment, order placement,
personal-history, and external error-reporting tools are permanently blocked
at the backend adapter boundary.
"""

ALLOWED_READ_ONLY_TOOLS: frozenset[str] = frozenset(
    {
        "search_restaurants",
        "search_menu",
        "get_restaurant_menu",
        "fetch_food_coupons",
    }
)

FORBIDDEN_TOOLS: frozenset[str] = frozenset(
    {
        "update_food_cart",
        "flush_food_cart",
        "apply_food_coupon",
        "get_payment_options",
        "place_food_order",
        "confirm_order",
        "check_payment_status",
        "create_address",
        "delete_address",
        "get_addresses",
        "get_food_cart",
        "get_food_orders",
        "get_food_order_details",
        "track_food_order",
        "get_food_delivery_status",
        "report_error",
    }
)


def is_tool_allowed(tool_name: str) -> bool:
    """Return True strictly for tools in the verified read-only allowlist."""
    return tool_name in ALLOWED_READ_ONLY_TOOLS and tool_name not in FORBIDDEN_TOOLS


def assert_tool_allowed(tool_name: str) -> None:
    """Raise PermissionError for any tool outside the read-only allowlist."""
    if not is_tool_allowed(tool_name):
        raise PermissionError(
            f"Swiggy MCP tool '{tool_name}' is blocked by the backend read-only allowlist."
        )
