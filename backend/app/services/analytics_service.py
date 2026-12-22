"""Simulated Smart Combo & campus analytics service (Asia/Kolkata reporting dates).

Clearly labels all metrics as simulated/demo analytics. Handles empty datasets
without fabricating real-world metrics. All money is integer paise.
"""

from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from app.core.errors import ValidationFailedError
from app.db.session import read_session

IST = ZoneInfo("Asia/Kolkata")
PERIOD_DAYS: dict[str, int] = {"today": 1, "7d": 7, "30d": 30}


def _default_wall_clock() -> datetime:
    return datetime.now(UTC)


def _parse_utc(value: str | None) -> datetime | None:
    if not value:
        return None
    normalized = value[:-1] + "+00:00" if value.endswith(("Z", "z")) else value
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _effective_combo_status(status: str, expires_at: str | None, now: datetime) -> str:
    if status in ("RECOMMENDED", "PENDING_REVIEW", "APPROVED", "ACTIVE", "PAUSED"):
        exp = _parse_utc(expires_at)
        if exp is not None and exp <= now:
            return "EXPIRED"
    return status


def _window_start_utc_iso(period: str, now_utc: datetime) -> str:
    if period not in PERIOD_DAYS:
        raise ValidationFailedError("period must be one of: today, 7d, 30d.")
    now_ist = now_utc.astimezone(IST)
    start_ist = now_ist.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(
        days=PERIOD_DAYS[period] - 1
    )
    return start_ist.astimezone(UTC).isoformat().replace("+00:00", "Z")


