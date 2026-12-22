"""Strict Pydantic v2 DTOs for Stage 5B campus and simulated catalog APIs."""

from typing import Literal

from pydantic import BaseModel, ConfigDict


class CampusDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    code: str
    name: str
    city: str
    is_active: bool


class CampusListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    data_source: Literal["simulated"] = "simulated"
    campuses: list[CampusDTO]


class RestaurantDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    campus_id: str
    external_provider_id: str
    name: str
    cuisine_summary: str
    availability_status: Literal["OPEN", "CLOSED", "UNAVAILABLE"]
    eta_minutes: int | None
    data_source: Literal["simulated"] = "simulated"
    fetched_at: str


class RestaurantSearchResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    data_source: Literal["simulated"] = "simulated"
    fetched_at: str | None
    restaurants: list[RestaurantDTO]
    next_offset: int | None


class MenuItemDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    restaurant_id: str
    swiggy_item_id: str
    name: str
    category: str
    price_paise: int
    is_veg: bool
    is_available: bool
    data_source: Literal["simulated"] = "simulated"
    price_fetched_at: str


class RestaurantMenuResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    data_source: Literal["simulated"] = "simulated"
    fetched_at: str | None
    restaurant: RestaurantDTO
    items: list[MenuItemDTO]
    page: int
    page_size: int
    has_more: bool
