"""Transactional Smart Combo lifecycle, group matching, application, and snapshots."""

import json
import uuid
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.core.errors import (
    ComboAlreadyAppliedError,
    ComboNotApplicableError,
    GroupNotOpenError,
    InvalidStateTransitionError,
    NotFoundError,
    ValidationFailedError,
)
from app.db.session import read_session, write_transaction
from app.services.combo_matching_service import (
    CartEntryForMatch,
    ComboRequirement,
    ComboSavingsBreakdown,
    allocate_combo_discount,
    match_combo_to_cart,
)
from app.services.combo_ml_service import (
    DEFAULT_COMBO_EXPIRY_DAYS,
    compute_combo_dedup_key,
)

DEMO_APPROVAL_SOURCE = "bitesync_demo_partner"
DEMO_APPROVAL_LABEL = (
    "BiteSync demonstration approval (not official Swiggy restaurant approval)"
)
SIMULATED_COMPLETION_DISCLAIMER = (
    "Simulated completion event only; not a real Swiggy order or delivery."
)

ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "RECOMMENDED": frozenset({"PENDING_REVIEW", "APPROVED", "REJECTED", "EXPIRED"}),
    "PENDING_REVIEW": frozenset({"APPROVED", "REJECTED", "EXPIRED"}),
    "APPROVED": frozenset({"ACTIVE", "PAUSED", "REJECTED", "EXPIRED"}),
    "ACTIVE": frozenset({"PAUSED", "EXPIRED"}),
    "PAUSED": frozenset({"ACTIVE", "REJECTED", "EXPIRED"}),
    "REJECTED": frozenset(),
    "EXPIRED": frozenset(),
}

EDITABLE_STATUSES = frozenset({"RECOMMENDED", "PENDING_REVIEW", "APPROVED", "PAUSED"})


def _default_wall_clock() -> datetime:
    return datetime.now(UTC)