class AnalyticsService:
    """Computes read-only simulated analytics using Asia/Kolkata day boundaries."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        *,
        wall_clock: Callable[[], datetime] = _default_wall_clock,
    ) -> None:
        self._session_factory = session_factory
        self._wall_clock = wall_clock

    def get_overview(self, period: str = "30d") -> dict[str, object]:
        now = self._wall_clock().astimezone(UTC)
        start_iso = _window_start_utc_iso(period, now)
        with read_session(self._session_factory) as session:
            basket_rows = session.execute(
                text(
                    "SELECT status, is_combo_driven, total_paise, group_size, meal_period "
                    "FROM order_baskets WHERE ordered_at >= :start"
                ),
                {"start": start_iso},
            ).fetchall()
            freq_itemsets = session.execute(
                text("SELECT COUNT(id) FROM combo_patterns WHERE pattern_type = 'ITEMSET'")
            ).scalar_one()
            rules_count = session.execute(
                text("SELECT COUNT(id) FROM combo_patterns WHERE pattern_type = 'RULE'")
            ).scalar_one()
            status_rows = session.execute(
                text("SELECT status, expires_at FROM combos")
            ).fetchall()
            usage_rows = session.execute(
                text(
                    "SELECT combo_discount_paise FROM group_combo_snapshots "
                    "WHERE created_at >= :start"
                ),
                {"start": start_iso},
            ).fetchall()

        status_counts: Counter[str] = Counter(
            _effective_combo_status(str(r[0]), r[1], now) for r in status_rows
        )
        completed = [r for r in basket_rows if str(r[0]) == "COMPLETED"]
        analysed_count = sum(1 for r in completed if int(r[1]) == 0)
        combo_driven_baskets = sum(1 for r in completed if int(r[1]) == 1)
        avg_basket_paise = (
            sum(int(r[2]) for r in completed) // len(completed) if completed else 0
        )
        usage_count = len(usage_rows)
        estimated_savings_paise = sum(int(r[0]) for r in usage_rows)
        adoption_rate = (
            round(combo_driven_baskets / len(completed), 4) if completed else 0.0
        )
        return {
            "period": period,
            "timezone": "Asia/Kolkata",
            "window_start_utc": start_iso,
            "data_source": "SMART_COMBO_SIMULATION",
            "disclaimer": "Simulated analytics computed from demo/synthetic records only.",
            "analysed_baskets": analysed_count,
            "completed_baskets": len(completed),
            "total_baskets_in_window": len(basket_rows),
            "frequent_itemsets": int(freq_itemsets),
            "association_rules": int(rules_count),
            "recommendations": status_counts.get("RECOMMENDED", 0),
            "pending_combos": status_counts.get("PENDING_REVIEW", 0),
            "approved_combos": status_counts.get("APPROVED", 0),
            "active_combos": status_counts.get("ACTIVE", 0),
            "paused_combos": status_counts.get("PAUSED", 0),
            "rejected_combos": status_counts.get("REJECTED", 0),
            "expired_combos": status_counts.get("EXPIRED", 0),
            "combo_usage_count": usage_count,
            "estimated_savings_paise": estimated_savings_paise,
            "average_basket_value_paise": avg_basket_paise,
            "adoption_rate": adoption_rate,
        }

    def get_meal_periods(self, period: str = "30d") -> dict[str, object]:
        now = self._wall_clock().astimezone(UTC)
        start_iso = _window_start_utc_iso(period, now)
        with read_session(self._session_factory) as session:
            rows = session.execute(
                text(
                    "SELECT meal_period, COUNT(id), SUM(total_paise) FROM order_baskets "
                    "WHERE status = 'COMPLETED' AND ordered_at >= :start "
                    "GROUP BY meal_period ORDER BY meal_period"
                ),
                {"start": start_iso},
            ).fetchall()
        return {
            "period": period,
            "timezone": "Asia/Kolkata",
            "window_start_utc": start_iso,
            "data_source": "SMART_COMBO_SIMULATION",
            "buckets": [
                {
                    "meal_period": str(r[0]),
                    "basket_count": int(r[1]),
                    "total_value_paise": int(r[2] or 0),
                }
                for r in rows
            ],
        }

    def get_group_sizes(self, period: str = "30d") -> dict[str, object]:
        now = self._wall_clock().astimezone(UTC)
        start_iso = _window_start_utc_iso(period, now)
        with read_session(self._session_factory) as session:
            rows = session.execute(
                text(
                    "SELECT group_size FROM order_baskets "
                    "WHERE status = 'COMPLETED' AND ordered_at >= :start"
                ),
                {"start": start_iso},
            ).fetchall()
        counts = Counter(int(r[0]) for r in rows)
        return {
            "period": period,
            "timezone": "Asia/Kolkata",
            "window_start_utc": start_iso,
            "data_source": "SMART_COMBO_SIMULATION",
            "distribution": [
                {"group_size": gs, "basket_count": cnt}
                for gs, cnt in sorted(counts.items())
            ],
        }

    def get_restaurants(self, period: str = "30d") -> dict[str, object]:
        now = self._wall_clock().astimezone(UTC)
        start_iso = _window_start_utc_iso(period, now)
        with read_session(self._session_factory) as session:
            rest_rows = session.execute(
                text("SELECT id, name FROM restaurants ORDER BY id")
            ).fetchall()
            basket_rows = session.execute(
                text(
                    "SELECT restaurant_id, COUNT(id), SUM(total_paise), "
                    "SUM(CASE WHEN is_combo_driven = 1 THEN 1 ELSE 0 END) "
                    "FROM order_baskets WHERE status = 'COMPLETED' AND ordered_at >= :start "
                    "GROUP BY restaurant_id"
                ),
                {"start": start_iso},
            ).fetchall()
            combo_rows = session.execute(
                text("SELECT restaurant_id, status, expires_at FROM combos")
            ).fetchall()
            snap_rows = session.execute(
                text(
                    "SELECT c.restaurant_id, COUNT(s.id), SUM(s.combo_discount_paise) "
                    "FROM group_combo_snapshots s JOIN combos c ON c.id = s.combo_id "
                    "WHERE s.created_at >= :start GROUP BY c.restaurant_id"
                ),
                {"start": start_iso},
            ).fetchall()

        b_map = {str(r[0]): (int(r[1]), int(r[2] or 0), int(r[3] or 0)) for r in basket_rows}
        c_active: Counter[str] = Counter()
        c_total: Counter[str] = Counter()
        for rid_raw, st_raw, exp_raw in combo_rows:
            rid_str = str(rid_raw)
            c_total[rid_str] += 1
            if _effective_combo_status(str(st_raw), exp_raw, now) == "ACTIVE":
                c_active[rid_str] += 1
        c_map = {rid: (c_active[rid], c_total[rid]) for rid in c_total}
        s_map = {str(r[0]): (int(r[1] or 0), int(r[2] or 0)) for r in snap_rows}

        return {
            "period": period,
            "timezone": "Asia/Kolkata",
            "window_start_utc": start_iso,
            "data_source": "SMART_COMBO_SIMULATION",
            "restaurants": [
                {
                    "restaurant_id": str(rid),
                    "name": str(name),
                    "completed_baskets": b_map.get(str(rid), (0, 0, 0))[0],
                    "average_basket_value_paise": (
                        b_map[str(rid)][1] // b_map[str(rid)][0]
                        if str(rid) in b_map and b_map[str(rid)][0] > 0
                        else 0
                    ),
                    "combo_driven_baskets": b_map.get(str(rid), (0, 0, 0))[2],
                    "active_combos": c_map.get(str(rid), (0, 0))[0],
                    "total_combos": c_map.get(str(rid), (0, 0))[1],
                    "combo_usage_count": s_map.get(str(rid), (0, 0))[0],
                    "estimated_savings_paise": s_map.get(str(rid), (0, 0))[1],
                }
                for rid, name in rest_rows
            ],
        }
