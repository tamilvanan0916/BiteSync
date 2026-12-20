# BiteSync

**Order Together. Save Together.**

BiteSync is a campus-focused collaborative food discovery and group-order coordination prototype for a hackathon. Students browse a local simulated campus catalog, create or join anonymous food groups via 8-character join codes, coordinate shared cart items, view exact integer-paise bill splits with clearly labelled illustrative savings, and finalize immutable bill snapshots.

**Team SPARKS**
- **Tamilvanan G:** Backend and future Swiggy MCP integration
- **Yuvashri N:** Frontend and UI/UX

## Current Status

Backend MVP implementation is complete through **Stage 6C** (`FastAPI` app version `0.6.0`, SQLite schema version `5`, `220` passing tests):
- Config validation, safe single-worker server launcher, and explicit simulated catalog seed CLI.
- In-memory hash-only demo sessions (`X-Demo-Token`) and database-backed anonymous group sessions (`X-Member-Token`).
- Local simulated campus, restaurant search, and paginated/veg-only menu APIs behind a `CatalogProvider` protocol boundary.
- Anonymous group creation, join (with hashed per-code failure rate limiting), owner-only join-code visibility, atomic leave, cart add/merge (up to 50) / delete (item owner only), live & snapshot bill splitting, illustrative savings estimates, and atomic owner-only finalization (`OPEN -> CLOSED`).
- Security hardening: `16 KiB` bounded JSON request-body size guard (`413 PAYLOAD_TOO_LARGE`), `X-Content-Type-Options: nosniff` (including unexpected `500` responses), exact loopback CORS, strict Pydantic `extra="forbid"` schemas, and redacted errors/logs.

## Architecture Overview

```text
backend/
  app/
    api/          FastAPI dependencies and HTTP routes (health, demo-session, campuses, catalog, groups)
    core/         Config, host validation, errors, logging, security, join codes, rate limiter
    db/           SQLAlchemy 2.x base, 8 domain ORM models, WAL/BEGIN IMMEDIATE sessions, explicit seed helper
    schemas/      Strict Pydantic v2 request/response DTOs
    services/     Demo sessions, CatalogProvider (simulated), pure split engine, group lifecycle
    swiggy/       Placeholder package only (empty __init__.py; no MCP client yet)
    cli.py        --check-config (side-effect-free) and --seed (explicit simulated catalog seed)
    main.py       create_app() factory, CORS, nosniff, 16 KiB JSON body guard, exception handlers
    server.py     Safe single-worker local Uvicorn launcher (python -m app.server)
  run.py          Phase 3 bind-address validator only (kept unchanged; does not start a server)
  tests/          Unit and integration test suite (isolated tmp_path databases)
docs/
  api-contract.md Implemented REST API contract
  decisions.md    Approved project decisions and open items
```

## Prerequisites & Backend Setup (Windows PowerShell)

- Python **3.12** (3.11+ recommended)
- All commands run from `D:\BiteSync\backend`:

```powershell
cd D:\BiteSync\backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Configuration

Copy `backend/.env.example` to `backend/.env` if customizing settings (never commit `.env`).
Precedence: **process environment > dotenv file > defaults**.

- `BITESYNC_ENV_FILE` is read only from the process environment (never from `.env`):
  - unset: loads `backend/.env` if present
  - empty string (`""`): disables dotenv loading
  - path: loads that UTF-8 file (relative paths resolve against `backend/`)
- `BITESYNC_HOST`: default `127.0.0.1` (**exact `127.0.0.1` only**; `localhost`, `0.0.0.0`, IPv6, and hostnames are refused)
- `BITESYNC_PORT`: default `8000` (allowed range `1024–65535`)
- `BITESYNC_FRONTEND_ORIGIN`: default `http://127.0.0.1:5173` (provisional; exact `http://127.0.0.1:<1024-65535>`)
- `BITESYNC_DATABASE_PATH`: default `./data/bitesync.db` (relative paths resolve inside `backend/`; `:memory:` rejected)
- `BITESYNC_SWIGGY_TOKEN_DIR`: optional path outside the repository root (not used until a future MCP stage)
- `BITESYNC_MAX_GROUP_SIZE`: default `10` (range `1–10`)
- `BITESYNC_SHARED_CHARGE_SIMULATED_PAISE`: default `3000` (₹30)
- `BITESYNC_SOLO_FEE_ASSUMED_PAISE`: default `3000` (₹30)
- `BITESYNC_DEMO_SESSION_TTL_SECONDS`: default `7200` (range `60–86400`)
- `BITESYNC_DEMO_SESSION_MAX_ACTIVE`: default `50` (range `1–500`)
- `BITESYNC_RATE_LIMIT_HEALTH_PER_MIN`: default `60`
- `BITESYNC_RATE_LIMIT_DEMO_SESSION_PER_MIN`: default `10`

## Operational Workflow

Run from `D:\BiteSync\backend`:

