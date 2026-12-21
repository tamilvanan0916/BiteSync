"""Defensive parsers for untrusted Swiggy Food MCP responses.

Because Swiggy MCP tools declare no formal outputSchema, every field is parsed
strictly. Monetary values are converted via Decimal to exact integer paise
(never binary float). Malformed responses fail closed with ValueError.
"""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


def rupees_to_paise(raw_value: object) -> int:
    """Convert a rupee amount (str/int/Decimal) to non-negative integer paise."""
    if type(raw_value) is bool or raw_value is None:
        raise ValueError("Missing or boolean price value.")
    try:
        dec = Decimal(str(raw_value).strip())
    except (InvalidOperation, ValueError):
        raise ValueError("Invalid rupee price format.") from None
    if not dec.is_finite() or dec < 0:
        raise ValueError("Price must be finite and non-negative.")
    return int((dec * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


class NormalizedSwiggyRestaurant(BaseModel):
    model_config = ConfigDict(extra="forbid")

    external_provider_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=200)
    cuisine_summary: str = Field(default="", max_length=300)
    eta_minutes: int | None = Field(default=None, ge=0, le=300)
    availability_status: str = Field(default="OPEN")


class NormalizedSwiggyMenuItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    swiggy_item_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=200)
    category: str = Field(default="Menu", max_length=120)
    price_paise: int = Field(ge=0)
    is_veg: bool = False
    is_available: bool = True


class NormalizedSwiggyCoupon(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=400)
    auto_applied: bool = False
    estimated_discount_paise: int | None = Field(default=None, ge=0)
    note: str = Field(default="Provider-reported coupon metadata; not guaranteed applicable.")


def _extract_list(payload: Any, candidate_keys: tuple[str, ...]) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        items = payload
    elif isinstance(payload, dict):
        items = None
        for key in candidate_keys:
            val = payload.get(key)
            if isinstance(val, list):
                items = val
                break
        if items is None:
            data = payload.get("data")
            if isinstance(data, dict):
                for key in candidate_keys:
                    val = data.get(key)
                    if isinstance(val, list):
                        items = val
                        break
            elif isinstance(data, list):
                items = data
        if items is None:
            raise ValueError("Provider payload did not contain an expected list field.")
    else:
        raise ValueError("Provider payload must be a JSON object or array.")

    if not all(isinstance(item, dict) for item in items):
        raise ValueError("Provider list entries must be JSON objects.")
    return items


def parse_restaurants_payload(payload: Any) -> tuple[NormalizedSwiggyRestaurant, ...]:
    """Parse restaurant search results strictly into normalized DTOs."""
    raw_items = _extract_list(payload, ("restaurants", "results", "items"))
    out: list[NormalizedSwiggyRestaurant] = []
    for entry in raw_items:
        rest_id = entry.get("restaurantId") or entry.get("restaurant_id") or entry.get("id")
        name = entry.get("name")
        if not rest_id or not isinstance(rest_id, (str, int)) or not name or not isinstance(name, str):
            raise ValueError("Restaurant entry is missing required id or name.")
        cuisines = entry.get("cuisines") or entry.get("cuisine_summary") or ""
        if isinstance(cuisines, list):
            cuisine_summary = ", ".join(str(c) for c in cuisines[:8])
        else:
            cuisine_summary = str(cuisines)
        eta_raw = entry.get("etaMinutes") or entry.get("eta_minutes") or entry.get("deliveryTime")
        eta_val: int | None = None
        if isinstance(eta_raw, int) and not isinstance(eta_raw, bool) and 0 <= eta_raw <= 300:
            eta_val = eta_raw
        is_open = entry.get("isOpen", entry.get("is_open", True))
        status_str = "OPEN" if bool(is_open) else "CLOSED"
        out.append(
            NormalizedSwiggyRestaurant(
                external_provider_id=str(rest_id).strip(),
                name=name.strip(),
                cuisine_summary=cuisine_summary.strip()[:300],
                eta_minutes=eta_val,
                availability_status=status_str,
            )
        )
    return tuple(out)


def parse_menu_payload(payload: Any) -> tuple[NormalizedSwiggyMenuItem, ...]:
    """Parse restaurant menu items strictly, rejecting invalid prices."""
    raw_items = _extract_list(payload, ("items", "menuItems", "menu_items", "results"))
    out: list[NormalizedSwiggyMenuItem] = []
    for entry in raw_items:
        item_id = entry.get("itemId") or entry.get("item_id") or entry.get("id")
        name = entry.get("name")
        if not item_id or not isinstance(item_id, (str, int)) or not name or not isinstance(name, str):
            raise ValueError("Menu item entry is missing required id or name.")
        if "price_paise" in entry and type(entry["price_paise"]) is int:
            price_paise = entry["price_paise"]
            if price_paise < 0:
                raise ValueError("Menu item price_paise cannot be negative.")
        elif "pricePaise" in entry and type(entry["pricePaise"]) is int:
            price_paise = entry["pricePaise"]
            if price_paise < 0:
                raise ValueError("Menu item pricePaise cannot be negative.")
        elif "price" in entry:
            price_paise = rupees_to_paise(entry["price"])
        else:
            raise ValueError("Menu item entry is missing a valid price field.")
        out.append(
            NormalizedSwiggyMenuItem(
                swiggy_item_id=str(item_id).strip(),
                name=name.strip(),
                category=str(entry.get("category") or "Menu").strip()[:120] or "Menu",
                price_paise=price_paise,
                is_veg=bool(entry.get("isVeg", entry.get("is_veg", False))),
                is_available=bool(entry.get("isAvailable", entry.get("is_available", True))),
            )
        )
    return tuple(out)


def parse_coupons_payload(payload: Any) -> tuple[NormalizedSwiggyCoupon, ...]:
    """Parse coupon metadata strictly; coupon_discount=0 never implies auto-applied."""
    raw_items = _extract_list(payload, ("coupons", "offers", "results"))
    out: list[NormalizedSwiggyCoupon] = []
    for entry in raw_items:
        code = entry.get("couponCode") or entry.get("coupon_code") or entry.get("code")
        title = entry.get("title") or entry.get("header") or code
        if not code or not isinstance(code, str) or not title or not isinstance(title, str):
            raise ValueError("Coupon entry is missing required code or title.")
        discount_raw = entry.get("coupon_discount")
        discount_paise: int | None = None
        if discount_raw is not None:
            discount_paise = rupees_to_paise(discount_raw)
        out.append(
            NormalizedSwiggyCoupon(
                code=code.strip()[:64],
                title=title.strip()[:200],
                description=str(entry.get("description") or "").strip()[:400],
                auto_applied=bool(discount_paise and discount_paise > 0),
                estimated_discount_paise=discount_paise if discount_paise and discount_paise > 0 else None,
            )
        )
    return tuple(out)
