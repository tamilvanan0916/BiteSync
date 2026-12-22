<div align="center">

# BiteSync

**Order Together. Save Together.**

![Team SPARKS](https://img.shields.io/badge/Team-SPARKS-633BBC)
![API](https://img.shields.io/badge/API-v0.7.0-00796B)
![Backend Tests](https://img.shields.io/badge/backend%20tests-258%20passed-16a34a)
![Frontend Tests](https://img.shields.io/badge/frontend%20tests-43%20passed-16a34a)
![Campus Demo](https://img.shields.io/badge/campus%20demo-simulated%20catalog-D97706)

[Live Demo](#live-demo--deployment) · [Why we built it](#why-we-built-it) · [How it works](#how-it-works) · [Architecture](#architecture) · [Features](#key-features) · [Run locally](#run-locally) · [Deployment](#free-deployment-guide) · [Verification](#verification) · [Team](#team)

</div>

Two students want lunch from the same restaurant. One starts a group, the other joins with an eight-character code, and each adds their own food. Before anyone commits, **BiteSync shows each person what they owe and how much sharing the order could save them.**

> **Hackathon Prototype** · BiteSync is a campus-focused collaborative food discovery and group-order coordination prototype. The campus catalog (`SIMULATED_CATALOG`), delivery fees, Smart Combo baskets, and order completion are simulated. BiteSync never places a real order, collects payment, or provides live delivery tracking.

---

## Live Demo & Deployment

| Component | Platform (₹0/month) | Live URL | Notes |
|---|---|---|---|
| **Frontend** | Vercel Hobby | https://bitesync-beta.vercel.app | React/Vite SPA with deep-link rewrite (`frontend/vercel.json`), verified HTTP `200`. |
| **Backend API** | Render Free Web Service | https://bitesync-backend.onrender.com | FastAPI `v0.7.0`, single worker (`workers=1`), ephemeral `/tmp/bitesync.db`. |
| **Health Check** | Render Free Web Service | https://bitesync-backend.onrender.com/api/health | Verified HTTP `200` (`status: "ok"`, `db_ready: true`, `swiggy_connected: false`, `pooled_ordering_available: false`). |
| **OpenAPI Docs** | Render Free Web Service | https://bitesync-backend.onrender.com/docs | Interactive API documentation (`openapi_enabled: true`). |

> **Live Demo Notes:**
> - **Simulated data only:** The catalog is `SIMULATED_CATALOG`, and **live Swiggy MCP integration is NOT connected** (`swiggy_connected: false`, `backend_connected: false`, coupons `UNAVAILABLE`).
> - **Free-tier behavior:** Render Free spins down after inactivity (~30–60s cold start on the first request after idle), and its ephemeral `/tmp/bitesync.db` storage resets runtime groups and manually seeded synthetic baskets on restarts or redeploys (`app.cli --seed` restores the simulated catalog on boot). See the [Free Deployment Guide](#free-deployment-guide) for details.

---

## Why we built it

Campus orders often start in a group chat. Someone has to collect everyone's choices, check which deals apply, and explain why the bill adds up. Splitting everything equally can leave the student who ordered a snack paying for someone else's lunch. We wanted to keep the convenience of one cart while making each person's share easy to check.

### One cart, two different bills

Suppose both students would pay ₹30 for separate deliveries. Sharing one ₹30 delivery saves ₹30 between them, even before a combo applies.

| Member | Food | Solo estimate | Shared fee | Group total | Estimated saving |
|:--|--:|--:|--:|--:|--:|
| Asha | ₹120 | ₹150 | ₹15 | ₹135 | ₹15 |
| Ravi | ₹80 | ₹110 | ₹15 | ₹95 | ₹15 |
| **Together** | **₹200** | **₹260** | **₹30** | **₹230** | **₹30** |

These are illustrative fees, not Swiggy quotes. The API calculates in integer paise and assigns leftover paise deterministically using largest-remainder allocation with earliest `join_order` tie-breaking. If an estimated saving is negative, the UI displays it verbatim instead of clamping it to zero.

---

## How it works

1. **Start a group.** Pick a campus restaurant and share the eight-character join code. Each participant receives a separate anonymous member session (`X-Member-Token`).
2. **Build the cart.** The server records who added each item and saves its price snapshot. Members can remove only their own items.
3. **Find a deal.** FP-Growth finds items that frequently appear together in synthetic baskets. A restaurant partner reviews a suggestion, sets the price, and activates the offer. Students can apply an eligible combo to a matching cart.
4. **Check the split.** Checkout reads the pre-combo base bill from `/split` and the authoritative discounted bill from `/combo-savings`. A partner cannot change a combo price while an open group is using it (`409 INVALID_STATE_TRANSITION`).
5. **Finalize.** The owner closes the group (`OPEN → CLOSED`). SQLite preserves the immutable itemized bill and applied offer snapshot so later edits cannot change the receipt.

---

## Architecture

![Student and partner portals connect to FastAPI for catalog browsing, shared carts, combo approval and billing. SQLite stores the results.](docs/architecture.svg)

*Static architecture diagram (preserved from `main`): catalog browsing also uses short-lived anonymous demo sessions (`X-Demo-Token`), while group endpoints require `X-Member-Token` and partner routes require an isolated `X-Partner-Key`. Swiggy MCP stays read-only and disconnected (dashed arrow).*

| Layer | Verified Technologies | Responsibilities |
|---|---|---|
| **Frontend** | React (`^18.3.1`), Vite (`^6.0.6`), JavaScript, Axios (`^1.7.9`), React Router DOM (`^7.1.1`), Recharts (`^2.15.0`), Lucide React (`^0.468.0`), Tailwind CSS (`^3.4.17`), Vitest (`^2.1.8`) | Student discovery, group cart & checkout UI, Partner Smart Combo dashboard, API adapter (`src/combos/apiAdapter.js`), live/mock mode switching (`VITE_USE_MOCK`), `Asia/Kolkata` operating-hours helper. |
| **Backend** | Python `3.12` (`3.12.10` pinned), FastAPI (`0.141.1`), Uvicorn (`0.53.0`), Pydantic (`2.13.5`), `pydantic-settings` (`2.15.0`), SQLAlchemy (`2.0.44`), SQLite, `mlxtend` (`0.25.0`), HTTPX (`0.28.1`), `python-dotenv` (`1.0.1`), `pytest` (`9.2.0`), `mcp` (`1.30.0`) | Strict typed REST API (`v0.7.0`, `41/41` typed OpenAPI operations), WAL/`BEGIN IMMEDIATE` SQLite persistence (`8` core domain tables + `schema_meta` + `9` additive Smart Combo tables), pure integer-paise split engine, FP-Growth combo mining, auth/rate limiting, `16 KiB` JSON body limit, `X-Content-Type-Options: nosniff`, and read-only Swiggy MCP adapter. |

### Frontend ↔ Backend Integration

- **Adapter & Billing Separation:** The React adapter (`frontend/src/combos/apiAdapter.js`) translates backend DTO fields (`items`, `original_price_paise`, `combo_price_paise`, `savings_paise`, `recommended_group_size`, `meal_period`, and uppercase statuses) for both portals and preserves both `menu_item_id` and `swiggy_item_id`. Checkout reads `/split` for the base bill and `/combo-savings` under `/api/groups/{id}` for authoritative post-combo totals — FastAPI owns both calculations with zero client-side discount math.
- **Auth Headers:**
  - `X-Demo-Token`: issued by `POST /api/demo-session` for catalog reads and `ACTIVE` combo browsing.
  - `X-Member-Token`: issued by `POST /api/groups` and `POST /api/groups/join` for group-scoped cart, combo, split, finalization, and completion endpoints.
  - `X-Partner-Key`: sent separately by the Partner dashboard only (entered at runtime, never embedded in frontend source code) for FP-Growth analysis, combo management, and analytics routes.
- **Single-Worker Runtime:** Demo sessions and rate limits live in process memory (`workers=1`).
- **CORS & Host Rules:** Local development enforces exact `127.0.0.1` loopback (`http://127.0.0.1:8000` ↔ `http://127.0.0.1:5173`, `allow_credentials=False`, never `localhost`). Public hosting uses opt-in `BITESYNC_ALLOW_PUBLIC_DEPLOY=true` (default `false`) to allow `0.0.0.0` bind and an exact `https://<hostname>` origin.

---

## Key Features

Implemented and verified across `feature/smart-combo-backend` and `integration-yuvashri`:

1. **Restaurant and menu discovery (simulated campus catalog)** — Campus listing, restaurant search, and paginated/veg-only menu APIs backed by `SIMULATED_CATALOG`, plus dish search, category filter chips, matched local food photos / SVG fallbacks, and illustrative `Asia/Kolkata` operating hours (including midnight-crossing windows).
2. **Anonymous group creation** — Students create `OPEN` groups without accounts, receiving a one-time 256-bit CSPRNG `X-Member-Token` (stored as a SHA-256 digest in SQLite).
3. **Eight-character group joining codes** — CSPRNG join codes shared outside the app, protected by hashed per-code failure rate limiting; only group owners can view the join code.
4. **Shared group cart coordination** — Server-priced item additions (quantities `1–50`, merging duplicates per member atomically up to `50` while preserving price snapshots) and item-owner-only removal.
5. **Integer-paise bill splitting** — Exact integer-paise largest-remainder delivery-fee allocation with earliest `join_order` tie-breaking.
6. **Smart Combo recommendations using FP-Growth** — Frequent itemset mining and association-rule generation via `mlxtend` FP-Growth over synthetic order baskets, with restaurant-scoped recommendations and cart matching.
7. **Combo price-lock protection** — Blocks partner price edits (`PATCH /api/combos/{combo_id}/price` → `409 INVALID_STATE_TRANSITION`) while a combo is applied to any `OPEN` group.
8. **Partner authentication and combo approval workflow** — Isolated `X-Partner-Key` authentication protecting analysis, creation, pricing, naming, review submission, approval, rejection, activation, and pausing (`RECOMMENDED → PENDING_REVIEW → APPROVED → ACTIVE` / `PAUSED` / `REJECTED` / `EXPIRED`).
9. **Group finalization and immutable bill snapshots** — Atomic owner-only transition (`OPEN → CLOSED`) persisting immutable `bill_splits`, `bill_split_lines`, and `group_combo_snapshots`, plus idempotent simulated completion recording.
10. **Analytics endpoints** — Partner-authenticated `/api/analytics/{overview,restaurants,meal-periods,group-sizes}` with UTC expiry-aware status aggregation.
11. **Read-only Swiggy MCP adapter with simulated fallback** — Strict `4`-tool read-only allowlist (`16` mutating/PII/payment/order/tracking tools blocked) with automatic fallback to `SIMULATED_CATALOG` / `UNAVAILABLE`.
12. **Responsive Student and Partner interfaces** — Verified across `1280×800`, `430×932`, `390×844`, and `375×812` viewports with accessible `:focus-visible` outlines, single-row mobile nav, and standalone mock-mode fallback (`VITE_USE_MOCK=true`).

---

## GitHub Branches

Work is intentionally preserved across separate branches without merging into `main`:

| Purpose | Branch | Link | Notes |
|---|---|---|---|
| **Backend (latest)** | `feature/smart-combo-backend` | https://github.com/tamilvanan0916/BiteSync/tree/feature/smart-combo-backend | Smart Combo `v0.7.0` backend, Stage 7G fixes, Stage 8A docs, `render.yaml`, `backend/.python-version` (`3.12.10`), opt-in Render Free deploy config, and `258` passing tests. |
| **Integrated frontend (latest)** | `integration-yuvashri` | https://github.com/tamilvanan0916/BiteSync/tree/integration-yuvashri | React frontend integrated with FastAPI `v0.7.0`, enriched restaurant/menu cards, `Asia/Kolkata` operating hours, `frontend/vercel.json`, `43` passing tests, and `2,086`-module production build. |
| **Original frontend** | `frontend-yuvashri` | https://github.com/tamilvanan0916/BiteSync/tree/frontend-yuvashri | Yuvashri's original frontend UI/UX branch. **Does not contain the later Stages 8B–8C backend integration changes.** |
| **Original backend checkpoint** | `backend` | https://github.com/tamilvanan0916/BiteSync/tree/backend | Pre-Smart-Combo backend checkpoint (Phases 5–6). |
| **Baseline** | `main` | https://github.com/tamilvanan0916/BiteSync/tree/main | Initial Phase 3 skeleton plus baseline `README.md` and `docs/architecture.svg`. |
| **Documentation update** | `docs/readme-final-status` | https://github.com/tamilvanan0916/BiteSync/tree/docs/readme-final-status | Unified README and `docs/architecture.svg` prepared for review. |

---

## Run locally

Use Windows PowerShell, **Python 3.12** (`3.12.10` pinned in `backend/.python-version`), **Node.js 22+**, and **npm**.

**Starting from GitHub** · The default `main` branch holds the early skeleton. Clone the integrated UI and attach the matching backend in a separate worktree:

```powershell
git clone -b integration-yuvashri https://github.com/tamilvanan0916/BiteSync.git BiteSync
cd BiteSync
git worktree add --detach ../BiteSync-api origin/feature/smart-combo-backend
```

**Terminal 1 — Backend** (from `BiteSync` root; use `cd backend` if using a combined checkout):

```powershell
cd ../BiteSync-api/backend
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m app.cli --check-config
.\.venv\Scripts\python.exe -m app.cli --seed
$env:BITESYNC_PARTNER_API_KEY = [guid]::NewGuid().ToString("N")
Set-Clipboard $env:BITESYNC_PARTNER_API_KEY
.\.venv\Scripts\python.exe -m app.server
```

Open [API docs](http://127.0.0.1:8000/docs). Paste the copied partner key directly into the Partner dashboard (never store it in frontend files). `backend/run.py` is the Phase 3 bind-address validator only and does **not** start a server.

> **Pytest database path tip:** Default `.env.example` sets `BITESYNC_DATABASE_PATH=./data/bitesync.db` (relative to `backend/`). Two isolation tests assert that `backend/data/` does not exist during test runs. To keep `258/258` tests green alongside a seeded local DB, set `BITESYNC_DATABASE_PATH` in an untracked `backend/.env` (UTF-8 without BOM) to an absolute path outside `backend/data/`.

Key documented backend variables (`backend/.env.example`, precedence: **process env > dotenv > defaults**):
- `BITESYNC_ALLOW_PUBLIC_DEPLOY=false` *(default loopback-only; set `true` only on Render)*
- `BITESYNC_HOST=127.0.0.1` · `BITESYNC_PORT=8000` (`1024–65535`) · `BITESYNC_FRONTEND_ORIGIN=http://127.0.0.1:5173`
- `BITESYNC_DATABASE_PATH=./data/bitesync.db` · `BITESYNC_MAX_GROUP_SIZE=10`
- `BITESYNC_SHARED_CHARGE_SIMULATED_PAISE=3000` · `BITESYNC_SOLO_FEE_ASSUMED_PAISE=3000`
- `BITESYNC_SWIGGY_TOKEN_DIR=` *(must remain outside the repository if ever configured)*
- `BITESYNC_ENV_FILE` *(process env only: unset loads `backend/.env`; empty string disables dotenv)*

Optional isolated Smart Combo E2E demo (from `backend/`):

```powershell
.\.venv\Scripts\python.exe scripts\run_smart_combo_demo.py --db-path <path-outside-backend-data>
```

**Terminal 2 — Frontend** (from `BiteSync` root):

```powershell
cd frontend
npm ci
$env:VITE_API_BASE_URL = "http://127.0.0.1:8000"
$env:VITE_USE_MOCK = "false"
npm run dev
```

Open [BiteSync](http://127.0.0.1:5173). Use `127.0.0.1` (not `localhost`) in both terminals. Set `VITE_USE_MOCK=true` (or omit overrides) for standalone mock mode.

---

## Free Deployment Guide

BiteSync is deployed on **strict ₹0/month** hackathon hosting: **Render Free Web Service** (backend) and **Vercel Hobby** (frontend). **No paid plans, paid databases, or paid persistent disks are used.**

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
  - `BITESYNC_FRONTEND_ORIGIN=https://<your-vercel-app>.vercel.app` *(exact lowercase HTTPS origin, no trailing slash or wildcard)*
  - `BITESYNC_PARTNER_API_KEY=<random-secret-16-plus-chars>`
  - `BITESYNC_SWIGGY_MCP_ENABLED=false`

### Frontend — Vercel Hobby
- **Branch:** `integration-yuvashri` · **Root Directory:** `frontend` · **Framework:** Vite
- **Install Command:** `npm ci` · **Build Command:** `npm run build` · **Output:** `dist`
- **SPA Routing:** `frontend/vercel.json` rewrites `/(.*)` → `/index.html` so deep links refresh cleanly.
- **Required Vercel environment variables:**
  - `VITE_API_BASE_URL=https://<your-render-service>.onrender.com` *(trailing slashes are trimmed safely)*
  - `VITE_USE_MOCK=false` *(set `true` for standalone backend-free mock mode)*

### Free-Tier Limitations & Manual Synthetic-Basket Seeding
- **Cold starts:** Render Free spins down after inactivity; the first request after idle may take ~30–60 seconds to wake.
- **Ephemeral SQLite database:** Render Free has no persistent disk. `/tmp/bitesync.db` is wiped on every restart, redeploy, or spin-down. `app.cli --seed` restores the simulated campus catalog (`1` campus, `4` restaurants, `18` menu items) on boot, while runtime groups and finalized orders are temporary.
- **In-memory state:** Demo sessions (`X-Demo-Token`) and rate-limit windows live in single-worker process memory (`workers=1`) and reset on restart.
- **512 MB RAM limit:** Render Free provides `512 MB RAM`; `mlxtend` FP-Growth (`numpy`/`scipy`/`pandas`/`scikit-learn`) should be monitored for memory pressure during heavy analysis runs.
- **Manual synthetic baskets (never auto-run at startup):** To populate `1,600` synthetic baskets for the Partner FP-Growth demo inside a running Render Shell (remembering restarts erase them):

```bash
python -c "from app.core.config import load_settings; from app.db.combo_models import init_combo_db; from app.db.session import create_session_factory, create_sqlite_engine; from app.services.synthetic_data_service import generate_synthetic_baskets; s=load_settings(); e=create_sqlite_engine(s.database_path); init_combo_db(e); print(generate_synthetic_baskets(create_session_factory(e), seed=42, baskets_per_restaurant=400)); e.dispose()"
```

---

## Verification

| Check | Run from | Command | Verified Result |
|---|---|---|---|
| **Backend (`pytest`)** | `backend/` | `.\.venv\Scripts\python.exe -m pytest -q` | **`258 passed`**, `1` pre-existing warning (`StarletteDeprecationWarning` from `fastapi.testclient` with `httpx`). |
| **Frontend (`vitest run`)** | `frontend/` | `npm test` | **`43 passed`** across `7` test files (`33` existing + `5` Stage 8B integration + `5` `Asia/Kolkata` operating-hours tests). |
| **Production build** | `frontend/` | `npm run build` | **Passed** (`2,086` modules transformed, exit code `0`). |
| **Browser walkthroughs** | Live UI | Desktop & mobile | Verified `1280×800`, `430×932`, `390×844`, and `375×812` across Student & Partner workflows (no horizontal overflow, `0` console errors); Vercel public deep-link reloads verified HTTP `200`. |

**Demo checklist** · Create a group in one browser tab/profile and join in another using the eight-character code. Add different items, compare each member's share with the group total, then finalize as owner and verify the bill stays locked. For Smart Combo, run partner analysis and activate an offer before testing a matching cart (seeding the menu alone does not demonstrate approval).

### Project Status

- **Development:** Completed
- **Backend Tests:** `258` Passed (`1` pre-existing deprecation warning)
- **Frontend Tests:** `43` Passed (`7` test files)
- **Production Build:** Passed (`2,086` modules)
- **Stage 8C:** READY FOR SUBMISSION
- **Live Deployment:** Live (Vercel Hobby + Render Free)
- **Live Swiggy MCP:** NOT CONNECTED / Pending Authorization

---

## Swiggy MCP Integration Status

| Property | Current Value |
|---|---|
| **Live Swiggy MCP backend connection** | **NOT CONNECTED** |
| **Active catalog** | **`SIMULATED_CATALOG`** |
| **`backend_connected` / `swiggy_connected`** | **`false`** |
| **`pooled_ordering_available`** | **`false`** |
| **Live coupon availability** | **`UNAVAILABLE`** |
| **OAuth 2.1 + PKCE authorization** | **Pending** |

The backend includes an `mcp==1.30.0`-based read-only adapter and strict allowlist allowing only `search_restaurants`, `search_menu`, `get_restaurant_menu`, and `fetch_food_coupons` while permanently blocking `16` cart-mutation, address, payment, order-placement, personal-history, tracking, and error-reporting tools.

Live authorization and connection are **not completed**: the backend cannot reuse an IDE or ChatGPT Swiggy MCP connection, no `BITESYNC_SWIGGY_*` tokens are configured, and interactive **OAuth 2.1 Authorization Code + PKCE (`S256`)** authorization on a dedicated Swiggy test account remains pending. BiteSync does **not** serve live Swiggy restaurant data, live prices, real coupon redemption, payments, or order placement.

### Important Prototype Limitations

- **Illustrative delivery fees and savings:** Default shared (`₹30` / `3000` paise) and solo (`₹30` / `3000` paise) fees are simulated/assumed — never Swiggy quotes.
- **Simulated catalog & synthetic baskets:** Menus, prices, descriptions, campus locations, and `Asia/Kolkata` operating hours are illustrative demo data; Smart Combo FP-Growth runs use synthetic baskets (`1,600` baskets, `seed=42`).
- **No real orders, payments, or live tracking:** Finalization and simulated completion record local SQLite snapshots only.
- **Single-worker ephemeral cloud runtime:** In-memory demo sessions/rate limits and Render Free `/tmp/bitesync.db` reset on restarts.

---

## Team

| Team SPARKS | Contributions |
|---|---|
| **[Yuvashri N](https://github.com/Yuvashri2516)** | Designed and built the React ordering experience, shared cart, split and savings views, responsive UI styling, and the static architecture diagram (`docs/architecture.svg`). Connected group sessions and finalized bills to FastAPI and built the initial Smart Combo matching, partner approval, and analytics flows (original UI preserved on `frontend-yuvashri`). |
| **[Tamilvanan G](https://github.com/tamilvanan0916)** | Built the FastAPI `v0.7.0` and SQLite backend, integer-paise billing engine, FP-Growth service, partner controls, security hardening, and read-only Swiggy MCP adapter/allowlist. Completed the live Smart Combo UI integration, integration tests, enriched catalog/operating-hours UX, free-tier deploy config, and readiness documentation. |

Both contributors collaborated on the handoff and integration between the student/partner interfaces and the FastAPI API (`Stages 8A–8C`).

---

## Privacy, Security, and Documentation

- **Repository visibility:** Public (`https://github.com/tamilvanan0916/BiteSync`). Never commit `.env`, `.env.local`, API keys, OAuth tokens, credentials, database files, or personal account data.
- **Baseline documentation (on `main` & `docs/readme-final-status`):** [`docs/decisions.md`](docs/decisions.md) · [`docs/api-contract.md`](docs/api-contract.md) · [`docs/architecture.svg`](docs/architecture.svg)
- **Smart Combo & integration docs:** [Smart Combo API contract (v0.7.0)](https://github.com/tamilvanan0916/BiteSync/blob/feature/smart-combo-backend/docs/SMART_COMBO_API_CONTRACT.md) · [Stage 8A frontend handoff](https://github.com/tamilvanan0916/BiteSync/blob/feature/smart-combo-backend/docs/STAGE_8A_FRONTEND_HANDOFF.md) · [Stage 8B integration report](https://github.com/tamilvanan0916/BiteSync/blob/integration-yuvashri/frontend/STAGE_8B_INTEGRATION_PROGRESS_REPORT.md) · [Stage 8C readiness report](https://github.com/tamilvanan0916/BiteSync/blob/integration-yuvashri/frontend/STAGE_8C_FINAL_READINESS_REPORT.md)
