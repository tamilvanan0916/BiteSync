# BiteSync

**Order Together. Save Together.**

![Status: Hackathon Prototype](https://img.shields.io/badge/status-hackathon%20prototype-blue)
![API: v0.7.0](https://img.shields.io/badge/API-v0.7.0-0f766e)
![Backend Tests: 252 Passed](https://img.shields.io/badge/backend%20tests-252%20passed-16a34a)
![Frontend Tests: 43 Passed](https://img.shields.io/badge/frontend%20tests-43%20passed-16a34a)

BiteSync is a campus-focused collaborative food discovery and group-order coordination platform designed to help students organize group food orders, coordinate shared carts, explore Smart Combo recommendations, and understand estimated savings.

> **Prototype Notice:** BiteSync is a **hackathon prototype** built for demonstration and evaluation. It currently runs against a local simulated campus catalog (`SIMULATED_CATALOG`) and does **not** place real Swiggy orders or process payments.

---

## Live Demo & Deployment

| Component | Platform (₹0/month) | Live URL | Notes |
|---|---|---|---|
| **Frontend** | Vercel Hobby | https://bitesync-beta.vercel.app | React/Vite SPA with deep-link rewrite (`frontend/vercel.json`). |
| **Backend API** | Render Free Web Service | https://bitesync-backend.onrender.com | FastAPI `v0.7.0`, single worker (`workers=1`), ephemeral `/tmp/bitesync.db`. |
| **Health Check** | Render Free Web Service | https://bitesync-backend.onrender.com/api/health | Verified `status: "ok"`, `db_ready: true`, `swiggy_connected: false`, `pooled_ordering_available: false`. |
| **OpenAPI Docs** | Render Free Web Service | https://bitesync-backend.onrender.com/docs | Interactive API documentation (`openapi_enabled: true`). |

> **Important Live Demo Notes:**
> - The restaurant catalog is **simulated** (`SIMULATED_CATALOG`), and **live Swiggy MCP integration is NOT connected** (`swiggy_connected: false`, `backend_connected: false`, coupons `UNAVAILABLE`). No real orders, payments, or live delivery tracking are performed.
> - Render Free spins down after inactivity (~30–60s cold start on the first request after idle), and its ephemeral `/tmp/bitesync.db` filesystem resets runtime groups and manually seeded synthetic baskets on restarts/redeploys (`app.cli --seed` restores the simulated catalog on boot).

---

## Team SPARKS

| Member | Role | Primary Contributions |
|---|---|---|
| **Tamilvanan G** | Backend & Smart Combo | FastAPI v0.7.0 API, SQLite schema and concurrency layer, integer-paise bill splitting, FP-Growth Smart Combo engine, partner auth and price-lock protection, security hardening, read-only Swiggy MCP adapter/allowlist, backend test suite (`252` tests), and Stage 8A contract/handoff documentation. |
| **Yuvashri N** | Frontend & UI/UX | React/Vite application, Student and Partner Smart Combo portals, group-order checkout experience, responsive desktop/mobile UI styling, and local mock service preserved on `frontend-yuvashri`. |

**Shared Integration Work (Stages 8A–8C):** Connecting the React frontend to the FastAPI v0.7.0 backend on `integration-yuvashri` via `frontend/src/combos/apiAdapter.js`, `LiveStudent.jsx`, `LivePartner.jsx`, and `frontend/src/services/backend.js`, aligning authoritative post-combo billing totals in `Checkout.jsx`, adding integration tests (`smartComboIntegration.test.jsx`), and completing live desktop and mobile browser walkthrough verification.

---

## Key Features

The following features are implemented and verified across the backend (`feature/smart-combo-backend`) and integrated frontend (`integration-yuvashri`):

1. **Restaurant and menu discovery (simulated campus catalog)** — Campus listing, restaurant search, and paginated/veg-only menu APIs backed by a seeded local catalog (`SIMULATED_CATALOG`).
2. **Anonymous group creation** — Students create `OPEN` food groups without full user accounts, receiving a one-time 256-bit CSPRNG `X-Member-Token` (stored as a SHA-256 digest in SQLite).
3. **Eight-character group joining codes** — Members join existing groups via CSPRNG 8-character codes shared outside the app, protected by hashed per-code failure rate limiting; only group owners can view the join code.
4. **Shared group cart coordination** — Server-priced item additions (quantities `1–50`, merging duplicates per member atomically up to `50` while preserving price snapshots) and item-owner-only removal.
5. **Integer-paise bill splitting** — Exact integer-paise math (never floating-point money) using largest-remainder delivery-fee allocation with earliest `join_order` tie-breaking.
6. **Smart Combo recommendations using FP-Growth** — Frequent itemset mining and association-rule generation via `mlxtend` FP-Growth over synthetic order baskets (with restaurant-scoped recommendations and cart matching).
7. **Combo price-lock protection** — Blocks partner price edits (`PATCH /api/combos/{combo_id}/price` → `409 INVALID_STATE_TRANSITION`) while a combo is applied to any `OPEN` group, keeping live and finalized snapshots consistent.
8. **Partner authentication and combo approval workflow** — Isolated `X-Partner-Key` authentication protecting combo analysis, creation, pricing, naming, review submission, approval, rejection, activation, and pausing (`RECOMMENDED → PENDING_REVIEW → APPROVED → ACTIVE` / `PAUSED` / `REJECTED` / `EXPIRED`).
9. **Group finalization and immutable bill snapshots** — Atomic owner-only transition (`OPEN → CLOSED`) persisting immutable `bill_splits` and `bill_split_lines` (plus `group_combo_snapshots` when a combo is applied), alongside idempotent simulated completion recording.
10. **Analytics endpoints** — Partner-authenticated overview, restaurant breakdown, meal-period, and group-size analytics endpoints (`/api/analytics/*`) with UTC expiry-aware status aggregation.
11. **Read-only Swiggy MCP adapter with simulated fallback** — Strict 4-tool read-only allowlist (`search_restaurants`, `search_menu`, `get_restaurant_menu`, `fetch_food_coupons`) with 16 mutating/PII/payment/order/tracking tools blocked at the adapter boundary and automatic fallback to `SIMULATED_CATALOG` / `UNAVAILABLE`.
12. **Responsive Student and Partner interfaces** — Dedicated Student discovery/group-cart/checkout views and Partner Smart Combo dashboard verified on desktop (`1280×800`) and mobile (`375×812`) viewports with mock-mode fallback preserved.

---

## Architecture

| Layer | Technologies | Responsibilities |
|---|---|---|
| **Frontend** | React (`^18.3.1`), Vite (`^6.0.6`), JavaScript, Axios, React Router DOM, Recharts, Lucide React, Tailwind CSS, Vitest | Student discovery, group cart & checkout UI, Partner Smart Combo dashboard, API adapter (`src/combos/apiAdapter.js`), live/mock mode switching (`VITE_USE_MOCK`). |
| **Backend** | Python `3.12`, FastAPI (`0.141.1`), Uvicorn (`0.53.0`), Pydantic (`2.13.5`) & `pydantic-settings` (`2.15.0`), SQLAlchemy (`2.0.44`), SQLite, `mlxtend` (`0.25.0`), HTTPX (`0.28.1`), `python-dotenv` (`1.0.1`), `pytest` (`9.2.0`), `mcp` (`1.30.0`) | Strict typed REST API (`v0.7.0`, `41/41` typed OpenAPI operations), WAL/`BEGIN IMMEDIATE` SQLite persistence (`8` core domain tables + `schema_meta` + `9` additive Smart Combo tables), pure bill-split engine, FP-Growth combo mining, auth/rate limiting, `16 KiB` JSON body limit, `X-Content-Type-Options: nosniff`, and read-only Swiggy MCP adapter. |

### Frontend ↔ Backend Integration

- **Transport & Loopback Policy:** The frontend communicates with the backend over HTTP at `http://127.0.0.1:8000` (configured via `VITE_API_BASE_URL`). Both backend and frontend use `127.0.0.1` only (never `localhost`); allowed backend ports are `1024–65535`. CORS allows only the exact configured `BITESYNC_FRONTEND_ORIGIN` (`http://127.0.0.1:5173` by default) with `allow_credentials=False`.
- **Auth Headers:**
  - `X-Demo-Token`: issued by `POST /api/demo-session` for catalog reads and `ACTIVE` combo browsing.
  - `X-Member-Token`: issued by `POST /api/groups` and `POST /api/groups/join` for group-scoped cart, combo, split, finalization, and completion endpoints.
  - `X-Partner-Key`: sent separately by the Partner dashboard only (entered at runtime, never embedded in frontend source code) for FP-Growth analysis, combo management, and analytics routes.
- **Adapter & Billing Separation:** `frontend/src/combos/apiAdapter.js` maps backend DTO fields (such as `items`, `original_price_paise`, `combo_price_paise`, `savings_paise`, `recommended_group_size`, `meal_period`, and uppercase statuses) into UI shapes and preserves both `id` (`menu_item_id`) and `swiggy_item_id`. Pre-combo totals come from `/api/groups/{id}/split`; authoritative post-combo totals come directly from `/api/groups/{id}/combo-savings` without client-side discount math. Setting `VITE_USE_MOCK=true` keeps the standalone mock workflow intact.

---

## GitHub Branches

Work is intentionally preserved across separate branches without merging into `main`:

| Purpose | Branch | Link | Notes |
|---|---|---|---|
| **Backend (latest)** | `feature/smart-combo-backend` | https://github.com/tamilvanan0916/BiteSync/tree/feature/smart-combo-backend | Complete Smart Combo v0.7.0 backend, Stage 7G fixes, Stage 8A integration docs, and `252` passing tests. |
| **Original frontend** | `frontend-yuvashri` | https://github.com/tamilvanan0916/BiteSync/tree/frontend-yuvashri | Yuvashri's original frontend UI/UX branch. **Does not contain the latest Stages 8B–8C backend integration changes.** |
| **Integrated frontend (latest)** | `integration-yuvashri` | https://github.com/tamilvanan0916/BiteSync/tree/integration-yuvashri | Combined React frontend integrated with FastAPI v0.7.0, enriched restaurant/menu cards, `Asia/Kolkata` operating hours, `frontend/vercel.json`, `43` passing tests, and verified production build. |
| **Original backend checkpoint** | `backend` | https://github.com/tamilvanan0916/BiteSync/tree/backend | Pre-Smart-Combo backend checkpoint (Phases 5–6). |
| **Baseline** | `main` | https://github.com/tamilvanan0916/BiteSync/tree/main | Initial Phase 3 skeleton preserved unchanged. |
| **Documentation update** | `docs/readme-final-status` | https://github.com/tamilvanan0916/BiteSync/tree/docs/readme-final-status | Root `README.md` update based on `main`. |

---

## Testing Results

Verified **Stage 8B–8C** results:

| Suite / Check | Result | Details |
|---|---|---|
| **Backend (`pytest`)** | **252 passed** | `1` pre-existing deprecation warning (`StarletteDeprecationWarning` from `fastapi.testclient` with `httpx`). Isolated `tmp_path` SQLite test databases. |
| **Frontend (`vitest run`)** | **43 passed** | `7` test files passed (`33` existing + `5` Stage 8B integration tests + `5` `Asia/Kolkata` operating-hours tests). Mock mode remains pinned via `vite.config.js` `test.env`. |
| **Production build (`vite build`)** | **Passed** | Clean bundle build (`2,085` modules transformed, exit code `0`). |
| **Browser verification (Stage 8C)** | **Passed** | Desktop (`1280×800`) and mobile (`375×812`) tested across both **Student** (discovery, group create/join, shared cart, combo apply, finalize, idempotent completion) and **Partner** (invalid/valid `X-Partner-Key`, FP-Growth analyze, price edit, approve, activate, analytics) workflows. No horizontal overflow or major UI overlap after fixing `LivePartner.jsx` sidebar layout classes (re-verified live). |

---

## Swiggy MCP Integration Status

| Property | Current Value |
|---|---|
| **Live Swiggy MCP backend connection** | **NOT CONNECTED** |
| **Active catalog** | **`SIMULATED_CATALOG`** |
| **`backend_connected`** | **`false`** |
| **Live coupon availability** | **`UNAVAILABLE`** |
| **OAuth 2.1 + PKCE authorization** | **Pending** |

The backend includes a `mcp==1.30.0`-based read-only adapter and strict allowlist allowing only `search_restaurants`, `search_menu`, `get_restaurant_menu`, and `fetch_food_coupons` while permanently blocking 16 cart-mutation, address, payment, order-placement, personal-history, tracking, and error-reporting tools.

However, **live authorization and connection are not completed**:
- The backend cannot reuse an IDE or ChatGPT Swiggy MCP connection.
- No `BITESYNC_SWIGGY_*` environment variables or outside-repo OAuth tokens are configured.
- Interactive **OAuth 2.1 Authorization Code + PKCE (`S256`)** authorization on a dedicated Swiggy test account, token refresh handling, and live payload schema tuning remain pending.
- BiteSync does **not** serve real Swiggy restaurant data, live prices, real coupon redemption, payments, or order placement. When live MCP is unavailable, catalog reads honestly fall back to `SIMULATED_CATALOG` and coupon lookups return `status: "unavailable"`.

---

## Important Prototype Limitations

- **Illustrative delivery fees and savings:** Shared delivery (`₹30` / `3000` paise default) is simulated and solo delivery (`₹30` / `3000` paise default) is an explicit assumption — never a Swiggy quote. Negative estimated savings are displayed verbatim and not clamped to zero.
- **Simulated catalog data:** Restaurants, menus, prices, and availability come from the local seeded simulated catalog (`SIMULATED_CATALOG`). Smart Combo FP-Growth demo runs use synthetic order baskets (`1,600` generated baskets in the demo script, `seed=42`).
- **No real food orders:** Group finalization and simulated completion record local SQLite snapshots only.
- **No real payment processing:** No payment gateway or checkout integration exists.
- **No live Swiggy tracking:** Delivery tracking views are simulated.
- **Live Swiggy MCP authorization pending:** External MCP integration remains disconnected (`backend_connected: false`).
- **Single-worker prototype runtime:** Demo sessions and rate limits are stored in process memory (`1` Uvicorn worker) and reset on server restart.

---

## Local Setup

> **Note:** Check out `feature/smart-combo-backend` for the v0.7.0 backend and `integration-yuvashri` for the integrated React frontend (use separate folders or worktrees if running both locally).

### Backend Setup (Windows PowerShell)

Prerequisites: **Python 3.12**

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Optional configuration: copy `backend/.env.example` to `backend/.env` (never commit `.env`). Precedence is **process environment > dotenv file > defaults**. Key documented environment variables in `backend/.env.example`:

- `BITESYNC_HOST=127.0.0.1` (loopback only; `localhost`, `0.0.0.0`, and IPv6 are rejected)
- `BITESYNC_PORT=8000` (allowed ports: `1024–65535`)
- `BITESYNC_FRONTEND_ORIGIN=http://127.0.0.1:5173`
- `BITESYNC_DATABASE_PATH=./data/bitesync.db` (relative paths resolve against `backend/`)
- `BITESYNC_MAX_GROUP_SIZE=10`
- `BITESYNC_SHARED_CHARGE_SIMULATED_PAISE=3000`
- `BITESYNC_SOLO_FEE_ASSUMED_PAISE=3000`
- `BITESYNC_SWIGGY_TOKEN_DIR=` (must remain outside the repository if used)
- `BITESYNC_ENV_FILE` (process environment only: unset loads `backend/.env`; empty string disables dotenv)

Validate config, seed the simulated catalog, and start the backend (from `backend/`):

```powershell
.\.venv\Scripts\python.exe -m app.cli --check-config
.\.venv\Scripts\python.exe -m app.cli --seed
# Set only in your shell session when testing Partner Dashboard endpoints (min 16 chars; never commit):
$env:BITESYNC_PARTNER_API_KEY="replace-with-local-dev-key-16plus"
.\.venv\Scripts\python.exe -m app.server
```

- **Backend base URL:** `http://127.0.0.1:8000` (never `localhost`)
- **OpenAPI docs:** `http://127.0.0.1:8000/docs`
- **Backend tests:** `.\.venv\Scripts\python.exe -m pytest -q`
- **Optional isolated Smart Combo E2E demo:** `.\.venv\Scripts\python.exe scripts\run_smart_combo_demo.py --db-path <path-outside-backend-data>`
- `backend/run.py` is the Phase 3 bind-address validator only and does **not** start a server.

### Frontend Setup (Windows PowerShell)

Prerequisites: **Node.js** and **npm** (verified with `npm ci` against the committed `frontend/package-lock.json`).

```powershell
cd frontend
npm ci
```

To connect the frontend to the live local backend instead of mock mode, create an untracked `frontend/.env.local` (never commit):

```env
VITE_API_BASE_URL=http://127.0.0.1:8000
VITE_USE_MOCK=false
```

*(Omit `.env.local` or set `VITE_USE_MOCK=true` to run in standalone mock mode. Partner keys are entered in the UI at runtime and must never be committed in `VITE_*` files.)*

Run the dev server, tests, and production build (from `frontend/`):

```powershell
npm run dev      # http://127.0.0.1:5173
npm test         # Vitest suite (43 tests)
npm run build    # Vite production build
```

---

## Free Deployment (₹0/month: Render Free + Vercel Hobby)

BiteSync is prepared for **strict ₹0/month** hackathon hosting using **Render Free Web Service** (backend) and **Vercel Hobby** (frontend). **No paid plans, no paid databases, and no paid persistent disks are used.**

### Backend — Render Free Web Service
- **Branch:** `feature/smart-combo-backend` · **Root Directory:** `backend` · **Blueprint:** `render.yaml` (`plan: free`, `numInstances: 1`)
- **Build Command:** `pip install -r requirements.txt`
- **Start Command:** `BITESYNC_PORT=$PORT python -m app.cli --seed && BITESYNC_PORT=$PORT python -m app.server`
- **Health Check:** `/api/health`
- **Required Render environment variables (set secrets in dashboard, never commit):**
  - `PYTHON_VERSION=3.12.10`
  - `BITESYNC_ENV_FILE=` *(empty string to disable dotenv)*
  - `BITESYNC_ALLOW_PUBLIC_DEPLOY=true` *(opt-in; default `false` preserves local `127.0.0.1`-only rules)*
  - `BITESYNC_HOST=0.0.0.0`
  - `BITESYNC_DATABASE_PATH=/tmp/bitesync.db`
  - `BITESYNC_FRONTEND_ORIGIN=https://<your-vercel-app>.vercel.app` *(exact HTTPS origin, no trailing slash)*
  - `BITESYNC_PARTNER_API_KEY=<random-secret-16-plus-chars>`
  - `BITESYNC_SWIGGY_MCP_ENABLED=false`

### Frontend — Vercel Hobby
- **Branch:** `integration-yuvashri` · **Root Directory:** `frontend` · **Framework:** Vite
- **Install Command:** `npm ci` · **Build Command:** `npm run build` · **Output:** `dist`
- **SPA Routing:** `frontend/vercel.json` rewrites `/(.*)` → `/index.html` so deep links refresh cleanly.
- **Required Vercel environment variables:**
  - `VITE_API_BASE_URL=https://<your-render-service>.onrender.com` *(trailing slashes are trimmed safely)*
  - `VITE_USE_MOCK=false` *(set `true` for backend-free mock demo mode)*

### Free-Tier Limitations & Manual Synthetic-Basket Seeding
- **Cold starts:** Render Free spins down after inactivity; the first request after idle may take ~30–60 seconds to wake.
- **Ephemeral SQLite database:** Render Free has no persistent disk. `/tmp/bitesync.db` is wiped on every restart, redeploy, or spin-down. `app.cli --seed` re-creates the simulated campus catalog (`1` campus, `4` restaurants, `18` menu items) on boot, while runtime groups and finalized orders are temporary.
- **In-memory state:** Demo sessions (`X-Demo-Token`) and rate-limit windows live in single-worker process memory (`workers=1`) and reset on restart.
- **RAM ceiling:** Render Free provides `512 MB RAM`; `mlxtend` FP-Growth (`numpy`/`scipy`/`pandas`/`scikit-learn`) should be monitored for memory pressure during heavy analysis runs.
- **Manual synthetic baskets (never auto-run at startup):** To populate `1,600` synthetic baskets for the Partner FP-Growth demo inside a running Render Shell (remembering restarts erase them):

```bash
python -c "from app.core.config import load_settings; from app.db.combo_models import init_combo_db; from app.db.session import create_session_factory, create_sqlite_engine; from app.services.synthetic_data_service import generate_synthetic_baskets; s=load_settings(); e=create_sqlite_engine(s.database_path); init_combo_db(e); print(generate_synthetic_baskets(create_session_factory(e), seed=42, baskets_per_restaurant=400)); e.dispose()"
```

---

## Project Status

**Development: Completed**

**Backend Tests: 252 Passed** *(plus new opt-in public-deploy config tests on `feature/smart-combo-backend`)*

**Frontend Tests: 43 Passed**

**Production Build: Passed**

**Stage 8C: READY FOR SUBMISSION**

**Live Deployment: Live (Vercel Hobby + Render Free)**

**Live Swiggy MCP: Pending Authorization**

---

## Privacy, Security, and Documentation

- This repository is private. Do not publish code, screenshots, or demo videos without appropriate approval.
- Never commit `.env`, `.env.local`, API keys, OAuth tokens, credentials, database files, or personal account data.
- **Baseline documentation (on `main`):** [`docs/decisions.md`](docs/decisions.md) · [`docs/api-contract.md`](docs/api-contract.md)
- **Smart Combo & integration docs:** [Smart Combo API Contract (v0.7.0)](https://github.com/tamilvanan0916/BiteSync/blob/feature/smart-combo-backend/docs/SMART_COMBO_API_CONTRACT.md) · [Stage 8A Frontend Handoff](https://github.com/tamilvanan0916/BiteSync/blob/feature/smart-combo-backend/docs/STAGE_8A_FRONTEND_HANDOFF.md) · [Stage 8B Integration Report](https://github.com/tamilvanan0916/BiteSync/blob/integration-yuvashri/frontend/STAGE_8B_INTEGRATION_PROGRESS_REPORT.md) · [Stage 8C Final Readiness Report](https://github.com/tamilvanan0916/BiteSync/blob/integration-yuvashri/frontend/STAGE_8C_FINAL_READINESS_REPORT.md)
