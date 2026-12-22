# BiteSync Stage 8B — Frontend ↔ Backend Integration Progress Report

**Date:** 2026-12-22<br>
**Frontend Integration Workspace:** `D:\BiteSync-integration` (`integration-yuvashri-local`, HEAD `5ec154adc1474bce29e4dfd8da6889a67c3c0cde`)<br>
**Protected Backend Workspace:** `D:\BiteSync` (`feature/smart-combo-backend`, HEAD `9e0825c576d7e7199f8e609f215100cc4cc80748`, **zero files modified**)<br>
**Backend API Contract:** Frozen **v0.7.0** (`41/41` typed OpenAPI operations)<br>
**Git Status:** Uncommitted working tree (no commit, push, merge, or rebase performed)

---

## 1. Dependencies & Configuration

- **Installed via `npm ci`** using existing `package-lock.json` (`289` packages added, exit `0`, Node.js `v22.20.0`, npm `10.9.3`). Lockfile untouched; zero new packages added.
- **Local env config (`frontend/.env.local`, gitignored):**
  - `VITE_API_BASE_URL=http://127.0.0.1:8000`
  - `VITE_USE_MOCK=false`
- **Deterministic Vitest env (`vite.config.js`):** Pinned `test.env` to `VITE_USE_MOCK=true` so mock tests stay deterministic regardless of `.env.local`.

---

## 2. Files Modified & Created (Strictly inside `D:\BiteSync-integration\frontend`)

### Created
- `src/combos/apiAdapter.js` — v0.7.0 Smart Combo, Analytics, and Swiggy HTTP adapter, bidirectional field mappers, isolated `X-Partner-Key` axios instance (lazily instantiated for partial mock compatibility), `sessionStorage` partner-key helpers, and error normalization (`401`/`403`/`409`/`422`/`429`/`503`).
- `src/combos/LiveStudent.jsx` — live Student Discovery, Combo Details, and Cart Combo Suggestions/Apply/Undo components (with loading, empty, `404` unavailable, error/retry, and honest Swiggy status badges).
- `src/combos/LivePartner.jsx` — live Partner Dashboard (env key gate, FP-Growth trigger, recommendations, patterns, combo editor with review/price/name/approve/reject/activate/pause, 4 analytics endpoints for `today`/`7d`/`30d` in `Asia/Kolkata`, plus preserved mock-only Business Scenario Calculator).
- `tests/smartComboIntegration.test.jsx` — 5 new unit tests covering field mapping, dual item IDs, no unsupported concurrency fields, isolated `X-Partner-Key` header, authoritative post-combo pass-through, and error normalization.
- `STAGE_8B_INTEGRATION_PROGRESS_REPORT.md` — this report.

### Modified
- `src/services/backend.js` — preserved `menuItemId: i.id` alongside `id: i.swiggy_item_id`; propagated error `code`/`status`; fetched `/api/groups/{id}/combo-savings` strictly after the existing `/groups/{id}` vs `/split` cross-check.
- `src/combos/service.js` — re-exported `smartComboApi` & mappers while preserving the existing `intelligence` mock object intact.
- `src/App.jsx` — removed forced sandbox fallback on `/smart-combos`, `/combo-details/:id`, and `/partner/*` when `VITE_USE_MOCK=false`; passed `live={!mock}` to `ModeBar`.
- `src/combos/Portal.jsx` — updated `ModeBar` label for live v0.7.0 mode.
- `src/combos/Student.jsx` — delegated `Discovery`, `Details`, and `ComboSuggestion` to `Live*` when `!mock` (all mock code preserved verbatim).
- `src/combos/Partner.jsx` — delegated `Partner` to `LivePartner` when `!mock` (all mock code preserved verbatim).
- `src/Checkout.jsx` — rendered `<ComboSuggestion>` in both modes; rendered authoritative backend post-combo totals from `g.comboSavings` on Cart and finalized Tracking when `combo_applied === true` (zero client-side discount math); added owner-only idempotent **Record simulated completion** control on `CLOSED` groups.
- `vite.config.js` — added deterministic `test.env` defaults.

