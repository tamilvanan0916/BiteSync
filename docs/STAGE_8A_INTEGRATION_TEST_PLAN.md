# BiteSync Stage 8A — End-to-End Integration Test Plan (v0.7.0)

**Target Backend:** `http://127.0.0.1:8000` (API `v0.7.0`)<br>
**Target Frontend:** `http://127.0.0.1:5173` (`VITE_USE_MOCK=false`)<br>
**Database Safety:** Always run automated or manual integration tests against a **fresh isolated database outside `backend/data/`**. **Never** modify or touch the 4 protected `.db` artefacts under `backend\%SystemDrive%\ProgramData\Microsoft\Windows\Caches\`.

---

## 1. Environment Setup (Isolated Test DB)

```powershell
# Terminal 1 — Backend with isolated temp DB
Set-Location D:\BiteSync\backend
$env:BITESYNC_ENV_FILE=""
$env:BITESYNC_DATABASE_PATH="C:\Temp\bitesync_stage8a_int.db"
$env:BITESYNC_PARTNER_API_KEY="local-stage8a-partner-key-16plus"
$env:BITESYNC_FRONTEND_ORIGIN="http://127.0.0.1:5173"
.\.venv\Scripts\python.exe -m app.cli --check-config
.\.venv\Scripts\python.exe -m app.cli --seed
# Optional automated backend E2E verification (uses its own temp DB):
.\.venv\Scripts\python.exe scripts\run_smart_combo_demo.py
# Start live server (1 worker):
.\.venv\Scripts\python.exe -m app.server
```

---

## 2. 20-Step Integration Verification Sequence

| Step | Scenario | Endpoint / Action | Auth | Expected Status & Key Assertions |
|---:|---|---|---|---|
| 1 | Backend health check | `GET /api/health` | None | `200`, `status="ok"`, `db_ready=true`, `swiggy_connected=false`, `pooled_ordering_available=false`, `single_worker_only=true`. |
| 2 | Restaurant discovery | `POST /api/demo-session` → `GET /api/campuses` → `GET /api/restaurants/search` | `X-Demo-Token` | `201` demo token; `200` with `campus_main_01` and 4 simulated restaurants (`rest_sim_01`..`04`), `data_source="simulated"`. |
| 3 | Menu retrieval | `GET /api/restaurants/rest_sim_01/menu?page=1&page_size=50` | `X-Demo-Token` | `200`, 5 items (`sim_item_0101`..`0105`), integer `price_paise`, both `id` (`menu_item_id`) and `swiggy_item_id` retained. |
| 4 | Smart Combo analysis | `POST /api/combos/analyze` `{ "restaurant_id": "rest_sim_01" }` | `X-Partner-Key` | `201`, `status="COMPLETED"` (after synthetic baskets seeded) or `"INSUFFICIENT_DATA"` (honest empty result if `<50` eligible baskets). |
| 5 | Combo recommendations | `GET /api/combos/recommendations?restaurant_id=rest_sim_01` | `X-Partner-Key` | `200`, `data_source="SMART_COMBO_SIMULATION"`, items only in `RECOMMENDED` or `PENDING_REVIEW`. |
| 6 | Combo detail (pre-approval hidden from students) | `GET /api/combos/{combo_id}` (partner vs demo) | Both tested separately | Partner receives `200`; demo student receives `404`. |
| 7 | Combo activation lifecycle | `POST /submit-review` → `PATCH /price` → `POST /approve` → `POST /activate` | `X-Partner-Key` | Each returns `200`; `approval_source="bitesync_demo_partner"`, final `status="ACTIVE"`; demo student now receives `200` on `GET /api/combos`. |
| 8 | Group creation | `POST /api/groups` `{ campus_id, restaurant_id, display_name }` | None | `201`, returns `group_id`, 8-char `join_code`, owner `member_token` (returned once). |
| 9 | Group member joining | `POST /api/groups/join` `{ join_code, display_name }` | None | `201`, returns member `member_token` with `join_order=2`. |
| 10 | Cart item addition | `POST /api/groups/{id}/items` `{ swiggy_item_id, quantity }` | `X-Member-Token` (both members) | `201` (or `200` merged); add all required combo items + 1 unrelated item. |
| 11 | Combo matching | `GET /api/groups/{id}/combo-suggestions` | `X-Member-Token` | `200`, `match_status="EXACT"`, `can_apply=true`, unrelated item ID listed in `unmatched_cart_item_ids`. |
| 12 | Combo application (+ duplicate & price-lock guard) | `POST /api/groups/{id}/apply-combo` `{ combo_id }` | `X-Member-Token` | `200`, `combo_applied=true`. Second apply → `409 COMBO_ALREADY_APPLIED`. `PATCH /price` while applied → `409 INVALID_STATE_TRANSITION`. |
| 13 | Exact discount allocation | Inspect `members[]` from step 12 | — | Integer paise only; `sum(combo_discount_paise) === applied_discount_paise`; largest-remainder tie-break by earliest `join_order`; unrelated items full price; empty-cart members `counted=false` & `0`. |
| 14 | Post-combo savings retrieval | `GET /api/groups/{id}/combo-savings` | `X-Member-Token` | `200`, `combo_applied=true`, `snapshot=false`, `final_group_total_paise = food_subtotal_after_discount_paise + shared_charge_paise`. |
| 15 | Group split verification (pre-combo vs post-combo) | `GET /api/groups/{id}/split` | `X-Member-Token` | `200`, returns **pre-combo** `food_subtotal_paise` and `group_total_paise` (matching `sum(g.items.line_total_paise)`). UI continues displaying `/combo-savings` totals! |
| 16 | Group finalization & snapshot | `POST /api/groups/{id}/finalize` (owner) → `GET /api/groups/{id}/combo-savings` | Owner then Member | `finalize` returns `200` (pre-combo `split`); `/combo-savings` returns `200`, `snapshot=true`, immutable `snapshot_id`, matching finalized post-combo totals. |
| 17 | Simulated completion (idempotent) | `POST /api/groups/{id}/record-simulated-completion` `{ "meal_period": "dinner" }` ×2 | Owner (`X-Member-Token`) | 1st: `201`, `already_recorded=false`, `is_combo_driven=true`, `total_paise = final_food_subtotal_paise`. 2nd: `200`, `already_recorded=true`, **identical 6-field schema**. Non-owner returns `403`. |
| 18 | Analytics verification | `GET /api/analytics/{overview,restaurants,meal-periods,group-sizes}?period=30d` | `X-Partner-Key` | All `200`, `timezone="Asia/Kolkata"`, `data_source="SMART_COMBO_SIMULATION"`, `combo_usage_count >= 1`, `estimated_savings_paise === applied_discount_paise`. |
| 19 | Auth failure handling | Call partner route with no key, wrong key, duplicate `X-Partner-Key`, wrong key + valid `X-Demo-Token`, and unset server key | Various | `401` (missing/wrong/duplicate/no-fallback); `503 PARTNER_AUTH_NOT_CONFIGURED` (unset). Verify demo rate limit exhaustion on session 1 does NOT return `429` for session 2. |
| 20 | Expired / unavailable combo handling | Test bad `expires_at`, past `expires_at`, paused combo on `finalize`, unavailable item on `activate`, and Swiggy coupons | Various | Bad/past `expires_at` → `422 VALIDATION_ERROR`. Expired combo hidden from students (`404`) and counted as `expired_combos` in analytics. Paused applied combo blocks `finalize` (`409 COMBO_NOT_APPLICABLE`, group stays `OPEN`). Unavailable item blocks `activate` (`409`). `GET /api/integrations/swiggy/coupons` → `status="unavailable"`, `coupons=[]`. |

---

## 3. Automated Regression Verification Commands

```powershell
# Backend (isolated pytest tmp_path DBs)
Set-Location D:\BiteSync\backend
.\.venv\Scripts\python.exe -m pytest -q
# Expected: 252 passed, 1 warning

# Reproducible 20-step backend E2E demo
.\.venv\Scripts\python.exe scripts\run_smart_combo_demo.py
# Expected: steps_completed: 20, all_ok: true

# Frontend (on Yuvashri's integration-yuvashri branch after adapter wiring)
npm test
npm run build
```

---

## 4. Cleanup After Manual Testing

- Delete only the temporary DB created outside the repo (`C:\Temp\bitesync_stage8a_int.db` and its `-wal`/`-shm` sidecars).
- Confirm `D:\BiteSync\backend\data` remains absent and protected `.db` artefacts remain untouched.
