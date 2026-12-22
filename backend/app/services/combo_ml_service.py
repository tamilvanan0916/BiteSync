"""FP-Growth frequent itemset mining, association rules, and recommendation engine.

Uses mlxtend.frequent_patterns (fpgrowth + association_rules) imported lazily
so lightweight modules and skeleton import tests stay fast.

Rules:
- Strictly distinct item presence per basket (quantities never inflate support).
- Strictly one restaurant per analysis run (never combines restaurants).
- Excludes incomplete/cancelled baskets and combo-driven baskets from discovery.
- Exact integer paise for all prices and savings. Zero float money.
- Never auto-publishes recommendations (created in RECOMMENDED status).
- Honest INSUFFICIENT_DATA result when eligible baskets < min_eligible_baskets.
"""

import hashlib
import json
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from app.core.errors import NotFoundError, ValidationFailedError
from app.db.session import read_session, write_transaction

DEFAULT_MIN_ELIGIBLE_BASKETS = 50
DEFAULT_MIN_COOCCURRENCE = 10
DEFAULT_MIN_SUPPORT = 0.05
DEFAULT_MIN_CONFIDENCE = 0.50
DEFAULT_MIN_LIFT = 1.10
DEFAULT_MAX_ITEMSET_SIZE = 4
DEFAULT_DISCOUNT_PERCENT = 12
DEFAULT_MAX_RECOMMENDATIONS = 10
DEFAULT_COMBO_EXPIRY_DAYS = 14


def _default_wall_clock() -> datetime:
    return datetime.now(UTC)


