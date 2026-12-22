# BiteSync Stage 8A — Frontend Integration Handoff (for Yuvashri)

**Target Backend Contract:** **v0.7.0** (frozen — [SMART_COMBO_API_CONTRACT.md](file:///D:/BiteSync/docs/SMART_COMBO_API_CONTRACT.md))  
**Full Operation Mapping:** [STAGE_8A_INTEGRATION_MAPPING.md](file:///D:/BiteSync/docs/STAGE_8A_INTEGRATION_MAPPING.md)  
**Test Plan:** [STAGE_8A_INTEGRATION_TEST_PLAN.md](file:///D:/BiteSync/docs/STAGE_8A_INTEGRATION_TEST_PLAN.md)

> This handoff lets you connect `frontend/src/combos/` and `frontend/src/services/` directly to the verified **v0.7.0** FastAPI backend **without guessing** endpoints, headers, schemas, or billing behavior. Do **not** implement `version` / `expected_version` / `cart_version` / `quote_id` / `idempotency_key` — v0.7.0 uses `extra="forbid"` and rejects unknown fields with `422`.

---

## 1. Local Environment & Backend Startup

### Backend (Tamilvanan / local integration)
```powershell
Set-Location D:\BiteSync\backend
.\.venv\Scripts\python.exe -m app.cli --check-config
.\.venv\Scripts\python.exe -m app.cli --seed
# Required only when testing Partner Dashboard endpoints (min 16 chars, never commit):
$env:BITESYNC_PARTNER_API_KEY="replace-with-local-dev-key-16plus"
.\.venv\Scripts\python.exe -m app.server
```
- **Backend URL:** `http://127.0.0.1:8000` (exact `127.0.0.1`; never `localhost`)
- **OpenAPI Swagger:** `http://127.0.0.1:8000/docs` (`41/41` typed response schemas)
- **CORS Allowed Origin:** `BITESYNC_FRONTEND_ORIGIN` (default `http://127.0.0.1:5173`), `allow_credentials=False`, methods `GET, POST, PATCH, DELETE, OPTIONS`, headers `Content-Type, X-Demo-Token, X-Member-Token, X-Partner-Key`.
- **Single-worker SQLite:** Always run 1 worker. Smart Combo tables are created automatically on `app.server` startup (`init_combo_db`). To pre-populate 1,600 synthetic baskets for FP-Growth demos on a separate DB, run `scripts\run_smart_combo_demo.py --db-path <path-outside-backend-data>`.

### Frontend (`frontend/.env` — do NOT commit)
```env
VITE_API_BASE_URL=http://127.0.0.1:8000
VITE_USE_MOCK=false
```
*(Your existing `api.js` already rewrites `://localhost` → `://127.0.0.1`! For Partner View demos, prompt the user to paste the local `X-Partner-Key` into React memory/sessionStorage only — **never** embed a real key in source code or `VITE_*` committed files.)*

---

## 2. Authentication Setup & Important Traps

| Endpoint Group | Header Required | Critical Rule |
|---|---|---|
| `/api/health`, `/api/demo-session`, `/api/groups`, `/api/groups/join` | None | Public demo bootstrap |
| `/api/campuses`, `/api/restaurants/*` | `X-Demo-Token` | Created via `POST /api/demo-session`; per-session rate limit |
| `/api/combos`, `/api/combos/{combo_id}`, `/api/integrations/swiggy/*` | `X-Demo-Token` **or** `X-Partner-Key` | Demo tokens see **`ACTIVE` non-expired combos only**. **Never** send a wrong/stale `X-Partner-Key` alongside `X-Demo-Token` — the backend strictly returns `401` (no fallback). |
| `/api/combos/analyze`, `/recommendations*`, `/patterns`, `POST /combos`, `/submit-review`, `/approve`, `/reject`, `/price`, `/name`, `/activate`, `/pause`, `/api/analytics/*` | `X-Partner-Key` | Returns `503 PARTNER_AUTH_NOT_CONFIGURED` if server env var unset; `401` if missing, invalid, or duplicated. |
| `/api/groups/{group_id}*` (incl. `combo-suggestions`, `apply-combo`, `combo-savings`, `finalize`, `record-simulated-completion`) | `X-Member-Token` | Group-scoped; `finalize` and `record-simulated-completion` require owner token (`403` otherwise). |

### Two Critical Bugs to Avoid in `backend.js` / `api.js`
1. **Preserve BOTH item IDs in `backend.js` `menu()`:**
   - Currently `menu()` overwrites `id: i.swiggy_item_id`, dropping `i.id` (e.g. `item_sim_0101`).
   - Keep `menuItemId: i.id` **and** `swiggyItemId: i.swiggy_item_id`:
     - `POST /api/groups/{id}/items` expects **`swiggy_item_id`** (e.g. `"sim_item_0101"`).
     - `POST /api/combos` (manual combo) expects **`menu_item_id`** (e.g. `"item_sim_0101"`).
2. **Use a separate header helper for Partner calls:**
   - Your `apiClient` interceptor automatically attaches `X-Member-Token` or `X-Demo-Token`. Partner routes should explicitly pass `X-Partner-Key` via a clean partner axios instance (so demo/member headers never interfere).

---

## 3. Recommended Field Transformation Helpers (`src/combos/mappers.js`)

```js
const MEAL_FROM_API = {
  breakfast: "Breakfast",
  lunch: "Lunch",
  snacks: "Evening snacks",
  dinner: "Dinner",
  late_night: "Late night",
  all: "All day",
};
const MEAL_TO_API = {
  Breakfast: "breakfast",
  Lunch: "lunch",
  "Evening snacks": "snacks",
  Dinner: "dinner",
  "Late night": "late_night",
  "All day": "all",
};
const STATUS_FROM_API = {
  RECOMMENDED: "Recommended",
  PENDING_REVIEW: "Pending Review",
  APPROVED: "Approved",
  ACTIVE: "Active",
  PAUSED: "Paused",
  REJECTED: "Rejected",
  EXPIRED: "Expired",
};

export function fromBackendCombo(c) {
  return {
    id: c.id,
    campus: c.campus_id,
    rid: c.restaurant_id,
    name: c.name,
    description: c.description,
    explanation: c.explanation,
    status: STATUS_FROM_API[c.status] ?? c.status,
    size: c.recommended_group_size,
    meal: MEAL_FROM_API[c.meal_period] ?? c.meal_period,
    originalPaise: c.original_price_paise,
    price: c.combo_price_paise,
    savingPaise: c.savings_paise,
    support: c.support,
    confidence: c.confidence,
    lift: c.lift,
    frequency: c.frequency,
    eligibleBaskets: c.eligible_baskets,
    dataSource: c.data_source,
    approvalSource: c.approval_source,
    approvalLabel: c.approval_label,
    expiresAt: c.expires_at,
    parts: (c.items || []).map((it) => ({
      id: it.swiggy_item_id,
      menuItemId: it.menu_item_id,
      name: it.name,
      quantity: it.quantity,
      unitPricePaise: it.unit_price_snapshot_paise,
      portion: "standard",
      variant: "standard",
    })),
  };
}
```

---

## 4. Exact Request & Response Examples (v0.7.0 Actual Shapes)

### Trigger FP-Growth Analysis (`POST /api/combos/analyze`, `X-Partner-Key`)
Request:
```json
{ "restaurant_id": "rest_sim_01" }
```
Response (`201 Created`):
```json
{
  "run_id": "run_cdfd4db06d23412ca1a4e4f7d49413b9",
  "restaurant_id": "rest_sim_01",
  "data_source": "synthetic_demo",
  "status": "COMPLETED",
  "eligible_basket_count": 368,
  "frequent_itemset_count": 10,
  "rule_count": 7,
  "recommendation_count": 4,
  "created_recommendation_ids": ["cmb_..."],
  "note": "Analyzed 368 eligible baskets via mlxtend FP-Growth (10 itemsets, 7 rules).",
  "created_at": "2026-12-21T20:14:08Z"
}
```

### Apply Combo (`POST /api/groups/{group_id}/apply-combo`, `X-Member-Token`)
Request:
```json
{ "combo_id": "cmb_..." }
```
Response (`200 OK` — same schema as `GET /api/groups/{group_id}/combo-savings` when `combo_applied: true`):
```json
{
  "group_id": "grp_...",
  "group_status": "OPEN",
  "combo_applied": true,
  "snapshot": false,
  "applied_at": "2026-12-21T20:14:10Z",
  "currency": "INR",
  "combo_id": "cmb_...",
  "combo_name": "Locked Price Duo",
  "combo_original_price_paise": 24800,
  "combo_price_paise": 19000,
  "configured_discount_paise": 5800,
  "eligible_food_paise": 24800,
  "applied_discount_paise": 5800,
  "food_subtotal_before_discount_paise": 24800,
  "food_subtotal_after_discount_paise": 19000,
  "shared_charge_paise": 3000,
  "shared_charge_source": "simulated",
  "solo_fee_assumed_paise": 3000,
  "solo_fee_source": "assumption",
  "final_group_total_paise": 22000,
  "total_solo_baseline_paise": 27800,
  "total_estimated_savings_paise": 5800,
  "discount_remainder_paise": 0,
  "tie_break_rule": "largest_remainder_then_earliest_join_order",
  "data_source": "SMART_COMBO_SIMULATION",
  "actual_delivery_savings_status": "not_available",
  "approval_label": "BiteSync demonstration approval (not official Swiggy restaurant approval)",
  "disclaimer": "Combo food discount is simulated under BiteSync demo approval. Delivery charges and delivery savings are simulated/assumed; not a live Swiggy order.",
  "members": [
    {
      "member_id": "mem_...",
      "display_name": "Host",
      "join_order": 1,
      "counted": true,
      "reason": null,
      "food_subtotal_paise": 24800,
      "eligible_food_paise": 24800,
      "unrelated_food_paise": 0,
      "combo_discount_paise": 5800,
      "discount_remainder_applied": 0,
      "discounted_food_subtotal_paise": 19000,
      "allocated_shared_charge_paise": 3000,
      "final_payable_paise": 22000,
      "solo_baseline_paise": 27800,
      "estimated_total_savings_paise": 5800
    }
  ]
}
```

### Simulated Completion (`POST /api/groups/{group_id}/record-simulated-completion`, Owner `X-Member-Token`)
Request: `{ "meal_period": "dinner" }`  
Response (`201` first call / `200` idempotent repeat — identical schema):
```json
{
  "basket_id": "simcmp_grp_...",
  "already_recorded": false,
  "data_source": "simulated_group_completion",
  "is_combo_driven": true,
  "total_paise": 19000,
  "disclaimer": "Simulated completion event only; not a real Swiggy order or delivery."
}
```

### Swiggy Coupons (`GET /api/integrations/swiggy/coupons?restaurant_id=rest_sim_01`)
Response (`200 OK` when unconfigured/offline — **never** fabricate coupons):
```json
{
  "data_source": "UNAVAILABLE",
  "status": "unavailable",
  "coupons": [],
  "reason": "Live Swiggy coupon lookup requires configured backend OAuth credentials and an authenticated addressId. BiteSync never fabricates Swiggy coupons.",
  "note": null
}
```

---

## 5. Mandatory Billing Display Rules

1. Keep your existing `refresh()` cross-check between `GET /api/groups/{id}` and `GET /api/groups/{id}/split` (both are **pre-combo**).
2. Additionally call `GET /api/groups/{id}/combo-savings`.
3. **If `combo_applied === true`:** display `food_subtotal_after_discount_paise`, `applied_discount_paise`, `final_group_total_paise`, and per-member `final_payable_paise` from `/combo-savings`.
4. **If `combo_applied === false`:** display baseline `/split` totals as before.
5. **After `POST /api/groups/{id}/finalize`:** re-fetch `GET /api/groups/{id}/combo-savings` (`snapshot: true`). **Do NOT display `finalize.split.group_total_paise` as the final payable total when a combo was applied.**

---

## 6. Error Handling Requirements

All non-2xx responses use `{ "error": { "code": "...", "message": "..." } }`:
- `401 UNAUTHORIZED` → clear/re-prompt token or partner key.
- `403 FORBIDDEN` → show owner-only or group-scope error.
- `404 NOT_FOUND` → combo hidden/expired/deleted for students, or unknown ID.
- `409 INVALID_STATE_TRANSITION` → invalid status move **or** editing price while applied to an `OPEN` group; re-fetch combo & tell partner to remove from open groups first.
- `409 COMBO_ALREADY_APPLIED` → show Undo button before applying another combo.
- `409 COMBO_NOT_APPLICABLE` → combo paused/expired/item unavailable/cart no longer matches; re-fetch suggestions.
- `422 VALIDATION_ERROR` → invalid payload (including bad/past `expires_at`, extra fields, price >= original).
- `429 RATE_LIMITED` → honor `Retry-After` header.
- `503 PARTNER_AUTH_NOT_CONFIGURED` → show banner that `BITESYNC_PARTNER_API_KEY` is unset on backend.

---

## 7. Known v0.7.0 Limitations & Features to Keep Mock-Only

- **Keep mock-only / client-side:** `Reset Demo Data`, business `scenario()` calculator, raw individual completed-order history table (partner API returns aggregates only for privacy), member `ready` toggles, equal-split UI mode, and simulated post-order delivery timeline.
- **Filter client-side:** `veg_only`, `budget`, `diners`, `meal`, text search `q`, and sorting on `/api/combos`.
- **Terminal states:** Remove `Rejected → Pending Review` button when connected to FastAPI (`REJECTED` and `EXPIRED` are terminal).
- **Honest disclaimers required in UI:** Label backend combos as `SMART_COMBO_SIMULATION` (`bitesync_demo_partner` — not official Swiggy approval), delivery savings as simulated/assumed (₹30), analytics as simulated, and Swiggy MCP status as **`backend_connected: false` / `SIMULATED_CATALOG`**. Live ordering, payments, cart sync, and tracking are **not implemented**.
