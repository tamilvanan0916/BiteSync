"""Unit tests for LocalSimulatedCatalogProvider backed by Stage 5A seed data."""

import pytest

from app.core.errors import NotFoundError
from app.db.models import Campus, Restaurant
from app.db.seed import seed_simulated_catalog
from app.db.session import (
    create_session_factory,
    create_sqlite_engine,
    init_db,
    write_transaction,
)
from app.services.catalog_service import LocalSimulatedCatalogProvider


@pytest.fixture
def seeded_provider(tmp_path):
    db_path = tmp_path / "catalog.db"
    engine = create_sqlite_engine(db_path)
    init_db(engine)
    sf = create_session_factory(engine)
    seed_simulated_catalog(sf)
    try:
        yield LocalSimulatedCatalogProvider(sf), sf
    finally:
        engine.dispose()


def test_list_campuses_and_stable_ids(seeded_provider):
    provider, _sf = seeded_provider
    campuses = provider.list_campuses()
    assert len(campuses) == 1
    assert campuses[0].id == "campus_main_01"
    assert campuses[0].code == "CAMPUS-MAIN"
    assert campuses[0].is_active is True


def test_search_restaurants_filters_pagination_and_literal_wildcards(seeded_provider):
    provider, sf = seeded_provider
    all_res = provider.search_restaurants(campus_id="campus_main_01")
    assert all_res.data_source == "simulated"
    assert all_res.fetched_at is not None
    assert len(all_res.restaurants) == 4
    assert all_res.next_offset is None
    assert all(r.data_source == "simulated" for r in all_res.restaurants)

    filtered = provider.search_restaurants(query="biryani", campus_id="campus_main_01")
    assert [r.id for r in filtered.restaurants] == ["rest_sim_01"]

    # SQL LIKE wildcard '%' must be treated literally, matching nothing.
    wildcard = provider.search_restaurants(query="%", campus_id="campus_main_01")
    assert wildcard.restaurants == ()
    assert wildcard.fetched_at is None

    page1 = provider.search_restaurants(offset=0, limit=2)
    assert len(page1.restaurants) == 2
    assert page1.next_offset == 2
    page2 = provider.search_restaurants(offset=2, limit=2)
    assert len(page2.restaurants) == 2
    assert page2.next_offset is None

    # Closed restaurants are excluded from search.
    with write_transaction(sf) as session:
        rest = session.get(Restaurant, "rest_sim_04")
        rest.availability_status = "CLOSED"
    after_close = provider.search_restaurants(campus_id="campus_main_01")
    assert "rest_sim_04" not in {r.id for r in after_close.restaurants}

    # Deactivated campus returns NotFoundError on explicit filter.
    with write_transaction(sf) as session:
        campus = session.get(Campus, "campus_main_01")
        campus.is_active = 0
    with pytest.raises(NotFoundError):
        provider.search_restaurants(campus_id="campus_main_01")


def test_get_restaurant_menu_preserves_prices_veg_flags_and_source(seeded_provider):
    provider, _sf = seeded_provider
    menu = provider.get_restaurant_menu("rest_sim_01", page=1, page_size=20)
    assert menu.data_source == "simulated"
    assert menu.restaurant.id == "rest_sim_01"
    assert len(menu.items) == 5
    assert menu.has_more is False
    assert all(item.data_source == "simulated" for item in menu.items)
    assert all(type(item.price_paise) is int for item in menu.items)
    assert any(item.is_veg for item in menu.items)
    assert any(not item.is_veg for item in menu.items)

    veg_only = provider.get_restaurant_menu("rest_sim_01", veg_only=True)
    assert len(veg_only.items) == 3
    assert all(item.is_veg for item in veg_only.items)

    paged = provider.get_restaurant_menu("rest_sim_01", page=1, page_size=2)
    assert len(paged.items) == 2
    assert paged.has_more is True


def test_missing_campus_and_restaurant_raise_not_found(seeded_provider):
    provider, _sf = seeded_provider
    with pytest.raises(NotFoundError):
        provider.search_restaurants(campus_id="unknown_campus")
    with pytest.raises(NotFoundError):
        provider.get_restaurant_menu("unknown_restaurant")
