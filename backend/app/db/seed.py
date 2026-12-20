"""Explicit, idempotent simulated catalog seed helper for BiteSync MVP.

All records are clearly labelled data_source='simulated' and contain no live
Swiggy data. This module never seeds automatically during import, application
startup, or --check-config. Existing rows are never overwritten.
"""

from sqlalchemy.orm import Session, sessionmaker

from app.db.models import Campus, MenuItem, Restaurant
from app.db.session import write_transaction

SEED_TIMESTAMP = "2026-12-20T00:00:00Z"

SEED_CAMPUSES: tuple[dict[str, object], ...] = (
    {
        "id": "campus_main_01",
        "code": "CAMPUS-MAIN",
        "name": "BiteSync Demo Campus",
        "city": "Chennai",
        "is_active": 1,
        "created_at": SEED_TIMESTAMP,
    },
)

SEED_RESTAURANTS: tuple[dict[str, object], ...] = (
    {
        "id": "rest_sim_01",
        "campus_id": "campus_main_01",
        "external_provider_id": "sim_ext_rest_01",
        "name": "Campus Spice Kitchen",
        "cuisine_summary": "Biryani, South Indian",
        "availability_status": "OPEN",
        "eta_minutes": 25,
        "data_source": "simulated",
        "fetched_at": SEED_TIMESTAMP,
    },
    {
        "id": "rest_sim_02",
        "campus_id": "campus_main_01",
        "external_provider_id": "sim_ext_rest_02",
        "name": "Green Bowl Canteen",
        "cuisine_summary": "Bowls, Salads, North Indian",
        "availability_status": "OPEN",
        "eta_minutes": 20,
        "data_source": "simulated",
        "fetched_at": SEED_TIMESTAMP,
    },
    {
        "id": "rest_sim_03",
        "campus_id": "campus_main_01",
        "external_provider_id": "sim_ext_rest_03",
        "name": "Hostel Crust Pizzeria",
        "cuisine_summary": "Pizza, Garlic Bread, Sides",
        "availability_status": "OPEN",
        "eta_minutes": 30,
        "data_source": "simulated",
        "fetched_at": SEED_TIMESTAMP,
    },
    {
        "id": "rest_sim_04",
        "campus_id": "campus_main_01",
        "external_provider_id": "sim_ext_rest_04",
        "name": "Chai & Rolls Corner",
        "cuisine_summary": "Rolls, Snacks, Beverages",
        "availability_status": "OPEN",
        "eta_minutes": 15,
        "data_source": "simulated",
        "fetched_at": SEED_TIMESTAMP,
    },
)

