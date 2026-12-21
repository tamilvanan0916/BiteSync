# BiteSync Smart Combo Intelligence — Backend Progress Report (Stage 7G)

**Date:** 2026-12-22  
**Branch:** `feature/smart-combo-backend` (from `9e0825c576d7e7199f8e609f215100cc4cc80748`)  
**API Version:** `0.7.0` (`41/41` typed OpenAPI operations)  
**Git Status:** Uncommitted working tree (no commit, push, or merge performed)

---

## 1. Executive Summary

All Stage 7G release-blocking, high-priority, medium-priority, and safe low-priority defects identified in the independent Stage 7 Final Audit have been fixed, tested, and verified. The named remote frontend branches (`origin/frontend-yuvashri` and `origin/integration-yuvashri`) were fetched read-only and inspected, producing a complete field-by-field compatibility matrix in [SMART_COMBO_API_CONTRACT.md](file:///D:/BiteSync/docs/SMART_COMBO_API_CONTRACT.md#7-frontend-compatibility-matrix-originintegration-yuvashri-vs-backend-v070).

- **Full regression suite:** **`252 passed, 1 warning`** in `44.81s` (`231` original + `15` Smart Combo + `6` Stage 7G regression tests).
- **Targeted Smart Combo & Stage 7G suite:** **`21 passed, 1 warning`** in `25.01s`.
- **20-step E2E demo:** **`20/20` passed** on an isolated temp DB outside `backend/data/`.
- **OpenAPI coverage:** **`41/41`** operations expose strict Pydantic v2 `response_model` schemas (`$ref` or `anyOf` union; zero untyped `object` responses).
- **Hygiene & safety:** `git diff --check` exit `0`, `backend/run.py` diff length `0`, `backend/data/` absent (`False`), all 8 `backend/app/**/__init__.py` files `0` bytes, and all 4 protected `.db` artefacts match exact baseline size, UTC mtime, and SHA-256.

---

## 2. Stage 7G Fixes Applied

### High Priority
1. **Invalid `expires_at` validation (`POST /api/combos`):** Added strict ISO-8601 date-time validator (`_parse_iso_timestamp_to_utc_z`) in [schemas/combos.py](file:///D:/BiteSync/backend/app/schemas/combos.py) plus defense-in-depth `try/except ValueError` in [combo_service.py](file:///D:/BiteSync/backend/app/services/combo_service.py). Invalid strings, empty/whitespace values, invalid calendar dates, date-only strings, and past timestamps all return `422 VALIDATION_ERROR`; aware offsets normalize to UTC `Z`; naive values are treated consistently as UTC `Z`.
2. **Typed Pydantic `response_model`s on all 27 new routes:** Added strict `extra="forbid"` response DTOs across [combos.py](file:///D:/BiteSync/backend/app/api/routes/combos.py), [analytics.py](file:///D:/BiteSync/backend/app/api/routes/analytics.py), and [swiggy.py](file:///D:/BiteSync/backend/app/api/routes/swiggy.py). All JSON field names, integer-paise fields, nullability, and status codes preserved; zero legacy v0.6.0 response contracts modified.
3. **Explicit post-combo billing contract warning:** Added dedicated warning section and frontend workflow in [SMART_COMBO_API_CONTRACT.md](file:///D:/BiteSync/docs/SMART_COMBO_API_CONTRACT.md) clearly distinguishing pre-combo (`/split`, `/savings`, `/finalize.split`) from authoritative post-combo (`/combo-savings`) totals, backed by regression test assertions.

### Medium Priority
1. **Expired combo analytics:** [analytics_service.py](file:///D:/BiteSync/backend/app/services/analytics_service.py) now calculates effective status from `expires_at` in UTC for both `get_overview()` and `get_restaurants()` without mutating historical DB rows (`ACTIVE` past expiry → `expired_combos`; `PAUSED` future → `paused_combos`; `REJECTED` stays `rejected_combos`).
2. **Per-demo-session rate limiting:** Updated `require_demo_or_partner()` in [deps.py](file:///D:/BiteSync/backend/app/api/deps.py) to return `(role, actor_key)` where `actor_key` is the demo session's SHA-256 `token_hash` (never raw tokens). Applied across `combos.py` and `swiggy.py` so one student cannot exhaust another's quota.
3. **Stale applied-combo pricing protection:** [combo_service.py](file:///D:/BiteSync/backend/app/services/combo_service.py) now blocks `PATCH /api/combos/{combo_id}/price` with `409 INVALID_STATE_TRANSITION` while the combo is applied to any `OPEN` group, and `apply_combo_to_group()` persists exact capped `eligible_food_paise`, `eligible_food_paise - applied_discount_paise`, and `applied_discount_paise` in `group_applied_combos` so applied and finalized snapshots agree.
4. **Simulated completion idempotency & discounted total:** `record_simulated_completion()` returns the exact same 6-field `SimulatedCompletionResponse` on both first (`201`) and repeat (`200`) calls without duplicating baskets, and stores `group_combo_snapshots.final_food_subtotal_paise` when a combo snapshot exists (`49883` paise avg basket value in demo run vs pre-combo `49886` paise).

### Low Priority Cleanups
- Restricted `BITESYNC_SWIGGY_MCP_URL` port to `None` or `443` (and caught malformed ports) in [config.py](file:///D:/BiteSync/backend/app/core/config.py); reordered `import math` to top.
- Rejected duplicate `X-Partner-Key` headers with `401 UNAUTHORIZED` in [deps.py](file:///D:/BiteSync/backend/app/api/deps.py).
- Revalidated `menu_items.is_available == 1` inside `activate_combo()` (`409 COMBO_NOT_APPLICABLE` if unavailable) in [combo_service.py](file:///D:/BiteSync/backend/app/services/combo_service.py).
- Added floating-point epsilon guard on `effective_min_support` with exact post-filtering in [combo_ml_service.py](file:///D:/BiteSync/backend/app/services/combo_ml_service.py).
- Removed unused `ReadOnlySwiggyMCPClient` import in [adapter.py](file:///D:/BiteSync/backend/app/swiggy/adapter.py).

---

## 3. Verification Results

| Check | Result |
|---|---|
| Targeted Smart Combo + Stage 7G suite (5 files) | `21 passed, 1 warning in 25.01s` |
| Full backend regression suite (`pytest -q`) | `252 passed, 1 warning in 44.81s` |
| 20-step E2E demo (`scripts/run_smart_combo_demo.py`) | `20/20` passed (`1,600` synthetic baskets, `1,477` eligible, `34` itemsets, `20` rules, `13` recs, `5,670` paise combo discount, `45,030` paise final group total, `average_basket_value_paise: 49883`, `adoption_rate: 0.0289`) |
| OpenAPI typed response audit | `41/41` operations typed (`$ref` or `anyOf`) |
| `git diff --check` | Exit `0` |
| `backend/run.py` diff | Empty (`0` bytes) |
| `D:\BiteSync\backend\data` | Absent (`False`) |
| 8 `backend/app/**/__init__.py` files | All `0` bytes |
| 4 protected `.db` artefacts | Exact match on size, UTC mtime, and SHA-256 |

*(Non-blocking pre-existing warning: `StarletteDeprecationWarning: Using httpx with starlette.testclient is deprecated; install httpx2 instead.`)*

---

## 4. Frontend Compatibility Summary

Read-only inspection of `origin/integration-yuvashri:frontend/SMART_COMBO_API_REQUIREMENTS.md` and `SMART_COMBO_PROGRESS_REPORT.md` confirmed:
- The frontend currently runs its Smart Combo UI against a **local browser mock (`src/combos/service.js`)** — **no existing frontend HTTP requests are broken**.
- Core domain invariants (integer paise, UTC timestamps, error envelope, organic distinct-item analysis, single active pack, largest-remainder discount allocation, no auto-apply) **align**.
- Proposed HTTP contract shapes differ in several areas (optimistic `version`/`expected_version`/`cart_version` tokens, `parts` vs `items`, lowercase vs uppercase statuses, `combo-quotes` vs `combo-suggestions`, single `/api/combos/analytics` vs 4 `/api/analytics/*` routes, per-restaurant scoped partner auth vs single env `X-Partner-Key`, extending `GroupSplitResponse` vs `/combo-savings`, and separate seeded demo catalogs). Full matrix documented in [SMART_COMBO_API_CONTRACT.md](file:///D:/BiteSync/docs/SMART_COMBO_API_CONTRACT.md).

---

## 5. Swiggy MCP Status & Remaining Limitations

- **Live backend Swiggy MCP:** **`backend_connected: false`** (`active_catalog_source: "SIMULATED_CATALOG"`). Antigravity IDE connection is not reusable by the backend; 16 mutating/ordering/payment/address/`report_error` tools remain hard-blocked; coupons return `status: "unavailable"` (never fabricated).
- **Known hackathon limitations:** single-worker SQLite, in-memory demo sessions/rate limiter, single env-configured demo partner key (`BITESYNC_PARTNER_API_KEY`), simulated/assumed delivery fees (₹30), and no `cli.py --seed` call to `init_combo_db()` (tables initialize cleanly during `create_app()` lifespan).
- **Next steps requiring human decision:**
  1. Decide whether Yuvashri maps `src/combos/service.js` to the documented **v0.7.0** API contract (recommended for hackathon deadline) or requests a separate **v0.8.0** adapter layer adding optimistic versioning and `GroupSplitResponse` extensions.
  2. Commit and push `feature/smart-combo-backend` when ready (explicitly held back).