def _format_utc(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _parse_utc(value: str | None) -> datetime | None:
    if not value:
        return None
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


class ComboService:
    """Manages combo lifecycle, recommendations, matching, application, and snapshots."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        *,
        wall_clock: Callable[[], datetime] = _default_wall_clock,
    ) -> None:
        self._session_factory = session_factory
        self._wall_clock = wall_clock

    def _effective_status(self, status: str, expires_at: str | None, now: datetime) -> str:
        if status in ("RECOMMENDED", "PENDING_REVIEW", "APPROVED", "ACTIVE", "PAUSED"):
            exp = _parse_utc(expires_at)
            if exp is not None and exp <= now:
                return "EXPIRED"
        return status

    def _load_combo_dict_in_session(
        self,
        session: Session,
        combo_id: str,
        now: datetime,
    ) -> dict[str, object] | None:
        row = session.execute(
            text(
                "SELECT id, restaurant_id, campus_id, source_run_id, source_pattern_id, "
                "name, description, explanation, status, original_price_paise, "
                "combo_price_paise, savings_paise, recommended_group_size, meal_period, "
                "support, confidence, lift, frequency, eligible_baskets, data_source, "
                "approval_source, approved_at, activated_at, paused_at, rejected_at, "
                "rejection_reason, expires_at, created_at, updated_at "
                "FROM combos WHERE id = :id"
            ),
            {"id": combo_id},
        ).fetchone()
        if row is None:
            return None
        items = session.execute(
            text(
                "SELECT id, menu_item_id, swiggy_item_id, name_snapshot, quantity, "
                "unit_price_snapshot_paise FROM combo_items WHERE combo_id = :cid "
                "ORDER BY menu_item_id"
            ),
            {"cid": combo_id},
        ).fetchall()
        eff_status = self._effective_status(str(row[8]), row[26], now)
        approval_source = row[20]
        return {
            "id": str(row[0]),
            "restaurant_id": str(row[1]),
            "campus_id": str(row[2]),
            "source_run_id": row[3],
            "source_pattern_id": row[4],
            "name": str(row[5]),
            "description": str(row[6]),
            "explanation": str(row[7]),
            "status": eff_status,
            "original_price_paise": int(row[9]),
            "combo_price_paise": int(row[10]),
            "savings_paise": int(row[11]),
            "recommended_group_size": int(row[12]),
            "meal_period": str(row[13]),
            "support": float(row[14]) if row[14] is not None else None,
            "confidence": float(row[15]) if row[15] is not None else None,
            "lift": float(row[16]) if row[16] is not None else None,
            "frequency": int(row[17]) if row[17] is not None else None,
            "eligible_baskets": int(row[18]) if row[18] is not None else None,
            "data_source": str(row[19]),
            "approval_source": approval_source,
            "approval_label": DEMO_APPROVAL_LABEL if approval_source == DEMO_APPROVAL_SOURCE else None,
            "approved_at": row[21],
            "activated_at": row[22],
            "paused_at": row[23],
            "rejected_at": row[24],
            "rejection_reason": row[25],
            "expires_at": row[26],
            "created_at": str(row[27]),
            "updated_at": str(row[28]),
            "items": [
                {
                    "id": str(it[0]),
                    "menu_item_id": str(it[1]),
                    "swiggy_item_id": str(it[2]),
                    "name": str(it[3]),
                    "quantity": int(it[4]),
                    "unit_price_snapshot_paise": int(it[5]),
                }
                for it in items
            ],
        }

    def list_combos(
        self,
        *,
        restaurant_id: str | None = None,
        campus_id: str | None = None,
        status_filter: str | None = None,
        active_only: bool = True,
    ) -> list[dict[str, object]]:
        now = self._wall_clock().astimezone(UTC)
        clauses: list[str] = []
        params: dict[str, object] = {}
        if restaurant_id is not None:
            clauses.append("restaurant_id = :rest_id")
            params["rest_id"] = restaurant_id
        if campus_id is not None:
            clauses.append("campus_id = :campus_id")
            params["campus_id"] = campus_id
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with read_session(self._session_factory) as session:
            ids = [
                str(r[0])
                for r in session.execute(
                    text(f"SELECT id FROM combos {where_sql} ORDER BY created_at DESC, id"),
                    params,
                ).fetchall()
            ]
            results: list[dict[str, object]] = []
            for cid in ids:
                combo = self._load_combo_dict_in_session(session, cid, now)
                if combo is None:
                    continue
                if active_only and combo["status"] != "ACTIVE":
                    continue
                if not active_only and status_filter is not None and combo["status"] != status_filter:
                    continue
                results.append(combo)
            return results

    def get_combo(self, combo_id: str, *, active_only: bool = False) -> dict[str, object]:
        now = self._wall_clock().astimezone(UTC)
        with read_session(self._session_factory) as session:
            combo = self._load_combo_dict_in_session(session, combo_id, now)
            if combo is None:
                raise NotFoundError("Combo not found.")
            if active_only and combo["status"] != "ACTIVE":
                raise NotFoundError("Combo not found.")
            return combo

    def list_recommendations(
        self,
        *,
        restaurant_id: str | None = None,
    ) -> list[dict[str, object]]:
        now = self._wall_clock().astimezone(UTC)
        clauses = ["status IN ('RECOMMENDED', 'PENDING_REVIEW')"]
        params: dict[str, object] = {}
        if restaurant_id is not None:
            clauses.append("restaurant_id = :rest_id")
            params["rest_id"] = restaurant_id
        with read_session(self._session_factory) as session:
            ids = [
                str(r[0])
                for r in session.execute(
                    text(
                        f"SELECT id FROM combos WHERE {' AND '.join(clauses)} "
                        "ORDER BY lift DESC, confidence DESC, id"
                    ),
                    params,
                ).fetchall()
            ]
            out: list[dict[str, object]] = []
            for cid in ids:
                combo = self._load_combo_dict_in_session(session, cid, now)
                if combo is not None and combo["status"] in ("RECOMMENDED", "PENDING_REVIEW"):
                    out.append(combo)
            return out

    def get_recommendation(self, recommendation_id: str) -> dict[str, object]:
        combo = self.get_combo(recommendation_id, active_only=False)
        if combo["source_run_id"] is None and combo["status"] not in ("RECOMMENDED", "PENDING_REVIEW"):
            raise NotFoundError("Recommendation not found.")
        return combo

    def list_patterns(
        self,
        *,
        restaurant_id: str | None = None,
        pattern_type: str | None = None,
        run_id: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, object]]:
        clauses: list[str] = []
        params: dict[str, object] = {"limit": limit}
        if restaurant_id is not None:
            clauses.append("restaurant_id = :rest_id")
            params["rest_id"] = restaurant_id
        if pattern_type is not None:
            clauses.append("pattern_type = :ptype")
            params["ptype"] = pattern_type
        if run_id is not None:
            clauses.append("run_id = :run_id")
            params["run_id"] = run_id
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with read_session(self._session_factory) as session:
            rows = session.execute(
                text(
                    "SELECT id, run_id, restaurant_id, pattern_type, item_ids_json, "
                    "antecedent_ids_json, consequent_ids_json, item_names_json, "
                    "frequency, eligible_baskets, support, confidence, lift, "
                    f"avg_group_size, meal_period_summary_json, data_source, created_at "
                    f"FROM combo_patterns {where_sql} "
                    "ORDER BY COALESCE(lift, 0) DESC, support DESC, id LIMIT :limit"
                ),
                params,
            ).fetchall()
            return [
                {
                    "id": str(r[0]),
                    "run_id": str(r[1]),
                    "restaurant_id": str(r[2]),
                    "pattern_type": str(r[3]),
                    "item_ids": json.loads(r[4]),
                    "antecedent_ids": json.loads(r[5]) if r[5] else None,
                    "consequent_ids": json.loads(r[6]) if r[6] else None,
                    "item_names": json.loads(r[7]),
                    "frequency": int(r[8]),
                    "eligible_baskets": int(r[9]),
                    "support": float(r[10]),
                    "confidence": float(r[11]) if r[11] is not None else None,
                    "lift": float(r[12]) if r[12] is not None else None,
                    "avg_group_size": float(r[13]),
                    "meal_period_summary": json.loads(r[14]),
                    "data_source": str(r[15]),
                    "created_at": str(r[16]),
                }
                for r in rows
            ]

    def create_manual_combo(
        self,
        *,
        restaurant_id: str,
        name: str,
        items: list[tuple[str, int]],  # (menu_item_id, quantity)
        combo_price_paise: int,
        description: str = "",
        recommended_group_size: int = 2,
        meal_period: str = "all",
        expires_at: str | None = None,
    ) -> dict[str, object]:
        cleaned_name = name.strip()
        if not 2 <= len(cleaned_name) <= 120:
            raise ValidationFailedError("Combo name must be 2 to 120 characters.")
        if not items:
            raise ValidationFailedError("Combo must include at least one menu item.")
        if type(combo_price_paise) is not int or combo_price_paise <= 0:
            raise ValidationFailedError("combo_price_paise must be a positive integer.")

        # Reject duplicate menu_item_id entries explicitly.
        seen_ids: set[str] = set()
        for item_id, qty in items:
            if item_id in seen_ids:
                raise ValidationFailedError("Duplicate menu_item_id in combo items.")
            if type(qty) is not int or not 1 <= qty <= 50:
                raise ValidationFailedError("Item quantity must be an integer from 1 to 50.")
            seen_ids.add(item_id)

        now = self._wall_clock().astimezone(UTC)
        now_iso = _format_utc(now)
        resolved_expires = expires_at or _format_utc(now + timedelta(days=DEFAULT_COMBO_EXPIRY_DAYS))
        try:
            exp_dt = _parse_utc(resolved_expires)
        except ValueError:
            raise ValidationFailedError(
                "expires_at must be a valid future UTC ISO-8601 timestamp."
            ) from None
        if exp_dt is None or exp_dt <= now:
            raise ValidationFailedError("expires_at must be a future UTC ISO-8601 timestamp.")

        dedup_key = compute_combo_dedup_key(restaurant_id, items)
        combo_id = f"cmb_{uuid.uuid4().hex}"

        with write_transaction(self._session_factory) as session:
            rest = session.execute(
                text("SELECT id, campus_id FROM restaurants WHERE id = :id"),
                {"id": restaurant_id},
            ).fetchone()
            if rest is None:
                raise NotFoundError("Restaurant not found.")
            campus_id = str(rest[1])

            original_paise = 0
            resolved_items: list[tuple[str, str, str, int, int]] = []
            for item_id, qty in items:
                mi = session.execute(
                    text(
                        "SELECT id, external_item_id, name, unit_price_paise, is_available, restaurant_id "
                        "FROM menu_items WHERE id = :id"
                    ),
                    {"id": item_id},
                ).fetchone()
                if mi is None or str(mi[5]) != restaurant_id:
                    raise ValidationFailedError("All combo items must belong to the selected restaurant.")
                if int(mi[4]) != 1:
                    raise ValidationFailedError("All combo items must be currently available.")
                unit_price = int(mi[3])
                original_paise += unit_price * qty
                resolved_items.append((str(mi[0]), str(mi[1]), str(mi[2]), qty, unit_price))

            if original_paise <= 0 or combo_price_paise >= original_paise:
                raise ValidationFailedError(
                    "combo_price_paise must be positive and strictly lower than original_price_paise."
                )

            try:
                session.execute(
                    text(
                        "INSERT INTO combos ("
                        "id, restaurant_id, campus_id, dedup_key, name, description, explanation, "
                        "status, original_price_paise, combo_price_paise, savings_paise, "
                        "recommended_group_size, meal_period, data_source, expires_at, "
                        "created_at, updated_at"
                        ") VALUES ("
                        ":id, :restaurant_id, :campus_id, :dedup_key, :name, :description, :explanation, "
                        "'PENDING_REVIEW', :original_price_paise, :combo_price_paise, :savings_paise, "
                        ":recommended_group_size, :meal_period, 'PARTNER_MANUAL', :expires_at, "
                        ":created_at, :updated_at"
                        ")"
                    ),
                    {
                        "id": combo_id,
                        "restaurant_id": restaurant_id,
                        "campus_id": campus_id,
                        "dedup_key": dedup_key,
                        "name": cleaned_name,
                        "description": description.strip()[:400],
                        "explanation": "Manually created demonstration combo awaiting partner approval.",
                        "original_price_paise": original_paise,
                        "combo_price_paise": combo_price_paise,
                        "savings_paise": original_paise - combo_price_paise,
                        "recommended_group_size": recommended_group_size,
                        "meal_period": meal_period,
                        "expires_at": _format_utc(exp_dt),
                        "created_at": now_iso,
                        "updated_at": now_iso,
                    },
                )
            except IntegrityError:
                raise ValidationFailedError("A combo with the exact same items and quantities already exists.") from None

            for m_id, ext_id, item_name, qty, price in resolved_items:
                session.execute(
                    text(
                        "INSERT INTO combo_items ("
                        "id, combo_id, menu_item_id, swiggy_item_id, name_snapshot, quantity, unit_price_snapshot_paise"
                        ") VALUES (:id, :cid, :mid, :sid, :name, :qty, :price)"
                    ),
                    {
                        "id": f"cbi_{uuid.uuid4().hex}",
                        "cid": combo_id,
                        "mid": m_id,
                        "sid": ext_id,
                        "name": item_name,
                        "qty": qty,
                        "price": price,
                    },
                )
            session.execute(
                text(
                    "INSERT INTO combo_audit_events ("
                    "id, combo_id, action, from_status, to_status, actor_type, detail, created_at"
                    ") VALUES (:id, :cid, 'MANUAL_CREATE', NULL, 'PENDING_REVIEW', 'demo_partner', '', :ts)"
                ),
                {"id": f"cae_{uuid.uuid4().hex}", "cid": combo_id, "ts": now_iso},
            )
            return self._load_combo_dict_in_session(session, combo_id, now)

    def _transition(
        self,
        combo_id: str,
        target_status: str,
        *,
        action: str,
        actor_type: str = "demo_partner",
        detail: str = "",
        rejection_reason: str | None = None,
    ) -> dict[str, object]:
        now = self._wall_clock().astimezone(UTC)
        now_iso = _format_utc(now)
        with write_transaction(self._session_factory) as session:
            row = session.execute(
                text("SELECT status, expires_at FROM combos WHERE id = :id"),
                {"id": combo_id},
            ).fetchone()
            if row is None:
                raise NotFoundError("Combo not found.")
            current = self._effective_status(str(row[0]), row[1], now)
            if current == "EXPIRED" and str(row[0]) != "EXPIRED":
                session.execute(
                    text("UPDATE combos SET status = 'EXPIRED', updated_at = :ts WHERE id = :id"),
                    {"ts": now_iso, "id": combo_id},
                )
            if target_status not in ALLOWED_TRANSITIONS.get(current, frozenset()):
                raise InvalidStateTransitionError(
                    f"Cannot transition combo from {current} to {target_status}."
                )

            sets = ["status = :status", "updated_at = :ts"]
            params: dict[str, object] = {"status": target_status, "ts": now_iso, "id": combo_id}
            if target_status == "APPROVED":
                sets.extend(["approval_source = :asrc", "approved_at = :ts"])
                params["asrc"] = DEMO_APPROVAL_SOURCE
            elif target_status == "ACTIVE":
                sets.append("activated_at = :ts")
            elif target_status == "PAUSED":
                sets.append("paused_at = :ts")
            elif target_status == "REJECTED":
                sets.extend(["rejected_at = :ts", "rejection_reason = :reason"])
                params["reason"] = (rejection_reason or "").strip()[:300] or None

            session.execute(
                text(f"UPDATE combos SET {', '.join(sets)} WHERE id = :id"),
                params,
            )
            session.execute(
                text(
                    "INSERT INTO combo_audit_events ("
                    "id, combo_id, action, from_status, to_status, actor_type, detail, created_at"
                    ") VALUES (:eid, :cid, :action, :from_s, :to_s, :actor, :detail, :ts)"
                ),
                {
                    "eid": f"cae_{uuid.uuid4().hex}",
                    "cid": combo_id,
                    "action": action,
                    "from_s": current,
                    "to_s": target_status,
                    "actor": actor_type,
                    "detail": detail[:300],
                    "ts": now_iso,
                },
            )
            return self._load_combo_dict_in_session(session, combo_id, now)

    def submit_for_review(self, combo_id: str) -> dict[str, object]:
        return self._transition(combo_id, "PENDING_REVIEW", action="SUBMIT_REVIEW")

    def approve_combo(self, combo_id: str) -> dict[str, object]:
        return self._transition(combo_id, "APPROVED", action="APPROVE", detail=DEMO_APPROVAL_LABEL)

    def reject_combo(self, combo_id: str, reason: str = "") -> dict[str, object]:
        return self._transition(
            combo_id,
            "REJECTED",
            action="REJECT",
            detail=reason,
            rejection_reason=reason,
        )

    def activate_combo(self, combo_id: str) -> dict[str, object]:
        now = self._wall_clock().astimezone(UTC)
        now_iso = _format_utc(now)
        with write_transaction(self._session_factory) as session:
            row = session.execute(
                text("SELECT status, expires_at FROM combos WHERE id = :id"),
                {"id": combo_id},
            ).fetchone()
            if row is None:
                raise NotFoundError("Combo not found.")
            current = self._effective_status(str(row[0]), row[1], now)
            if current == "EXPIRED" and str(row[0]) != "EXPIRED":
                session.execute(
                    text("UPDATE combos SET status = 'EXPIRED', updated_at = :ts WHERE id = :id"),
                    {"ts": now_iso, "id": combo_id},
                )
            if "ACTIVE" not in ALLOWED_TRANSITIONS.get(current, frozenset()):
                raise InvalidStateTransitionError(
                    f"Cannot transition combo from {current} to ACTIVE."
                )
            item_rows = session.execute(
                text(
                    "SELECT ci.menu_item_id, mi.is_available "
                    "FROM combo_items ci LEFT JOIN menu_items mi ON mi.id = ci.menu_item_id "
                    "WHERE ci.combo_id = :cid"
                ),
                {"cid": combo_id},
            ).fetchall()
            if not item_rows or any(r[1] is None or int(r[1]) != 1 for r in item_rows):
                raise ComboNotApplicableError(
                    "Cannot activate combo containing unavailable menu items."
                )
            session.execute(
                text(
                    "UPDATE combos SET status = 'ACTIVE', activated_at = :ts, updated_at = :ts "
                    "WHERE id = :id"
                ),
                {"ts": now_iso, "id": combo_id},
            )
            session.execute(
                text(
                    "INSERT INTO combo_audit_events ("
                    "id, combo_id, action, from_status, to_status, actor_type, detail, created_at"
                    ") VALUES (:eid, :cid, 'ACTIVATE', :from_s, 'ACTIVE', 'demo_partner', '', :ts)"
                ),
                {
                    "eid": f"cae_{uuid.uuid4().hex}",
                    "cid": combo_id,
                    "from_s": current,
                    "ts": now_iso,
                },
            )
            return self._load_combo_dict_in_session(session, combo_id, now)

    def pause_combo(self, combo_id: str) -> dict[str, object]:
        return self._transition(combo_id, "PAUSED", action="PAUSE")

    def update_combo_price(self, combo_id: str, combo_price_paise: int) -> dict[str, object]:
        if type(combo_price_paise) is not int or combo_price_paise <= 0:
            raise ValidationFailedError("combo_price_paise must be a positive integer.")
        now = self._wall_clock().astimezone(UTC)
        now_iso = _format_utc(now)
        with write_transaction(self._session_factory) as session:
            row = session.execute(
                text("SELECT status, original_price_paise, expires_at FROM combos WHERE id = :id"),
                {"id": combo_id},
            ).fetchone()
            if row is None:
                raise NotFoundError("Combo not found.")
            status = self._effective_status(str(row[0]), row[2], now)
            if status not in EDITABLE_STATUSES:
                raise InvalidStateTransitionError(
                    f"Cannot modify price while combo status is {status}."
                )
            open_applied = session.execute(
                text(
                    "SELECT COUNT(gac.group_id) "
                    "FROM group_applied_combos gac "
                    "JOIN food_groups fg ON fg.id = gac.group_id "
                    "WHERE gac.combo_id = :id AND fg.status = 'OPEN'"
                ),
                {"id": combo_id},
            ).scalar_one()
            if int(open_applied) > 0:
                raise InvalidStateTransitionError(
                    "Cannot modify combo price while it is applied to an open group. "
                    "Remove it from open groups before updating price."
                )
            orig = int(row[1])
            if combo_price_paise >= orig:
                raise ValidationFailedError(
                    "combo_price_paise must be strictly lower than original_price_paise."
                )
            savings = orig - combo_price_paise
            session.execute(
                text(
                    "UPDATE combos SET combo_price_paise = :price, savings_paise = :sav, "
                    "updated_at = :ts WHERE id = :id"
                ),
                {"price": combo_price_paise, "sav": savings, "ts": now_iso, "id": combo_id},
            )
            session.execute(
                text(
                    "INSERT INTO combo_audit_events ("
                    "id, combo_id, action, from_status, to_status, actor_type, detail, created_at"
                    ") VALUES (:eid, :cid, 'PRICE_UPDATE', :s, :s, 'demo_partner', :detail, :ts)"
                ),
                {
                    "eid": f"cae_{uuid.uuid4().hex}",
                    "cid": combo_id,
                    "s": status,
                    "detail": f"Updated combo price to {combo_price_paise} paise.",
                    "ts": now_iso,
                },
            )
            return self._load_combo_dict_in_session(session, combo_id, now)

    def update_combo_name(self, combo_id: str, name: str) -> dict[str, object]:
        cleaned = name.strip()
        if not 2 <= len(cleaned) <= 120:
            raise ValidationFailedError("Combo name must be 2 to 120 characters.")
        now = self._wall_clock().astimezone(UTC)
        now_iso = _format_utc(now)
        with write_transaction(self._session_factory) as session:
            row = session.execute(
                text("SELECT status, expires_at FROM combos WHERE id = :id"),
                {"id": combo_id},
            ).fetchone()
            if row is None:
                raise NotFoundError("Combo not found.")
            status = self._effective_status(str(row[0]), row[1], now)
            if status not in EDITABLE_STATUSES:
                raise InvalidStateTransitionError(
                    f"Cannot modify name while combo status is {status}."
                )
            session.execute(
                text("UPDATE combos SET name = :name, updated_at = :ts WHERE id = :id"),
                {"name": cleaned, "ts": now_iso, "id": combo_id},
            )
            session.execute(
                text(
                    "INSERT INTO combo_audit_events ("
                    "id, combo_id, action, from_status, to_status, actor_type, detail, created_at"
                    ") VALUES (:eid, :cid, 'NAME_UPDATE', :s, :s, 'demo_partner', 'Name updated.', :ts)"
                ),
                {"eid": f"cae_{uuid.uuid4().hex}", "cid": combo_id, "s": status, "ts": now_iso},
            )
            return self._load_combo_dict_in_session(session, combo_id, now)

    def _load_group_cart_context(
        self,
        session: Session,
        group_id: str,
    ) -> tuple[dict[str, object], list[tuple[str, str, int]], list[CartEntryForMatch]]:
        grp = session.execute(
            text(
                "SELECT id, campus_id, restaurant_id, status, shared_charge_paise, solo_fee_assumed_paise "
                "FROM food_groups WHERE id = :gid"
            ),
            {"gid": group_id},
        ).fetchone()
        if grp is None:
            raise NotFoundError("Group not found.")
        group_info = {
            "id": str(grp[0]),
            "campus_id": str(grp[1]),
            "restaurant_id": str(grp[2]),
            "status": str(grp[3]),
            "shared_charge_paise": int(grp[4]),
            "solo_fee_assumed_paise": int(grp[5]),
        }
        mem_rows = session.execute(
            text(
                "SELECT id, display_name, join_order FROM group_members "
                "WHERE group_id = :gid AND status = 'ACTIVE' ORDER BY join_order"
            ),
            {"gid": group_id},
        ).fetchall()
        members = [(str(r[0]), str(r[1]), int(r[2])) for r in mem_rows]
        mem_lookup = {m[0]: (m[1], m[2]) for m in members}
        cart_rows = session.execute(
            text(
                "SELECT id, owner_member_id, menu_item_id, swiggy_item_id, name_snapshot, "
                "unit_price_paise, quantity, added_at FROM cart_items "
                "WHERE group_id = :gid ORDER BY added_at, id"
            ),
            {"gid": group_id},
        ).fetchall()
        entries = [
            CartEntryForMatch(
                cart_item_id=str(r[0]),
                owner_member_id=str(r[1]),
                owner_display_name=mem_lookup.get(str(r[1]), ("", 0))[0],
                join_order=mem_lookup.get(str(r[1]), ("", 999))[1],
                menu_item_id=str(r[2]) if r[2] is not None else None,
                swiggy_item_id=str(r[3]),
                name_snapshot=str(r[4]),
                unit_price_paise=int(r[5]),
                quantity=int(r[6]),
                added_at=str(r[7]),
            )
            for r in cart_rows
        ]
        return group_info, members, entries

    def _check_items_available(
        self,
        session: Session,
        requirements: list[ComboRequirement],
    ) -> bool:
        for req in requirements:
            row = session.execute(
                text("SELECT is_available FROM menu_items WHERE id = :id"),
                {"id": req.menu_item_id},
            ).fetchone()
            if row is None or int(row[0]) != 1:
                return False
        return True

    def get_group_combo_suggestions(self, group_id: str) -> dict[str, object]:
        now = self._wall_clock().astimezone(UTC)
        with read_session(self._session_factory) as session:
            group_info, _members, entries = self._load_group_cart_context(session, group_id)
            applied_row = session.execute(
                text("SELECT combo_id FROM group_applied_combos WHERE group_id = :gid"),
                {"gid": group_id},
            ).fetchone()
            applied_combo_id = str(applied_row[0]) if applied_row else None

            combo_ids = [
                str(r[0])
                for r in session.execute(
                    text(
                        "SELECT id FROM combos WHERE restaurant_id = :rid AND campus_id = :cid "
                        "AND status = 'ACTIVE' ORDER BY savings_paise DESC, id"
                    ),
                    {"rid": group_info["restaurant_id"], "cid": group_info["campus_id"]},
                ).fetchall()
            ]
            suggestions: list[dict[str, object]] = []
            for cid in combo_ids:
                combo = self._load_combo_dict_in_session(session, cid, now)
                if combo is None or combo["status"] != "ACTIVE":
                    continue
                reqs = [
                    ComboRequirement(
                        menu_item_id=it["menu_item_id"],
                        swiggy_item_id=it["swiggy_item_id"],
                        name=it["name"],
                        quantity=it["quantity"],
                        unit_price_snapshot_paise=it["unit_price_snapshot_paise"],
                    )
                    for it in combo["items"]
                ]
                all_avail = self._check_items_available(session, reqs)
                match = match_combo_to_cart(
                    reqs,
                    entries,
                    combo_price_paise=int(combo["combo_price_paise"]),
                    original_price_paise=int(combo["original_price_paise"]),
                    same_restaurant=True,
                    same_campus=True,
                    combo_is_active=True,
                    all_items_available=all_avail,
                )
                suggestions.append(
                    {
                        "combo": combo,
                        "match_status": match.match_status,
                        "can_apply": match.can_apply and applied_combo_id is None and group_info["status"] == "OPEN",
                        "already_applied": applied_combo_id == cid,
                        "matched_items": [asdict(m) for m in match.matched_items],
                        "missing_items": [asdict(m) for m in match.missing_items],
                        "unmatched_cart_item_ids": list(match.unmatched_cart_item_ids),
                        "matched_unit_count": match.matched_unit_count,
                        "required_unit_count": match.required_unit_count,
                        "eligible_food_paise": match.eligible_food_paise,
                        "estimated_discount_paise": match.estimated_discount_paise,
                    }
                )
            suggestions.sort(
                key=lambda s: (
                    {"EXACT": 0, "PARTIAL": 1, "NONE": 2}[s["match_status"]],
                    -int(s["estimated_discount_paise"]),
                    -int(s["matched_unit_count"]),
                    str(s["combo"]["id"]),
                )
            )
            return {
                "group_id": group_id,
                "group_status": group_info["status"],
                "applied_combo_id": applied_combo_id,
                "data_source": "SMART_COMBO_SIMULATION",
                "suggestions": suggestions,
            }

    def apply_combo_to_group(
        self,
        group_id: str,
        combo_id: str,
        member_id: str,
    ) -> dict[str, object]:
        now = self._wall_clock().astimezone(UTC)
        now_iso = _format_utc(now)
        with write_transaction(self._session_factory) as session:
            group_info, members, entries = self._load_group_cart_context(session, group_id)
            if group_info["status"] != "OPEN":
                raise GroupNotOpenError()

            existing = session.execute(
                text("SELECT combo_id FROM group_applied_combos WHERE group_id = :gid"),
                {"gid": group_id},
            ).fetchone()
            if existing is not None:
                raise ComboAlreadyAppliedError()

            combo = self._load_combo_dict_in_session(session, combo_id, now)
            if combo is None or combo["status"] != "ACTIVE":
                raise ComboNotApplicableError("Only ACTIVE, non-expired combos may be applied.")

            same_rest = combo["restaurant_id"] == group_info["restaurant_id"]
            same_campus = combo["campus_id"] == group_info["campus_id"]
            if not same_rest or not same_campus:
                raise ComboNotApplicableError("Combo does not match this group's restaurant and campus.")

            reqs = [
                ComboRequirement(
                    menu_item_id=it["menu_item_id"],
                    swiggy_item_id=it["swiggy_item_id"],
                    name=it["name"],
                    quantity=it["quantity"],
                    unit_price_snapshot_paise=it["unit_price_snapshot_paise"],
                )
                for it in combo["items"]
            ]
            all_avail = self._check_items_available(session, reqs)
            match = match_combo_to_cart(
                reqs,
                entries,
                combo_price_paise=int(combo["combo_price_paise"]),
                original_price_paise=int(combo["original_price_paise"]),
                same_restaurant=same_rest,
                same_campus=same_campus,
                combo_is_active=True,
                all_items_available=all_avail,
            )
            if not match.can_apply:
                raise ComboNotApplicableError(
                    "Group cart does not exactly match all required available combo items."
                )

            breakdown = allocate_combo_discount(
                combo_id=combo_id,
                combo_name=str(combo["name"]),
                original_price_paise=int(combo["original_price_paise"]),
                combo_price_paise=int(combo["combo_price_paise"]),
                requirements=reqs,
                active_members=members,
                cart_entries=entries,
                shared_charge_paise=int(group_info["shared_charge_paise"]),
                solo_fee_assumed_paise=int(group_info["solo_fee_assumed_paise"]),
            )
            session.execute(
                text(
                    "INSERT INTO group_applied_combos ("
                    "group_id, combo_id, applied_by_member_id, combo_name_snapshot, "
                    "original_price_paise, combo_price_paise, discount_paise, applied_at"
                    ") VALUES (:gid, :cid, :mid, :name, :orig, :cprice, :disc, :ts)"
                ),
                {
                    "gid": group_id,
                    "cid": combo_id,
                    "mid": member_id,
                    "name": combo["name"],
                    "orig": breakdown.eligible_food_paise,
                    "cprice": breakdown.eligible_food_paise - breakdown.applied_discount_paise,
                    "disc": breakdown.applied_discount_paise,
                    "ts": now_iso,
                },
            )
            return self._breakdown_to_dict(
                breakdown,
                group_id=group_id,
                group_status="OPEN",
                snapshot=False,
                applied_at=now_iso,
            )

    def remove_applied_combo(self, group_id: str) -> dict[str, object]:
        with write_transaction(self._session_factory) as session:
            group_info, _members, _entries = self._load_group_cart_context(session, group_id)
            if group_info["status"] != "OPEN":
                raise GroupNotOpenError()
            res = session.execute(
                text("DELETE FROM group_applied_combos WHERE group_id = :gid"),
                {"gid": group_id},
            )
            if res.rowcount == 0:
                raise NotFoundError("No combo is currently applied to this group.")
            return {"removed": True, "group_id": group_id}

    def get_group_combo_savings(self, group_id: str) -> dict[str, object]:
        now = self._wall_clock().astimezone(UTC)
        with read_session(self._session_factory) as session:
            group_info, members, entries = self._load_group_cart_context(session, group_id)
            if group_info["status"] == "CANCELLED":
                raise GroupNotOpenError()
            if group_info["status"] == "CLOSED":
                snap = session.execute(
                    text(
                        "SELECT id, combo_id, combo_name_snapshot, original_eligible_paise, "
                        "combo_discount_paise, final_food_subtotal_paise, shared_charge_paise, "
                        "final_group_total_paise, allocation_json, data_source, created_at "
                        "FROM group_combo_snapshots WHERE group_id = :gid"
                    ),
                    {"gid": group_id},
                ).fetchone()
                if snap is None:
                    return {
                        "group_id": group_id,
                        "group_status": "CLOSED",
                        "combo_applied": False,
                        "snapshot": True,
                        "data_source": "SMART_COMBO_SIMULATION",
                        "disclaimer": "No combo discount applied. Delivery savings remain illustrative only.",
                    }
                payload = json.loads(snap[8])
                payload["snapshot"] = True
                payload["group_status"] = "CLOSED"
                payload["snapshot_id"] = str(snap[0])
                payload["computed_at"] = str(snap[10])
                return payload

            applied = session.execute(
                text("SELECT combo_id, applied_at FROM group_applied_combos WHERE group_id = :gid"),
                {"gid": group_id},
            ).fetchone()
            if applied is None:
                return {
                    "group_id": group_id,
                    "group_status": "OPEN",
                    "combo_applied": False,
                    "snapshot": False,
                    "data_source": "SMART_COMBO_SIMULATION",
                    "disclaimer": "No combo applied yet. Delivery savings remain illustrative only.",
                }

            combo = self._load_combo_dict_in_session(session, str(applied[0]), now)
            if combo is None or combo["status"] != "ACTIVE":
                raise ComboNotApplicableError(
                    "Previously applied combo is no longer active. Remove it before proceeding."
                )
            reqs = [
                ComboRequirement(
                    menu_item_id=it["menu_item_id"],
                    swiggy_item_id=it["swiggy_item_id"],
                    name=it["name"],
                    quantity=it["quantity"],
                    unit_price_snapshot_paise=it["unit_price_snapshot_paise"],
                )
                for it in combo["items"]
            ]
            if not self._check_items_available(session, reqs):
                raise ComboNotApplicableError(
                    "One or more items in the applied combo are no longer available."
                )
            try:
                breakdown = allocate_combo_discount(
                    combo_id=str(combo["id"]),
                    combo_name=str(combo["name"]),
                    original_price_paise=int(combo["original_price_paise"]),
                    combo_price_paise=int(combo["combo_price_paise"]),
                    requirements=reqs,
                    active_members=members,
                    cart_entries=entries,
                    shared_charge_paise=int(group_info["shared_charge_paise"]),
                    solo_fee_assumed_paise=int(group_info["solo_fee_assumed_paise"]),
                )
            except ValueError:
                raise ComboNotApplicableError(
                    "Group cart no longer matches the applied combo. Update cart or remove combo."
                ) from None

            return self._breakdown_to_dict(
                breakdown,
                group_id=group_id,
                group_status="OPEN",
                snapshot=False,
                applied_at=str(applied[1]),
            )

    def persist_snapshot_if_applied_in_session(
        self,
        session: Session,
        group_id: str,
        bill_split_id: str,
        now: datetime,
    ) -> str | None:
        """Called inside finalize_group()'s BEGIN IMMEDIATE tx to revalidate & snapshot."""
        has_table = session.execute(
            text(
                "SELECT 1 FROM sqlite_master "
                "WHERE type='table' AND name='group_applied_combos'"
            )
        ).scalar_one_or_none()
        if has_table is None:
            return None

        applied = session.execute(
            text("SELECT combo_id, applied_at FROM group_applied_combos WHERE group_id = :gid"),
            {"gid": group_id},
        ).fetchone()
        if applied is None:
            return None

        group_info, members, entries = self._load_group_cart_context(session, group_id)
        combo = self._load_combo_dict_in_session(session, str(applied[0]), now)
        if combo is None or combo["status"] != "ACTIVE":
            raise ComboNotApplicableError(
                "Applied combo is no longer active or has expired. Remove it before finalizing."
            )
        if combo["restaurant_id"] != group_info["restaurant_id"] or combo["campus_id"] != group_info["campus_id"]:
            raise ComboNotApplicableError("Applied combo does not match group restaurant/campus.")

        reqs = [
            ComboRequirement(
                menu_item_id=it["menu_item_id"],
                swiggy_item_id=it["swiggy_item_id"],
                name=it["name"],
                quantity=it["quantity"],
                unit_price_snapshot_paise=it["unit_price_snapshot_paise"],
            )
            for it in combo["items"]
        ]
        if not self._check_items_available(session, reqs):
            raise ComboNotApplicableError(
                "Applied combo contains unavailable items. Remove it before finalizing."
            )
        try:
            breakdown = allocate_combo_discount(
                combo_id=str(combo["id"]),
                combo_name=str(combo["name"]),
                original_price_paise=int(combo["original_price_paise"]),
                combo_price_paise=int(combo["combo_price_paise"]),
                requirements=reqs,
                active_members=members,
                cart_entries=entries,
                shared_charge_paise=int(group_info["shared_charge_paise"]),
                solo_fee_assumed_paise=int(group_info["solo_fee_assumed_paise"]),
            )
        except ValueError:
            raise ComboNotApplicableError(
                "Group cart no longer satisfies the applied combo. Remove it before finalizing."
            ) from None

        now_iso = _format_utc(now)
        payload = self._breakdown_to_dict(
            breakdown,
            group_id=group_id,
            group_status="CLOSED",
            snapshot=True,
            applied_at=str(applied[1]),
        )
        snap_id = f"gcs_{uuid.uuid4().hex}"
        session.execute(
            text(
                "INSERT INTO group_combo_snapshots ("
                "id, group_id, bill_split_id, combo_id, combo_name_snapshot, "
                "original_eligible_paise, combo_discount_paise, final_food_subtotal_paise, "
                "shared_charge_paise, final_group_total_paise, allocation_json, "
                "data_source, created_at"
                ") VALUES ("
                ":id, :gid, :bsid, :cid, :name, :orig, :disc, :food_after, "
                ":shared, :final_total, :alloc_json, 'SMART_COMBO_SIMULATION', :ts"
                ")"
            ),
            {
                "id": snap_id,
                "gid": group_id,
                "bsid": bill_split_id,
                "cid": breakdown.combo_id,
                "name": breakdown.combo_name,
                "orig": breakdown.eligible_food_paise,
                "disc": breakdown.applied_discount_paise,
                "food_after": breakdown.food_subtotal_after_discount_paise,
                "shared": breakdown.shared_charge_paise,
                "final_total": breakdown.final_group_total_paise,
                "alloc_json": json.dumps(payload),
                "ts": now_iso,
            },
        )
        return snap_id

    def record_simulated_completion(self, group_id: str, *, meal_period: str = "dinner") -> dict[str, object]:
        """Record a clearly simulated completion event from a CLOSED group (never a live Swiggy order)."""
        if meal_period not in ("breakfast", "lunch", "snacks", "dinner", "late_night"):
            raise ValidationFailedError("Invalid meal_period.")
        now_iso = _format_utc(self._wall_clock().astimezone(UTC))
        basket_id = f"simcmp_{group_id}"

        with write_transaction(self._session_factory) as session:
            grp = session.execute(
                text(
                    "SELECT id, restaurant_id, campus_id, status FROM food_groups WHERE id = :gid"
                ),
                {"gid": group_id},
            ).fetchone()
            if grp is None:
                raise NotFoundError("Group not found.")
            if str(grp[3]) != "CLOSED":
                raise GroupNotOpenError("Only CLOSED groups can record a simulated completion.")

            existing = session.execute(
                text(
                    "SELECT is_combo_driven, total_paise FROM order_baskets WHERE id = :id"
                ),
                {"id": basket_id},
            ).fetchone()
            if existing is not None:
                return {
                    "basket_id": basket_id,
                    "already_recorded": True,
                    "data_source": "simulated_group_completion",
                    "is_combo_driven": int(existing[0]) == 1,
                    "total_paise": int(existing[1]),
                    "disclaimer": SIMULATED_COMPLETION_DISCLAIMER,
                }

            active_members = session.execute(
                text("SELECT COUNT(id) FROM group_members WHERE group_id = :gid AND status = 'ACTIVE'"),
                {"gid": group_id},
            ).scalar_one()
            snap_row = session.execute(
                text(
                    "SELECT final_food_subtotal_paise FROM group_combo_snapshots "
                    "WHERE group_id = :gid"
                ),
                {"gid": group_id},
            ).fetchone()
            cart_rows = session.execute(
                text(
                    "SELECT menu_item_id, swiggy_item_id, SUM(quantity), SUM(quantity * unit_price_paise) "
                    "FROM cart_items WHERE group_id = :gid AND menu_item_id IS NOT NULL "
                    "GROUP BY menu_item_id, swiggy_item_id"
                ),
                {"gid": group_id},
            ).fetchall()
            pre_combo_total_paise = sum(int(r[3]) for r in cart_rows)
            total_paise = int(snap_row[0]) if snap_row is not None else pre_combo_total_paise
            is_combo_driven = snap_row is not None

            session.execute(
                text(
                    "INSERT INTO order_baskets ("
                    "id, restaurant_id, campus_id, group_size, meal_period, status, "
                    "is_combo_driven, data_source, ordered_at, total_paise, external_ref"
                    ") VALUES ("
                    ":id, :rid, :cid, :gs, :meal, 'COMPLETED', :is_combo, "
                    "'simulated_group_completion', :ts, :total, :ext"
                    ")"
                ),
                {
                    "id": basket_id,
                    "rid": str(grp[1]),
                    "cid": str(grp[2]),
                    "gs": max(1, int(active_members)),
                    "meal": meal_period,
                    "is_combo": 1 if is_combo_driven else 0,
                    "ts": now_iso,
                    "total": total_paise,
                    "ext": group_id,
                },
            )
            for r in cart_rows:
                qty = int(r[2])
                unit_price_paise = int(r[3]) // qty if qty > 0 else 0
                session.execute(
                    text(
                        "INSERT INTO order_basket_items ("
                        "id, basket_id, menu_item_id, swiggy_item_id, quantity, unit_price_paise"
                        ") VALUES (:id, :bid, :mid, :sid, :qty, :price)"
                    ),
                    {
                        "id": f"obi_{uuid.uuid4().hex}",
                        "bid": basket_id,
                        "mid": str(r[0]),
                        "sid": str(r[1]),
                        "qty": qty,
                        "price": unit_price_paise,
                    },
                )
        return {
            "basket_id": basket_id,
            "already_recorded": False,
            "data_source": "simulated_group_completion",
            "is_combo_driven": is_combo_driven,
            "total_paise": total_paise,
            "disclaimer": SIMULATED_COMPLETION_DISCLAIMER,
        }

    def _breakdown_to_dict(
        self,
        breakdown: ComboSavingsBreakdown,
        *,
        group_id: str,
        group_status: str,
        snapshot: bool,
        applied_at: str,
    ) -> dict[str, object]:
        return {
            "group_id": group_id,
            "group_status": group_status,
            "combo_applied": True,
            "snapshot": snapshot,
            "applied_at": applied_at,
            "currency": breakdown.currency,
            "combo_id": breakdown.combo_id,
            "combo_name": breakdown.combo_name,
            "combo_original_price_paise": breakdown.combo_original_price_paise,
            "combo_price_paise": breakdown.combo_price_paise,
            "configured_discount_paise": breakdown.configured_discount_paise,
            "eligible_food_paise": breakdown.eligible_food_paise,
            "applied_discount_paise": breakdown.applied_discount_paise,
            "food_subtotal_before_discount_paise": breakdown.food_subtotal_before_discount_paise,
            "food_subtotal_after_discount_paise": breakdown.food_subtotal_after_discount_paise,
            "shared_charge_paise": breakdown.shared_charge_paise,
            "shared_charge_source": "simulated",
            "solo_fee_assumed_paise": breakdown.solo_fee_assumed_paise,
            "solo_fee_source": "assumption",
            "final_group_total_paise": breakdown.final_group_total_paise,
            "total_solo_baseline_paise": breakdown.total_solo_baseline_paise,
            "total_estimated_savings_paise": breakdown.total_estimated_savings_paise,
            "discount_remainder_paise": breakdown.discount_remainder_paise,
            "tie_break_rule": breakdown.tie_break_rule,
            "data_source": "SMART_COMBO_SIMULATION",
            "actual_delivery_savings_status": "not_available",
            "approval_label": DEMO_APPROVAL_LABEL,
            "disclaimer": (
                "Combo food discount is simulated under BiteSync demo approval. "
                "Delivery charges and delivery savings are simulated/assumed; not a live Swiggy order."
            ),
            "members": [asdict(m) for m in breakdown.members],
        }