SEED_MENU_ITEMS: tuple[dict[str, object], ...] = (
    # Campus Spice Kitchen (5 items)
    {
        "id": "item_sim_0101",
        "restaurant_id": "rest_sim_01",
        "external_item_id": "sim_item_0101",
        "name": "Veg Dum Biryani",
        "category": "Biryani",
        "unit_price_paise": 18900,
        "is_veg": 1,
        "is_available": 1,
        "data_source": "simulated",
        "price_fetched_at": SEED_TIMESTAMP,
    },
    {
        "id": "item_sim_0102",
        "restaurant_id": "rest_sim_01",
        "external_item_id": "sim_item_0102",
        "name": "Chicken Dum Biryani",
        "category": "Biryani",
        "unit_price_paise": 22900,
        "is_veg": 0,
        "is_available": 1,
        "data_source": "simulated",
        "price_fetched_at": SEED_TIMESTAMP,
    },
    {
        "id": "item_sim_0103",
        "restaurant_id": "rest_sim_01",
        "external_item_id": "sim_item_0103",
        "name": "Paneer 65",
        "category": "Starters",
        "unit_price_paise": 16900,
        "is_veg": 1,
        "is_available": 1,
        "data_source": "simulated",
        "price_fetched_at": SEED_TIMESTAMP,
    },
    {
        "id": "item_sim_0104",
        "restaurant_id": "rest_sim_01",
        "external_item_id": "sim_item_0104",
        "name": "Egg Fried Rice",
        "category": "Rice",
        "unit_price_paise": 14900,
        "is_veg": 0,
        "is_available": 1,
        "data_source": "simulated",
        "price_fetched_at": SEED_TIMESTAMP,
    },
    {
        "id": "item_sim_0105",
        "restaurant_id": "rest_sim_01",
        "external_item_id": "sim_item_0105",
        "name": "Masala Dosa",
        "category": "South Indian",
        "unit_price_paise": 9900,
        "is_veg": 1,
        "is_available": 1,
        "data_source": "simulated",
        "price_fetched_at": SEED_TIMESTAMP,
    },
    # Green Bowl Canteen (4 items)
    {
        "id": "item_sim_0201",
        "restaurant_id": "rest_sim_02",
        "external_item_id": "sim_item_0201",
        "name": "Rajma Chawal Bowl",
        "category": "Bowls",
        "unit_price_paise": 15900,
        "is_veg": 1,
        "is_available": 1,
        "data_source": "simulated",
        "price_fetched_at": SEED_TIMESTAMP,
    },
    {
        "id": "item_sim_0202",
        "restaurant_id": "rest_sim_02",
        "external_item_id": "sim_item_0202",
        "name": "Grilled Chicken Rice Bowl",
        "category": "Bowls",
        "unit_price_paise": 21900,
        "is_veg": 0,
        "is_available": 1,
        "data_source": "simulated",
        "price_fetched_at": SEED_TIMESTAMP,
    },
    {
        "id": "item_sim_0203",
        "restaurant_id": "rest_sim_02",
        "external_item_id": "sim_item_0203",
        "name": "Chole Kulche Combo",
        "category": "Combos",
        "unit_price_paise": 14500,
        "is_veg": 1,
        "is_available": 1,
        "data_source": "simulated",
        "price_fetched_at": SEED_TIMESTAMP,
    },
    {
        "id": "item_sim_0204",
        "restaurant_id": "rest_sim_02",
        "external_item_id": "sim_item_0204",
        "name": "Quinoa Paneer Salad",
        "category": "Salads",
        "unit_price_paise": 19900,
        "is_veg": 1,
        "is_available": 1,
        "data_source": "simulated",
        "price_fetched_at": SEED_TIMESTAMP,
    },
    # Hostel Crust Pizzeria (5 items)
    {
        "id": "item_sim_0301",
        "restaurant_id": "rest_sim_03",
        "external_item_id": "sim_item_0301",
        "name": "Margherita Pizza",
        "category": "Pizza",
        "unit_price_paise": 19900,
        "is_veg": 1,
        "is_available": 1,
        "data_source": "simulated",
        "price_fetched_at": SEED_TIMESTAMP,
    },
    {
        "id": "item_sim_0302",
        "restaurant_id": "rest_sim_03",
        "external_item_id": "sim_item_0302",
        "name": "Pepperoni Classic Pizza",
        "category": "Pizza",
        "unit_price_paise": 28900,
        "is_veg": 0,
        "is_available": 1,
        "data_source": "simulated",
        "price_fetched_at": SEED_TIMESTAMP,
    },
    {
        "id": "item_sim_0303",
        "restaurant_id": "rest_sim_03",
        "external_item_id": "sim_item_0303",
        "name": "Farmhouse Veg Pizza",
        "category": "Pizza",
        "unit_price_paise": 25900,
        "is_veg": 1,
        "is_available": 1,
        "data_source": "simulated",
        "price_fetched_at": SEED_TIMESTAMP,
    },
    {
        "id": "item_sim_0304",
        "restaurant_id": "rest_sim_03",
        "external_item_id": "sim_item_0304",
        "name": "Cheesy Garlic Bread",
        "category": "Sides",
        "unit_price_paise": 11900,
        "is_veg": 1,
        "is_available": 1,
        "data_source": "simulated",
        "price_fetched_at": SEED_TIMESTAMP,
    },
    {
        "id": "item_sim_0305",
        "restaurant_id": "rest_sim_03",
        "external_item_id": "sim_item_0305",
        "name": "Peri Peri Chicken Wings",
        "category": "Sides",
        "unit_price_paise": 18900,
        "is_veg": 0,
        "is_available": 1,
        "data_source": "simulated",
        "price_fetched_at": SEED_TIMESTAMP,
    },
    # Chai & Rolls Corner (4 items)
    {
        "id": "item_sim_0401",
        "restaurant_id": "rest_sim_04",
        "external_item_id": "sim_item_0401",
        "name": "Paneer Tikka Roll",
        "category": "Rolls",
        "unit_price_paise": 11900,
        "is_veg": 1,
        "is_available": 1,
        "data_source": "simulated",
        "price_fetched_at": SEED_TIMESTAMP,
    },
    {
        "id": "item_sim_0402",
        "restaurant_id": "rest_sim_04",
        "external_item_id": "sim_item_0402",
        "name": "Double Egg Chicken Roll",
        "category": "Rolls",
        "unit_price_paise": 13900,
        "is_veg": 0,
        "is_available": 1,
        "data_source": "simulated",
        "price_fetched_at": SEED_TIMESTAMP,
    },
    {
        "id": "item_sim_0403",
        "restaurant_id": "rest_sim_04",
        "external_item_id": "sim_item_0403",
        "name": "Masala Chai",
        "category": "Beverages",
        "unit_price_paise": 4500,
        "is_veg": 1,
        "is_available": 1,
        "data_source": "simulated",
        "price_fetched_at": SEED_TIMESTAMP,
    },
    {
        "id": "item_sim_0404",
        "restaurant_id": "rest_sim_04",
        "external_item_id": "sim_item_0404",
        "name": "Cold Coffee",
        "category": "Beverages",
        "unit_price_paise": 8900,
        "is_veg": 1,
        "is_available": 1,
        "data_source": "simulated",
        "price_fetched_at": SEED_TIMESTAMP,
    },
)


def seed_simulated_catalog(session_factory: sessionmaker[Session]) -> dict[str, int]:
    """Insert missing simulated catalog records without overwriting existing rows."""
    inserted = {"campuses": 0, "restaurants": 0, "menu_items": 0}
    with write_transaction(session_factory) as session:
        for row in SEED_CAMPUSES:
            if session.get(Campus, row["id"]) is None:
                session.add(Campus(**row))
                inserted["campuses"] += 1

        session.flush()

        for row in SEED_RESTAURANTS:
            if session.get(Restaurant, row["id"]) is None:
                session.add(Restaurant(**row))
                inserted["restaurants"] += 1

        session.flush()

        for row in SEED_MENU_ITEMS:
            if session.get(MenuItem, row["id"]) is None:
                session.add(MenuItem(**row))
                inserted["menu_items"] += 1

    return inserted