1. **Validate configuration (side-effect-free, no DB/dirs/sockets):**
   ```powershell
   .\.venv\Scripts\python.exe -m app.cli --check-config
   ```
2. **Explicitly initialize schema and seed the local simulated catalog (idempotent, never overwrites edits):**
   ```powershell
   .\.venv\Scripts\python.exe -m app.cli --seed
   ```
3. **Start the backend server (exact `127.0.0.1`, configured port, single worker, never auto-seeds):**
   ```powershell
   .\.venv\Scripts\python.exe -m app.server
   ```
   (When `.venv` is activated, `python -m app.cli --check-config`, `python -m app.cli --seed`, and `python -m app.server` work identically.)

- **Backend base URL:** `http://127.0.0.1:8000` (never `localhost`).
- **Interactive OpenAPI docs:** `http://127.0.0.1:8000/docs` and `http://127.0.0.1:8000/openapi.json`.
- **Single-worker limitation:** demo sessions and rate limits live in process memory (`single_worker_only: true`). Restarting clears demo sessions and rate-limit windows.
- `run.py` remains the Phase 3 bind-address validator only and does **not** start Uvicorn.

## Local Simulated Catalog & Core Workflows

- **Simulated catalog (`data_source: "simulated"`):** `seed_simulated_catalog()` inserts 1 campus (`campus_main_01`), 4 open restaurants (`rest_sim_01`–`rest_sim_04`), and 18 menu items (`item_sim_0101`–`item_sim_0404`, API `swiggy_item_id` values `sim_item_0101`–`sim_item_0404`). No automatic seeding happens on import, `--check-config`, or server startup.
- **Authentication & token lifecycle:**
  - `POST /api/demo-session` issues a 256-bit CSPRNG `X-Demo-Token` (2h TTL, in-memory SHA-256 digest only) required for catalog browsing (`/api/campuses`, `/api/restaurants/search`, `/api/restaurants/{restaurant_id}/menu`).
  - `POST /api/groups` and `POST /api/groups/join` issue 256-bit CSPRNG `X-Member-Token` tokens (24h TTL, SHA-256 digest stored in SQLite) required for all `/api/groups/{group_id}*` routes. Tokens are returned once with `Cache-Control: no-store`.
- **Groups, cart, bill splitting & finalization:**
  - Owners create an `OPEN` group and share its 8-character join code outside the app (no public group listing). Only owners see `join_code` via `GET /api/groups/{group_id}`.
  - Active members add server-priced items (`swiggy_item_id`, `quantity` 1–50; duplicate member+item merges atomically up to 50 while preserving original price snapshots) and may delete only their own items.
  - Members inspect live proportional splits (`GET /split`) and illustrative savings (`GET /savings`) using exact integer-paise largest-remainder allocation with earliest `join_order` tie-breaking. Empty-cart members are excluded with `"Not counted – No items in cart"`.
  - Owners atomically finalize non-empty `OPEN` groups (`POST /finalize`), persisting immutable `bill_splits` / `bill_split_lines` snapshots and transitioning the group to `CLOSED`.

## Savings Disclaimers

All fees and savings in this MVP are illustrative, not live Swiggy quotes:
- `"Simulated shared delivery charge – ₹30"` (`shared_charge_source: "simulated"`, default `3000` paise)
- `"Assumed solo delivery fee – ₹30 (not a Swiggy quote)"` (`solo_fee_source: "assumption"`, default `3000` paise)
- `"Estimated"` (`estimated: true`) — negative estimated savings are displayed verbatim and never clamped to zero
- `"Actual savings unavailable"` (`actual_savings_status: "not_available"`)
- `"Not a live Swiggy order"`

## Testing

Run from `D:\BiteSync\backend`:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Tests run against isolated `tmp_path` SQLite databases and include a session-wide artefact guard. The current verified baseline is **220 passed, 1 warning** (pre-existing `StarletteDeprecationWarning` from `fastapi.testclient` with `httpx`).

## Swiggy MCP Integration Status

These three layers are distinct and must not be conflated:
1. **Antigravity IDE Swiggy MCP setup:** Configured separately in the developer's Antigravity environment. The BiteSync backend cannot and does not reuse that connection.
2. **Backend MCP integration:** **Not implemented.** The `mcp` Python SDK is not installed in `backend/requirements.txt`, `backend/app/swiggy/` contains only an empty `__init__.py`, and the backend contains no OAuth client or MCP tool calls.
3. **Live Swiggy data availability:** **None.** All restaurant, menu, price, availability, and fee data currently served by BiteSync is local simulated/assumed data.

Real Swiggy checkout, real payments, real pooled delivery charges, real order placement, verified coupon/discount redemption, and live order tracking are **not implemented**.

## Privacy and Security

- This repository is private. Never commit `.env` files, tokens, credentials, database files, or personal account data.
- See [docs/api-contract.md](docs/api-contract.md) for the exact implemented REST contract and [docs/decisions.md](docs/decisions.md) for accepted decisions and open items.