---

## 3. Endpoints Integrated & Transformations

- **Catalog & Groups (v0.6.0):** `/api/health`, `/api/demo-session`, `/api/campuses`, `/api/restaurants/search`, `/api/restaurants/{id}/menu`, `/api/groups`, `/api/groups/join`, `/api/groups/{id}`, `/api/groups/{id}/items`, `/api/groups/{id}/items/{item_id}`, `/api/groups/{id}/split`, `/api/groups/{id}/finalize`, `/api/groups/{id}/leave`.
- **Smart Combos (v0.7.0):** `POST /api/combos/analyze`, `GET /api/combos/recommendations`, `GET /api/combos/patterns`, `GET /api/combos`, `GET /api/combos/{id}`, `POST /api/combos` (helper), `POST /submit-review`, `PATCH /price`, `PATCH /name`, `POST /approve`, `POST /reject`, `POST /activate`, `POST /pause`.
- **Group Combos & Completion (v0.7.0):** `GET /api/groups/{id}/combo-suggestions`, `POST /api/groups/{id}/apply-combo`, `DELETE /api/groups/{id}/apply-combo`, `GET /api/groups/{id}/combo-savings`, `POST /api/groups/{id}/record-simulated-completion`.
- **Analytics & Swiggy (v0.7.0):** `GET /api/analytics/{overview,restaurants,meal-periods,group-sizes}`, `GET /api/integrations/swiggy/{status,coupons}`.
- **Exact adapter mappings:** `items` ↔ `parts`, `original_price_paise` ↔ `originalPaise`, `combo_price_paise` ↔ `price`, `savings_paise` ↔ `savingPaise`, `recommended_group_size` ↔ `size`, `meal_period` ↔ `meal`, uppercase ↔ display statuses. **Zero** unsupported concurrency fields (`version`, `expected_version`, `expected_cart_version`, `quote_id`, `idempotency_key`) are ever sent.

---

## 4. Test, Build & Live HTTP E2E Results

| Check | Result |
|---|---|
| `npm test` (Vitest) | **`6 passed (6)` test files, `38 passed (38)` tests** (`33` existing untouched + `5` new Stage 8B tests) |
| `npm run build` (Vite 6) | **Succeeded** (`2,085` modules transformed in `7.84s`; `dist/index.html`, `dist/assets/index-*.js`, `dist/assets/Partner-*.js`) |
| Live HTTP E2E vs `http://127.0.0.1:8000` (isolated temp DB, `1,600` synthetic baskets) | **`live_e2e_ok: true`, `cors_ok: true`** — verified CORS preflight (`PATCH`, `X-Partner-Key`), demo/member/partner auth & `401` no-fallback, FP-Growth analyze, hidden-before-approval `404`, review→price→approve→activate, group create/join/cart, `EXACT` match, apply, price-lock `409`, pre-combo `/split` (`50700` paise) vs post-combo `/combo-savings` (`45700` paise, discount `5000`: Arun `3029` + Priya `1971`, delivery `2063` + `937`, payable `31834` + `13866 = 45700`), finalize immutable snapshot, idempotent completion (`[201, 200]`, `total_paise: 42700`), analytics (`combo_usage_count: 1`), Swiggy `SIMULATED_CATALOG` / coupons `unavailable`. |

---

## 5. Preserved Mock-Only Features & Remaining Limitations

- **Mock-only (preserved):** Reset Demo Data, Business Scenario Calculator, raw individual order history table, member readiness toggles, equal-split UI toggle, mock coupons, and simulated delivery tracking timeline.
- **Swiggy MCP:** `backend_connected: false` (`SIMULATED_CATALOG` fallback; coupons return `status: "unavailable"`). Never represented as live Swiggy data.
- **Manual browser visual pass:** Live HTTP flows were verified programmatically against `app.server` via `axios` and Vite compiled cleanly; an interactive browser walkthrough at `127.0.0.1:5173` (desktop/mobile) was not run in this terminal session.
- **Backend workspace untouched:** Confirmed `D:\BiteSync` stayed on `feature/smart-combo-backend` with zero edits.
