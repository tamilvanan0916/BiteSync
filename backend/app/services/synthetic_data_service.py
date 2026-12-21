"""Reproducible synthetic campus transaction generator for Smart Combo FP-Growth.

All generated records are strictly labelled data_source='synthetic_demo'.
Uses a fixed random seed, existing simulated restaurant/menu IDs, one
restaurant per basket, multiple meal periods, group sizes, veg/non-veg
patterns, and realistic incomplete/combo-driven noise for filter testing.
Never writes automatically during import or application startup.
"""

import random
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from app.db.session import read_session, write_transaction

IST = ZoneInfo("Asia/Kolkata")
DEFAULT_SYNTHETIC_SEED = 42
DEFAULT_BASKETS_PER_RESTAURANT = 400
DATA_SOURCE_SYNTHETIC = "synthetic_demo"

# Curated co-purchase affinity bundles per simulated restaurant (veg + non-veg)
# so FP-Growth discovers meaningful, realistic rules while still mixing noise.
_RESTAURANT_BUNDLES: dict[str, list[tuple[tuple[str, ...], float, tuple[str, ...], tuple[int, int]]]] = {
    "rest_sim_01": [
        (("item_sim_0101", "item_sim_0103"), 0.28, ("lunch", "dinner"), (2, 4)),
        (("item_sim_0102", "item_sim_0104"), 0.26, ("dinner", "late_night"), (2, 5)),
        (("item_sim_0101", "item_sim_0105"), 0.16, ("breakfast", "lunch"), (1, 3)),
        (("item_sim_0101", "item_sim_0103", "item_sim_0105"), 0.12, ("lunch", "dinner"), (3, 6)),
    ],
    "rest_sim_02": [
        (("item_sim_0201", "item_sim_0204"), 0.30, ("lunch", "dinner"), (2, 3)),
        (("item_sim_0202", "item_sim_0204"), 0.24, ("lunch", "dinner"), (2, 4)),
        (("item_sim_0201", "item_sim_0203"), 0.20, ("lunch", "snacks"), (2, 4)),
    ],
    "rest_sim_03": [
        (("item_sim_0301", "item_sim_0304"), 0.32, ("dinner", "late_night"), (2, 4)),
        (("item_sim_0302", "item_sim_0305"), 0.26, ("dinner", "late_night"), (2, 5)),
        (("item_sim_0303", "item_sim_0304"), 0.22, ("snacks", "dinner"), (2, 4)),
        (("item_sim_0301", "item_sim_0303", "item_sim_0304"), 0.10, ("dinner", "late_night"), (3, 6)),
    ],
    "rest_sim_04": [
        (("item_sim_0401", "item_sim_0403"), 0.34, ("breakfast", "snacks"), (1, 3)),
        (("item_sim_0402", "item_sim_0404"), 0.28, ("snacks", "late_night"), (2, 4)),
        (("item_sim_0401", "item_sim_0404"), 0.18, ("snacks", "dinner"), (1, 3)),
    ],
}

_MEAL_HOURS_IST: dict[str, tuple[int, int]] = {
    "breakfast": (7, 10),
    "lunch": (12, 15),
    "snacks": (16, 18),
    "dinner": (19, 22),
    "late_night": (22, 23),
}


