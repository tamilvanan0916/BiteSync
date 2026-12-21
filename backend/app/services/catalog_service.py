"""CatalogProvider protocol and local simulated SQLite implementation.

Reads existing Stage 5A seeded database records only. Never duplicates seed
data, never writes to the database, and never calls Swiggy or external APIs.
"""

from dataclasses import dataclass
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.errors import NotFoundError
from app.db.models import Campus, MenuItem, Restaurant
from app.db.session import read_session


@dataclass(frozen=True)
class CampusRecord:
    id: str
    code: str
    name: str
    city: str
    is_active: bool


@dataclass(frozen=True)
class RestaurantRecord:
    id: str
    campus_id: str
    external_provider_id: str
    name: str
    cuisine_summary: str
    availability_status: str
    eta_minutes: int | None
    data_source: str
    fetched_at: str


@dataclass(frozen=True)
class MenuItemRecord:
    id: str
    restaurant_id: str
    swiggy_item_id: str
    name: str
    category: str
    price_paise: int
    is_veg: bool
    is_available: bool
    data_source: str
    price_fetched_at: str


@dataclass(frozen=True)
class RestaurantSearchResult:
    data_source: str
    fetched_at: str | None
    restaurants: tuple[RestaurantRecord, ...]
    next_offset: int | None


@dataclass(frozen=True)
class RestaurantMenuResult:
    data_source: str
    fetched_at: str | None
    restaurant: RestaurantRecord
    items: tuple[MenuItemRecord, ...]
    page: int
    page_size: int
    has_more: bool


class CatalogProvider(Protocol):
    """Provider boundary separating catalog reads from HTTP routes."""

    def list_campuses(self) -> tuple[CampusRecord, ...]:
        """Return active campuses ordered deterministically."""

    def search_restaurants(
        self,
        *,
        query: str = "",
        campus_id: str | None = None,
        offset: int = 0,
        limit: int = 20,
    ) -> RestaurantSearchResult:
        """Search active open restaurants with optional campus filtering."""

    def get_restaurant_menu(
        self,
        restaurant_id: str,
        *,
        page: int = 1,
        page_size: int = 20,
        veg_only: bool = False,
    ) -> RestaurantMenuResult:
        """Return paginated menu items for a restaurant."""


def _to_restaurant_record(row: Restaurant) -> RestaurantRecord:
    return RestaurantRecord(
        id=row.id,
        campus_id=row.campus_id,
        external_provider_id=row.external_provider_id,
        name=row.name,
        cuisine_summary=row.cuisine_summary,
        availability_status=row.availability_status,
        eta_minutes=row.eta_minutes,
        data_source="simulated",
        fetched_at=row.fetched_at,
    )


class LocalSimulatedCatalogProvider:
    """SQLite-backed simulated catalog provider (data_source='simulated')."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def list_campuses(self) -> tuple[CampusRecord, ...]:
        with read_session(self._session_factory) as session:
            rows = session.execute(
                select(Campus)
                .where(Campus.is_active == 1)
                .order_by(Campus.id)
            ).scalars().all()
            return tuple(
                CampusRecord(
                    id=row.id,
                    code=row.code,
                    name=row.name,
                    city=row.city,
                    is_active=bool(row.is_active),
                )
                for row in rows
            )

    def search_restaurants(
        self,
        *,
        query: str = "",
        campus_id: str | None = None,
        offset: int = 0,
        limit: int = 20,
    ) -> RestaurantSearchResult:
        if type(offset) is not int or offset < 0:
            raise ValueError("offset must be a non-negative integer.")
        if type(limit) is not int or not 1 <= limit <= 50:
            raise ValueError("limit must be an integer between 1 and 50.")

        needle = query.strip().casefold()

        with read_session(self._session_factory) as session:
            if campus_id is not None:
                campus = session.execute(
                    select(Campus).where(
                        Campus.id == campus_id,
                        Campus.is_active == 1,
                    )
                ).scalar_one_or_none()
                if campus is None:
                    raise NotFoundError("Campus not found.")

            stmt = (
                select(Restaurant)
                .join(Campus, Restaurant.campus_id == Campus.id)
                .where(
                    Campus.is_active == 1,
                    Restaurant.availability_status == "OPEN",
                    Restaurant.data_source == "simulated",
                )
                .order_by(Restaurant.id)
            )
            if campus_id is not None:
                stmt = stmt.where(Restaurant.campus_id == campus_id)

            rows = session.execute(stmt).scalars().all()
            records = [_to_restaurant_record(row) for row in rows]

        if needle:
            # Filter in Python so Unicode casefold works and LIKE wildcards stay literal.
            records = [
                record
                for record in records
                if needle in record.name.casefold()
                or needle in record.cuisine_summary.casefold()
            ]

        total = len(records)
        page_records = records[offset : offset + limit]
        next_offset = offset + limit if (offset + limit) < total else None
        fetched_at = max((record.fetched_at for record in page_records), default=None)

        return RestaurantSearchResult(
            data_source="simulated",
            fetched_at=fetched_at,
            restaurants=tuple(page_records),
            next_offset=next_offset,
        )

    def get_restaurant_menu(
        self,
        restaurant_id: str,
        *,
        page: int = 1,
        page_size: int = 20,
        veg_only: bool = False,
    ) -> RestaurantMenuResult:
        if type(page) is not int or page < 1:
            raise ValueError("page must be a positive integer.")
        if type(page_size) is not int or not 1 <= page_size <= 50:
            raise ValueError("page_size must be an integer between 1 and 50.")

        with read_session(self._session_factory) as session:
            restaurant = session.execute(
                select(Restaurant)
                .join(Campus, Restaurant.campus_id == Campus.id)
                .where(
                    Restaurant.id == restaurant_id,
                    Campus.is_active == 1,
                    Restaurant.data_source == "simulated",
                )
            ).scalar_one_or_none()
            if restaurant is None:
                raise NotFoundError("Restaurant not found.")

            restaurant_record = _to_restaurant_record(restaurant)

            stmt = (
                select(MenuItem)
                .where(
                    MenuItem.restaurant_id == restaurant_id,
                    MenuItem.data_source == "simulated",
                )
                .order_by(MenuItem.category, MenuItem.id)
            )
            if veg_only:
                stmt = stmt.where(MenuItem.is_veg == 1)

            item_rows = session.execute(stmt).scalars().all()
            item_records = [
                MenuItemRecord(
                    id=row.id,
                    restaurant_id=row.restaurant_id,
                    swiggy_item_id=row.external_item_id,
                    name=row.name,
                    category=row.category,
                    price_paise=row.unit_price_paise,
                    is_veg=bool(row.is_veg),
                    is_available=bool(row.is_available),
                    data_source="simulated",
                    price_fetched_at=row.price_fetched_at,
                )
                for row in item_rows
            ]

        start = (page - 1) * page_size
        end = start + page_size
        page_records = item_records[start:end]
        has_more = end < len(item_records)
        fetched_at = max(
            (item.price_fetched_at for item in page_records),
            default=restaurant_record.fetched_at,
        )

        return RestaurantMenuResult(
            data_source="simulated",
            fetched_at=fetched_at,
            restaurant=restaurant_record,
            items=tuple(page_records),
            page=page,
            page_size=page_size,
            has_more=has_more,
        )