def _format_utc(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def compute_combo_dedup_key(restaurant_id: str, item_quantities: list[tuple[str, int]]) -> str:
    """Build a deterministic canonical deduplication key for a restaurant combo."""
    canonical = sorted((item_id, int(qty)) for item_id, qty in item_quantities)
    raw = json.dumps([restaurant_id, canonical], separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class AnalysisThresholds:
    min_eligible_baskets: int = DEFAULT_MIN_ELIGIBLE_BASKETS
    min_cooccurrence: int = DEFAULT_MIN_COOCCURRENCE
    min_support: float = DEFAULT_MIN_SUPPORT
    min_confidence: float = DEFAULT_MIN_CONFIDENCE
    min_lift: float = DEFAULT_MIN_LIFT
    max_itemset_size: int = DEFAULT_MAX_ITEMSET_SIZE
    discount_percent: int = DEFAULT_DISCOUNT_PERCENT
    max_recommendations: int = DEFAULT_MAX_RECOMMENDATIONS

    def validate(self) -> None:
        if type(self.min_eligible_baskets) is not int or self.min_eligible_baskets < 1:
            raise ValidationFailedError("min_eligible_baskets must be an integer >= 1.")
        if type(self.min_cooccurrence) is not int or self.min_cooccurrence < 1:
            raise ValidationFailedError("min_cooccurrence must be an integer >= 1.")
        if not 0.0 < float(self.min_support) <= 1.0:
            raise ValidationFailedError("min_support must be in (0, 1].")
        if not 0.0 < float(self.min_confidence) <= 1.0:
            raise ValidationFailedError("min_confidence must be in (0, 1].")
        if float(self.min_lift) <= 0.0:
            raise ValidationFailedError("min_lift must be > 0.")
        if type(self.max_itemset_size) is not int or not 2 <= self.max_itemset_size <= 6:
            raise ValidationFailedError("max_itemset_size must be an integer from 2 to 6.")
        if type(self.discount_percent) is not int or not 1 <= self.discount_percent <= 50:
            raise ValidationFailedError("discount_percent must be an integer from 1 to 50.")
        if type(self.max_recommendations) is not int or not 1 <= self.max_recommendations <= 50:
            raise ValidationFailedError("max_recommendations must be an integer from 1 to 50.")


@dataclass(frozen=True)
class AnalysisRunSummary:
    run_id: str
    restaurant_id: str
    data_source: str
    status: str
    eligible_basket_count: int
    frequent_itemset_count: int
    rule_count: int
    recommendation_count: int
    created_recommendation_ids: tuple[str, ...]
    note: str
    created_at: str


def _classify_run_data_source(sources: set[str]) -> str:
    if not sources:
        return "synthetic_demo"
    if len(sources) == 1:
        only = next(iter(sources))
        if only in ("synthetic_demo", "simulated_group_completion", "verified_order"):
            return only
    return "mixed_simulated"


def _compute_discounted_price_paise(original_price_paise: int, discount_percent: int) -> int:
    """Exact integer-paise discount ensuring 0 < combo_price < original_price."""
    if original_price_paise < 2:
        raise ValueError("Original price must be at least 2 paise to discount.")
    discount_paise = max(1, (original_price_paise * discount_percent) // 100)
    combo_price = original_price_paise - discount_paise
    if combo_price < 1:
        combo_price = original_price_paise - 1
    return combo_price


def _build_explanation(
    *,
    item_names: list[str],
    frequency: int,
    eligible_baskets: int,
    support: float,
    confidence: float | None,
    lift: float | None,
    avg_group_size: float,
    data_source: str,
) -> str:
    label = " + ".join(item_names)
    source_note = (
        "Simulated historical baskets"
        if data_source != "verified_order"
        else "Verified historical baskets"
    )
    parts = [
        f"{source_note}: {label} appeared together in {frequency}/{eligible_baskets} "
        f"eligible completed baskets (support={support:.4f}",
    ]
    if confidence is not None:
        parts.append(f", confidence={confidence:.4f}")
    if lift is not None:
        parts.append(f", lift={lift:.4f}")
    parts.append(
        f", avg group size={avg_group_size:.2f}). "
        "Descriptive co-occurrence pattern only; not a guaranteed future order prediction."
    )
    return "".join(parts)


class ComboMLService:
    """Runs deterministic FP-Growth analysis and creates RECOMMENDED combos."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        *,
        wall_clock: Callable[[], datetime] = _default_wall_clock,
    ) -> None:
        self._session_factory = session_factory
        self._wall_clock = wall_clock

    def analyze_restaurant(
        self,
        restaurant_id: str,
        *,
        thresholds: AnalysisThresholds | None = None,
    ) -> AnalysisRunSummary:
        cfg = thresholds or AnalysisThresholds()
        cfg.validate()

        now = self._wall_clock().astimezone(UTC)
        now_iso = _format_utc(now)
        expires_iso = _format_utc(now + timedelta(days=DEFAULT_COMBO_EXPIRY_DAYS))
        run_id = f"run_{uuid.uuid4().hex}"

        with read_session(self._session_factory) as session:
            rest_row = session.execute(
                text(
                    "SELECT id, campus_id, name, availability_status "
                    "FROM restaurants WHERE id = :id"
                ),
                {"id": restaurant_id},
            ).fetchone()
            if rest_row is None:
                raise NotFoundError("Restaurant not found.")
            campus_id = str(rest_row[1])

            basket_rows = session.execute(
                text(
                    "SELECT b.id, b.group_size, b.meal_period, b.data_source, bi.menu_item_id "
                    "FROM order_baskets b "
                    "JOIN order_basket_items bi ON bi.basket_id = b.id "
                    "WHERE b.restaurant_id = :rest_id "
                    "AND b.status = 'COMPLETED' "
                    "AND b.is_combo_driven = 0 "
                    "ORDER BY b.id, bi.menu_item_id"
                ),
                {"rest_id": restaurant_id},
            ).fetchall()

            menu_rows = session.execute(
                text(
                    "SELECT id, external_item_id, name, unit_price_paise, is_available "
                    "FROM menu_items WHERE restaurant_id = :rest_id ORDER BY id"
                ),
                {"rest_id": restaurant_id},
            ).fetchall()

        menu_map: dict[str, dict[str, object]] = {
            str(r[0]): {
                "id": str(r[0]),
                "swiggy_item_id": str(r[1]),
                "name": str(r[2]),
                "unit_price_paise": int(r[3]),
                "is_available": int(r[4]) == 1,
            }
            for r in menu_rows
        }

        # Group by basket using DISTINCT item sets so quantity never inflates support.
        baskets: dict[str, tuple[int, str, str, set[str]]] = {}
        for basket_id, group_size, meal_period, data_source, menu_item_id in basket_rows:
            b_id = str(basket_id)
            if b_id not in baskets:
                baskets[b_id] = (int(group_size), str(meal_period), str(data_source), set())
            baskets[b_id][3].add(str(menu_item_id))

        eligible_ids = sorted(baskets.keys())
        eligible_count = len(eligible_ids)
        data_sources = {baskets[b_id][2] for b_id in eligible_ids}
        run_data_source = _classify_run_data_source(data_sources)

        if eligible_count < cfg.min_eligible_baskets:
            note = (
                f"Insufficient eligible completed non-combo baskets "
                f"({eligible_count} found; minimum {cfg.min_eligible_baskets} required)."
            )
            with write_transaction(self._session_factory) as session:
                session.execute(
                    text(
                        "INSERT INTO combo_analysis_runs ("
                        "id, restaurant_id, data_source, eligible_basket_count, "
                        "min_eligible_baskets, min_cooccurrence, min_support, "
                        "min_confidence, min_lift, max_itemset_size, "
                        "frequent_itemset_count, rule_count, recommendation_count, "
                        "status, note, created_at"
                        ") VALUES ("
                        ":id, :restaurant_id, :data_source, :eligible_basket_count, "
                        ":min_eligible_baskets, :min_cooccurrence, :min_support, "
                        ":min_confidence, :min_lift, :max_itemset_size, "
                        "0, 0, 0, 'INSUFFICIENT_DATA', :note, :created_at"
                        ")"
                    ),
                    {
                        "id": run_id,
                        "restaurant_id": restaurant_id,
                        "data_source": run_data_source,
                        "eligible_basket_count": eligible_count,
                        "min_eligible_baskets": cfg.min_eligible_baskets,
                        "min_cooccurrence": cfg.min_cooccurrence,
                        "min_support": float(cfg.min_support),
                        "min_confidence": float(cfg.min_confidence),
                        "min_lift": float(cfg.min_lift),
                        "max_itemset_size": cfg.max_itemset_size,
                        "note": note,
                        "created_at": now_iso,
                    },
                )
            return AnalysisRunSummary(
                run_id=run_id,
                restaurant_id=restaurant_id,
                data_source=run_data_source,
                status="INSUFFICIENT_DATA",
                eligible_basket_count=eligible_count,
                frequent_itemset_count=0,
                rule_count=0,
                recommendation_count=0,
                created_recommendation_ids=(),
                note=note,
                created_at=now_iso,
            )

        # Lazy imports keep startup and skeleton smoke tests lightweight.
        import pandas as pd
        from mlxtend.frequent_patterns import association_rules, fpgrowth
        from mlxtend.preprocessing import TransactionEncoder

        transactions = [sorted(baskets[b_id][3]) for b_id in eligible_ids]
        encoder = TransactionEncoder()
        encoded = encoder.fit(transactions).transform(transactions)
        df = pd.DataFrame(encoded, columns=encoder.columns_)

        # Subtract a tiny epsilon so exact min_cooccurrence counts cannot be dropped by
        # floating-point rounding; exact integer and support bounds are enforced below.
        _eps = 1e-12
        cooc_support = max(_eps, (cfg.min_cooccurrence / eligible_count) - _eps)
        effective_min_support = max(max(_eps, float(cfg.min_support) - _eps), cooc_support)
        freq_df = fpgrowth(
            df,
            min_support=effective_min_support,
            use_colnames=True,
            max_len=cfg.max_itemset_size,
        )

        # Helper to compute exact frequency, avg group size, and meal-period counts.
        def _stats_for(item_set: frozenset[str]) -> tuple[int, float, dict[str, int]]:
            gs_total = 0
            count = 0
            meals: Counter[str] = Counter()
            for b_id in eligible_ids:
                gs, meal, _src, items = baskets[b_id]
                if item_set.issubset(items):
                    count += 1
                    gs_total += gs
                    meals[meal] += 1
            avg_gs = (gs_total / count) if count > 0 else 1.0
            return count, avg_gs, dict(sorted(meals.items()))

        itemset_records: list[dict[str, object]] = []
        pattern_id_by_items: dict[tuple[str, ...], str] = {}

        if not freq_df.empty:
            freq_rows = []
            for _idx, row in freq_df.iterrows():
                items_sorted = tuple(sorted(str(x) for x in row["itemsets"]))
                if len(items_sorted) < 2:
                    continue
                freq_count, avg_gs, meals = _stats_for(frozenset(items_sorted))
                if freq_count < cfg.min_cooccurrence:
                    continue
                exact_support = freq_count / eligible_count
                if exact_support < float(cfg.min_support):
                    continue
                freq_rows.append((exact_support, freq_count, len(items_sorted), items_sorted, avg_gs, meals))

            # Deterministic ordering: highest support, highest frequency, canonical IDs.
            freq_rows.sort(key=lambda r: (-r[0], -r[1], r[3]))
            for exact_support, freq_count, _size, items_sorted, avg_gs, meals in freq_rows:
                pat_id = f"pat_{uuid.uuid4().hex}"
                pattern_id_by_items[items_sorted] = pat_id
                itemset_records.append(
                    {
                        "id": pat_id,
                        "run_id": run_id,
                        "restaurant_id": restaurant_id,
                        "pattern_type": "ITEMSET",
                        "item_ids_json": json.dumps(list(items_sorted)),
                        "antecedent_ids_json": None,
                        "consequent_ids_json": None,
                        "item_names_json": json.dumps(
                            [str(menu_map[i]["name"]) if i in menu_map else i for i in items_sorted]
                        ),
                        "frequency": freq_count,
                        "eligible_baskets": eligible_count,
                        "support": round(exact_support, 6),
                        "confidence": None,
                        "lift": None,
                        "avg_group_size": round(avg_gs, 4),
                        "meal_period_summary_json": json.dumps(meals),
                        "data_source": run_data_source,
                        "created_at": now_iso,
                    }
                )

        rule_records: list[dict[str, object]] = []
        rule_by_items: dict[tuple[str, ...], dict[str, object]] = {}
        if not freq_df.empty:
            raw_rules = association_rules(
                freq_df,
                metric="confidence",
                min_threshold=float(cfg.min_confidence),
            )
            if not raw_rules.empty:
                candidates = []
                for _idx, row in raw_rules.iterrows():
                    ant = tuple(sorted(str(x) for x in row["antecedents"]))
                    con = tuple(sorted(str(x) for x in row["consequents"]))
                    union_sorted = tuple(sorted(set(ant) | set(con)))
                    lift_val = float(row["lift"])
                    conf_val = float(row["confidence"])
                    if lift_val < float(cfg.min_lift):
                        continue
                    freq_count, avg_gs, meals = _stats_for(frozenset(union_sorted))
                    if freq_count < cfg.min_cooccurrence:
                        continue
                    exact_support = freq_count / eligible_count
                    if exact_support < float(cfg.min_support):
                        continue
                    candidates.append(
                        (lift_val, conf_val, exact_support, freq_count, ant, con, union_sorted, avg_gs, meals)
                    )
                # Deterministic sort: lift desc, confidence desc, support desc, canonical IDs.
                candidates.sort(key=lambda r: (-r[0], -r[1], -r[2], r[4], r[5]))
                for lift_val, conf_val, exact_support, freq_count, ant, con, union_sorted, avg_gs, meals in candidates:
                    pat_id = f"pat_{uuid.uuid4().hex}"
                    rec = {
                        "id": pat_id,
                        "run_id": run_id,
                        "restaurant_id": restaurant_id,
                        "pattern_type": "RULE",
                        "item_ids_json": json.dumps(list(union_sorted)),
                        "antecedent_ids_json": json.dumps(list(ant)),
                        "consequent_ids_json": json.dumps(list(con)),
                        "item_names_json": json.dumps(
                            [str(menu_map[i]["name"]) if i in menu_map else i for i in union_sorted]
                        ),
                        "frequency": freq_count,
                        "eligible_baskets": eligible_count,
                        "support": round(exact_support, 6),
                        "confidence": round(conf_val, 6),
                        "lift": round(lift_val, 6),
                        "avg_group_size": round(avg_gs, 4),
                        "meal_period_summary_json": json.dumps(meals),
                        "data_source": run_data_source,
                        "created_at": now_iso,
                        "_items_tuple": union_sorted,
                        "_meals": meals,
                    }
                    rule_records.append(rec)
                    if union_sorted not in rule_by_items:
                        rule_by_items[union_sorted] = rec

        # Build candidate recommendations (one best rule per unique itemset).
        rec_candidates: list[dict[str, object]] = []
        for items_sorted, rule_rec in sorted(
            rule_by_items.items(),
            key=lambda kv: (
                -float(kv[1]["lift"]),
                -float(kv[1]["confidence"]),
                -float(kv[1]["support"]),
                kv[0],
            ),
        ):
            if len(rec_candidates) >= cfg.max_recommendations:
                break
            # Validate all items exist in this restaurant, are available, and price > 0.
            if not all(i in menu_map and bool(menu_map[i]["is_available"]) for i in items_sorted):
                continue
            original_paise = sum(int(menu_map[i]["unit_price_paise"]) for i in items_sorted)
            if original_paise < 2:
                continue
            combo_price_paise = _compute_discounted_price_paise(
                original_paise,
                cfg.discount_percent,
            )
            if not (0 < combo_price_paise < original_paise):
                continue

            dedup_key = compute_combo_dedup_key(
                restaurant_id,
                [(i, 1) for i in items_sorted],
            )
            names = [str(menu_map[i]["name"]) for i in items_sorted]
            short_title = " + ".join(names)
            if len(short_title) > 110:
                short_title = short_title[:107] + "..."
            meals = rule_rec["_meals"]
            top_meal = max(meals.items(), key=lambda kv: (kv[1], kv[0]))[0] if meals else "all"
            rec_group_size = max(1, round(float(rule_rec["avg_group_size"])))
            explanation = _build_explanation(
                item_names=names,
                frequency=int(rule_rec["frequency"]),
                eligible_baskets=eligible_count,
                support=float(rule_rec["support"]),
                confidence=float(rule_rec["confidence"]),
                lift=float(rule_rec["lift"]),
                avg_group_size=float(rule_rec["avg_group_size"]),
                data_source=run_data_source,
            )
            rec_candidates.append(
                {
                    "items": items_sorted,
                    "dedup_key": dedup_key,
                    "pattern_id": str(rule_rec["id"]),
                    "name": f"{short_title} Combo" if len(short_title) <= 114 else short_title,
                    "description": (
                        f"Simulated smart combo recommendation ({cfg.discount_percent}% off combined menu price). "
                        "Requires BiteSync demonstration partner approval before student activation."
                    ),
                    "explanation": explanation,
                    "original_price_paise": original_paise,
                    "combo_price_paise": combo_price_paise,
                    "savings_paise": original_paise - combo_price_paise,
                    "recommended_group_size": rec_group_size,
                    "meal_period": top_meal,
                    "support": float(rule_rec["support"]),
                    "confidence": float(rule_rec["confidence"]),
                    "lift": float(rule_rec["lift"]),
                    "frequency": int(rule_rec["frequency"]),
                    "eligible_baskets": eligible_count,
                }
            )

        created_rec_ids: list[str] = []
        note = (
            f"Analyzed {eligible_count} eligible baskets via mlxtend FP-Growth "
            f"({len(itemset_records)} itemsets, {len(rule_records)} rules)."
        )
        with write_transaction(self._session_factory) as session:
            session.execute(
                text(
                    "INSERT INTO combo_analysis_runs ("
                    "id, restaurant_id, data_source, eligible_basket_count, "
                    "min_eligible_baskets, min_cooccurrence, min_support, "
                    "min_confidence, min_lift, max_itemset_size, "
                    "frequent_itemset_count, rule_count, recommendation_count, "
                    "status, note, created_at"
                    ") VALUES ("
                    ":id, :restaurant_id, :data_source, :eligible_basket_count, "
                    ":min_eligible_baskets, :min_cooccurrence, :min_support, "
                    ":min_confidence, :min_lift, :max_itemset_size, "
                    ":frequent_itemset_count, :rule_count, :recommendation_count, "
                    "'COMPLETED', :note, :created_at"
                    ")"
                ),
                {
                    "id": run_id,
                    "restaurant_id": restaurant_id,
                    "data_source": run_data_source,
                    "eligible_basket_count": eligible_count,
                    "min_eligible_baskets": cfg.min_eligible_baskets,
                    "min_cooccurrence": cfg.min_cooccurrence,
                    "min_support": float(cfg.min_support),
                    "min_confidence": float(cfg.min_confidence),
                    "min_lift": float(cfg.min_lift),
                    "max_itemset_size": cfg.max_itemset_size,
                    "frequent_itemset_count": len(itemset_records),
                    "rule_count": len(rule_records),
                    "recommendation_count": 0,  # Updated after dedup inserts.
                    "note": note,
                    "created_at": now_iso,
                },
            )

            for rec in itemset_records:
                session.execute(
                    text(
                        "INSERT INTO combo_patterns ("
                        "id, run_id, restaurant_id, pattern_type, item_ids_json, "
                        "antecedent_ids_json, consequent_ids_json, item_names_json, "
                        "frequency, eligible_baskets, support, confidence, lift, "
                        "avg_group_size, meal_period_summary_json, data_source, created_at"
                        ") VALUES ("
                        ":id, :run_id, :restaurant_id, :pattern_type, :item_ids_json, "
                        ":antecedent_ids_json, :consequent_ids_json, :item_names_json, "
                        ":frequency, :eligible_baskets, :support, :confidence, :lift, "
                        ":avg_group_size, :meal_period_summary_json, :data_source, :created_at"
                        ")"
                    ),
                    rec,
                )

            for rec in rule_records:
                params = {k: v for k, v in rec.items() if not k.startswith("_")}
                session.execute(
                    text(
                        "INSERT INTO combo_patterns ("
                        "id, run_id, restaurant_id, pattern_type, item_ids_json, "
                        "antecedent_ids_json, consequent_ids_json, item_names_json, "
                        "frequency, eligible_baskets, support, confidence, lift, "
                        "avg_group_size, meal_period_summary_json, data_source, created_at"
                        ") VALUES ("
                        ":id, :run_id, :restaurant_id, :pattern_type, :item_ids_json, "
                        ":antecedent_ids_json, :consequent_ids_json, :item_names_json, "
                        ":frequency, :eligible_baskets, :support, :confidence, :lift, "
                        ":avg_group_size, :meal_period_summary_json, :data_source, :created_at"
                        ")"
                    ),
                    params,
                )

            for cand in rec_candidates:
                existing_combo = session.execute(
                    text("SELECT id FROM combos WHERE dedup_key = :dk"),
                    {"dk": cand["dedup_key"]},
                ).scalar_one_or_none()
                if existing_combo is not None:
                    continue

                combo_id = f"cmb_{uuid.uuid4().hex}"
                session.execute(
                    text(
                        "INSERT INTO combos ("
                        "id, restaurant_id, campus_id, source_run_id, source_pattern_id, "
                        "dedup_key, name, description, explanation, status, "
                        "original_price_paise, combo_price_paise, savings_paise, "
                        "recommended_group_size, meal_period, support, confidence, lift, "
                        "frequency, eligible_baskets, data_source, expires_at, "
                        "created_at, updated_at"
                        ") VALUES ("
                        ":id, :restaurant_id, :campus_id, :source_run_id, :source_pattern_id, "
                        ":dedup_key, :name, :description, :explanation, 'RECOMMENDED', "
                        ":original_price_paise, :combo_price_paise, :savings_paise, "
                        ":recommended_group_size, :meal_period, :support, :confidence, :lift, "
                        ":frequency, :eligible_baskets, 'SMART_COMBO_SIMULATION', :expires_at, "
                        ":created_at, :updated_at"
                        ")"
                    ),
                    {
                        "id": combo_id,
                        "restaurant_id": restaurant_id,
                        "campus_id": campus_id,
                        "source_run_id": run_id,
                        "source_pattern_id": cand["pattern_id"],
                        "dedup_key": cand["dedup_key"],
                        "name": cand["name"],
                        "description": cand["description"],
                        "explanation": cand["explanation"],
                        "original_price_paise": cand["original_price_paise"],
                        "combo_price_paise": cand["combo_price_paise"],
                        "savings_paise": cand["savings_paise"],
                        "recommended_group_size": cand["recommended_group_size"],
                        "meal_period": cand["meal_period"],
                        "support": cand["support"],
                        "confidence": cand["confidence"],
                        "lift": cand["lift"],
                        "frequency": cand["frequency"],
                        "eligible_baskets": cand["eligible_baskets"],
                        "expires_at": expires_iso,
                        "created_at": now_iso,
                        "updated_at": now_iso,
                    },
                )
                for item_id in cand["items"]:
                    item_info = menu_map[item_id]
                    session.execute(
                        text(
                            "INSERT INTO combo_items ("
                            "id, combo_id, menu_item_id, swiggy_item_id, "
                            "name_snapshot, quantity, unit_price_snapshot_paise"
                            ") VALUES ("
                            ":id, :combo_id, :menu_item_id, :swiggy_item_id, "
                            ":name_snapshot, 1, :unit_price_snapshot_paise"
                            ")"
                        ),
                        {
                            "id": f"cbi_{uuid.uuid4().hex}",
                            "combo_id": combo_id,
                            "menu_item_id": item_id,
                            "swiggy_item_id": item_info["swiggy_item_id"],
                            "name_snapshot": item_info["name"],
                            "unit_price_snapshot_paise": item_info["unit_price_paise"],
                        },
                    )
                session.execute(
                    text(
                        "INSERT INTO combo_audit_events ("
                        "id, combo_id, action, from_status, to_status, "
                        "actor_type, detail, created_at"
                        ") VALUES ("
                        ":id, :combo_id, 'RECOMMENDED_FROM_FPGROWTH', NULL, 'RECOMMENDED', "
                        "'system', :detail, :created_at"
                        ")"
                    ),
                    {
                        "id": f"cae_{uuid.uuid4().hex}",
                        "combo_id": combo_id,
                        "detail": f"Generated by analysis run {run_id}.",
                        "created_at": now_iso,
                    },
                )
                created_rec_ids.append(combo_id)

            session.execute(
                text(
                    "UPDATE combo_analysis_runs SET recommendation_count = :cnt WHERE id = :id"
                ),
                {"cnt": len(created_rec_ids), "id": run_id},
            )

        return AnalysisRunSummary(
            run_id=run_id,
            restaurant_id=restaurant_id,
            data_source=run_data_source,
            status="COMPLETED",
            eligible_basket_count=eligible_count,
            frequent_itemset_count=len(itemset_records),
            rule_count=len(rule_records),
            recommendation_count=len(created_rec_ids),
            created_recommendation_ids=tuple(created_rec_ids),
            note=note,
            created_at=now_iso,
        )