def _format_utc(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def generate_synthetic_baskets(
    session_factory: sessionmaker[Session],
    *,
    seed: int = DEFAULT_SYNTHETIC_SEED,
    baskets_per_restaurant: int = DEFAULT_BASKETS_PER_RESTAURANT,
    anchor_utc: datetime | None = None,
) -> dict[str, object]:
    """Idempotently generate reproducible synthetic order baskets in SQLite.

    Reads actual menu_items from the DB (must be seeded first via
    seed_simulated_catalog()). Never modifies real or existing baskets.
    """
    if type(baskets_per_restaurant) is not int or baskets_per_restaurant < 1:
        raise ValueError("baskets_per_restaurant must be a positive integer.")

    anchor = (anchor_utc or datetime.now(UTC)).astimezone(IST)
    rng = random.Random(seed)

    with read_session(session_factory) as session:
        rest_rows = session.execute(
            text(
                "SELECT id, campus_id FROM restaurants "
                "WHERE data_source = 'simulated' ORDER BY id"
            )
        ).fetchall()
        menu_rows = session.execute(
            text(
                "SELECT id, restaurant_id, external_item_id, unit_price_paise, is_veg "
                "FROM menu_items WHERE data_source = 'simulated' ORDER BY id"
            )
        ).fetchall()

    items_by_rest: dict[str, dict[str, tuple[str, int, int]]] = {}
    for item_id, rest_id, ext_id, price_paise, is_veg in menu_rows:
        items_by_rest.setdefault(rest_id, {})[item_id] = (ext_id, int(price_paise), int(is_veg))

    inserted_baskets = 0
    inserted_items = 0
    skipped_existing = 0
    per_restaurant: dict[str, int] = {}

    with write_transaction(session_factory) as session:
        for rest_id, campus_id in rest_rows:
            catalog = items_by_rest.get(rest_id, {})
            if not catalog:
                continue
            all_item_ids = sorted(catalog.keys())
            bundles = [
                b for b in _RESTAURANT_BUNDLES.get(rest_id, [])
                if all(item_id in catalog for item_id in b[0])
            ]
            cumulative_bundles: list[tuple[float, tuple[tuple[str, ...], float, tuple[str, ...], tuple[int, int]]]] = []
            running = 0.0
            for bundle in bundles:
                running += bundle[1]
                cumulative_bundles.append((running, bundle))

            rest_inserted = 0
            for idx in range(baskets_per_restaurant):
                basket_id = f"syn_bsk_{seed}_{rest_id}_{idx:04d}"
                exists = session.execute(
                    text("SELECT 1 FROM order_baskets WHERE id = :id"),
                    {"id": basket_id},
                ).scalar_one_or_none()
                if exists is not None:
                    skipped_existing += 1
                    continue

                roll = rng.random()
                chosen_bundle = None
                for threshold, bundle in cumulative_bundles:
                    if roll < threshold:
                        chosen_bundle = bundle
                        break

                selected_items: dict[str, int] = {}
                if chosen_bundle is not None:
                    item_tuple, _prob, meal_choices, (gs_min, gs_max) = chosen_bundle
                    meal_period = rng.choice(meal_choices)
                    group_size = rng.randint(gs_min, gs_max)
                    for item_id in item_tuple:
                        selected_items[item_id] = rng.randint(1, 2) if group_size >= 3 else 1
                    # Occasionally add 1 random extra item from the same restaurant.
                    if rng.random() < 0.30:
                        extra = rng.choice(all_item_ids)
                        selected_items[extra] = selected_items.get(extra, 0) + 1
                else:
                    meal_period = rng.choice(tuple(_MEAL_HOURS_IST.keys()))
                    group_size = rng.randint(1, 4)
                    count = rng.randint(1, min(3, len(all_item_ids)))
                    for item_id in rng.sample(all_item_ids, count):
                        selected_items[item_id] = rng.randint(1, 2)

                # Include ~5% INCOMPLETE and ~3% combo-driven baskets to verify exclusions.
                status_roll = rng.random()
                if status_roll < 0.05:
                    status = "INCOMPLETE"
                    is_combo_driven = 0
                elif status_roll < 0.08:
                    status = "COMPLETED"
                    is_combo_driven = 1
                else:
                    status = "COMPLETED"
                    is_combo_driven = 0

                day_offset = rng.randint(0, 29)
                h_start, h_end = _MEAL_HOURS_IST[meal_period]
                hour = rng.randint(h_start, h_end)
                minute = rng.randint(0, 59)
                ordered_ist = (anchor - timedelta(days=day_offset)).replace(
                    hour=hour,
                    minute=minute,
                    second=rng.randint(0, 59),
                    microsecond=0,
                )
                if ordered_ist > anchor:
                    ordered_ist -= timedelta(days=1)
                ordered_iso = _format_utc(ordered_ist)

                total_paise = sum(
                    catalog[item_id][1] * qty
                    for item_id, qty in selected_items.items()
                )

                session.execute(
                    text(
                        "INSERT INTO order_baskets ("
                        "id, restaurant_id, campus_id, group_size, meal_period, "
                        "status, is_combo_driven, data_source, ordered_at, total_paise"
                        ") VALUES ("
                        ":id, :restaurant_id, :campus_id, :group_size, :meal_period, "
                        ":status, :is_combo_driven, :data_source, :ordered_at, :total_paise"
                        ")"
                    ),
                    {
                        "id": basket_id,
                        "restaurant_id": rest_id,
                        "campus_id": campus_id,
                        "group_size": group_size,
                        "meal_period": meal_period,
                        "status": status,
                        "is_combo_driven": is_combo_driven,
                        "data_source": DATA_SOURCE_SYNTHETIC,
                        "ordered_at": ordered_iso,
                        "total_paise": total_paise,
                    },
                )
                inserted_baskets += 1
                rest_inserted += 1

                for item_id, qty in sorted(selected_items.items()):
                    ext_id, unit_price, _is_veg = catalog[item_id]
                    session.execute(
                        text(
                            "INSERT INTO order_basket_items ("
                            "id, basket_id, menu_item_id, swiggy_item_id, quantity, unit_price_paise"
                            ") VALUES ("
                            ":id, :basket_id, :menu_item_id, :swiggy_item_id, :quantity, :unit_price_paise"
                            ")"
                        ),
                        {
                            "id": f"sbi_{basket_id}_{item_id}",
                            "basket_id": basket_id,
                            "menu_item_id": item_id,
                            "swiggy_item_id": ext_id,
                            "quantity": qty,
                            "unit_price_paise": unit_price,
                        },
                    )
                    inserted_items += 1

            per_restaurant[rest_id] = rest_inserted

    return {
        "data_source": DATA_SOURCE_SYNTHETIC,
        "seed": seed,
        "inserted_baskets": inserted_baskets,
        "inserted_items": inserted_items,
        "skipped_existing": skipped_existing,
        "per_restaurant": per_restaurant,
    }
