<div align="center">

# BiteSync
**Order Together. Save Together.**

![Team SPARKS](https://img.shields.io/badge/Team-SPARKS-633BBC)
![API](https://img.shields.io/badge/API-v0.7.0-00796B)
![Campus demo](https://img.shields.io/badge/Campus_demo-Simulated_catalog-D97706)

[How it works](#how-it-works) · [Architecture](#architecture) · [Run locally](#run-locally) · [Verification](#verification) · [Team](#team)

</div>

Two students want lunch from the same restaurant. One starts a group, the other joins with an eight-character code, and each adds their own food. Before anyone commits, **BiteSync shows each person what they owe and how much sharing the order could save them.**

> **Hackathon prototype** · The campus catalog, delivery fees and order completion are simulated. BiteSync never places a real order or collects payment.

## Why we built it

Campus orders often start in a group chat. Someone has to collect everyone's choices, check which deals apply, and explain why the bill adds up. Splitting everything equally can leave the student who ordered a snack paying for someone else's lunch. We wanted to keep the convenience of one cart while making each person's share easy to check.

### One cart, two different bills

Suppose both students would pay ₹30 for separate deliveries. Sharing one ₹30 delivery saves ₹30 between them, even before a combo applies.

| Member | Food | Solo estimate | Shared fee | Group total | Estimated saving |
|:--|--:|--:|--:|--:|--:|
| Asha | ₹120 | ₹150 | ₹15 | ₹135 | ₹15 |
| Ravi | ₹80 | ₹110 | ₹15 | ₹95 | ₹15 |
| **Together** | **₹200** | **₹260** | **₹30** | **₹230** | **₹30** |

These are illustrative fees. The API calculates in integer paise and assigns leftover paise deterministically. If an estimate is negative, the UI shows it.

## How it works

1. **Start a group.** Pick a campus restaurant and share the join code. Each participant gets a separate member session.
2. **Build the cart.** The server records who added each item and saves its price. Members can remove their own items.
3. **Find a deal.** FP-Growth finds items that frequently appear together in synthetic baskets. A restaurant partner reviews a suggestion, sets the price and activates the offer. Students can apply an eligible combo to a matching cart.
4. **Check the split.** Checkout shows the original split and the server's discounted totals. A partner cannot change a combo price while an open group is using it.
5. **Finalize.** The owner closes the group. SQLite preserves the itemized bill and applied offer so later edits cannot change the receipt.

## Architecture

```mermaid
flowchart TD
    S[Student portal] -->|Member session| C[React + Vite]
    P[Partner dashboard] -->|Partner key| C
    C -->|HTTP via Axios| A[FastAPI v0.7.0]
    A --> G[Groups and shared cart]
    A --> R[Combo review and analytics]
    B[Synthetic baskets] --> F[FP-Growth]
    F --> R
    R -->|Active offers| M[Cart matching]
    G --> M
    M --> D[Bill splitting and finalization]
    G --> DB[(SQLite)]
    R --> DB
    D --> DB
    A --> K[Catalog service]
    K --> DB
    K -. optional read-only .-> X[Swiggy MCP · disconnected]
```

The React adapter translates API fields for both portals. Checkout reads the base bill from `/split` and the discounted bill from `/combo-savings` under `/api/groups/{id}`. FastAPI owns both calculations. The local demo runs one worker because rate limits and some session state live in memory.

## Run locally

Use PowerShell, Python 3.12 or 3.13, Node.js 22+ and npm. If this checkout already contains both the integrated frontend and v0.7.0 backend, skip the clone step.

**Starting from GitHub** · The default branch is an early skeleton. These commands use the integrated UI and check out the matching backend in a separate folder.

```powershell
git clone -b integration-yuvashri https://github.com/tamilvanan0916/BiteSync.git BiteSync
cd BiteSync
git worktree add --detach ../BiteSync-api origin/feature/smart-combo-backend
```

**Terminal 1** · From the BiteSync root, use `cd backend` for a combined checkout or the first line below for the two-folder setup.

```powershell
cd ../BiteSync-api/backend
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m app.cli --check-config
.\.venv\Scripts\python.exe -m app.cli --seed
$env:BITESYNC_PARTNER_API_KEY = [guid]::NewGuid().ToString("N")
.\.venv\Scripts\python.exe -m app.server
```

Use `py -3.12` if needed. Open [API docs](http://127.0.0.1:8000/docs). For the partner demo, copy the generated key before starting the server with `Set-Clipboard $env:BITESYNC_PARTNER_API_KEY` and paste it into the dashboard. Keep it out of frontend files.

**Terminal 2** · From the BiteSync root, connect the UI to the local API.

```powershell
cd frontend
npm ci
$env:VITE_API_BASE_URL = "http://127.0.0.1:8000"
$env:VITE_USE_MOCK = "false"
npm run dev
```

Open [BiteSync](http://127.0.0.1:5173). Use the numeric loopback address in both terminals. Set `VITE_USE_MOCK=true` for a standalone UI walkthrough.

## Verification

| Check | Run from | Command | Team-reported results |
|---|---|---|---|
| API and billing | backend | `.\.venv\Scripts\python.exe -m pytest -q` | 252 passed |
| UI and integration | frontend | `npm test` | 43 passed |
| Production bundle | frontend | `npm run build` | Passed |

**Demo checklist** · Create a group in one browser profile and join in another. Add different items, compare the displayed shares with the group total, then finalize as owner. Confirm the bill stays fixed. For Smart Combo, run partner analysis and activate an offer before testing a matching cart. Seeding the menu alone does not demonstrate approval.

[Deployment guide for Render and Vercel](https://github.com/tamilvanan0916/BiteSync/blob/776a27f/README.md#free-deployment-0month-render-free--vercel-hobby)

**Scope** · Live deployment and Swiggy authorization remain pending. Coupon lookup is unavailable in simulated mode. The optional adapter is read-only. Payments, real fulfillment and live tracking are outside this demo.

## Team

| Team SPARKS | Contributions |
|---|---|
| [Yuvashri N](https://github.com/Yuvashri2516) | Designed and built the React ordering experience, shared cart, split and savings views. Connected group sessions and finalized bills to FastAPI and built the initial Smart Combo matching, partner approval and analytics flows. |
| [Tamilvanan G](https://github.com/tamilvanan0916) | Built the FastAPI and SQLite backend, billing engine, FP-Growth service, partner controls and read-only catalog adapter. Completed the live Smart Combo UI integration, integration tests and readiness documentation. |

Both contributors worked on the handoff between the student and partner interfaces and the API.

[Smart Combo API contract](https://github.com/tamilvanan0916/BiteSync/blob/feature/smart-combo-backend/docs/SMART_COMBO_API_CONTRACT.md) · [Integration report](https://github.com/tamilvanan0916/BiteSync/blob/integration-yuvashri/frontend/STAGE_8B_INTEGRATION_PROGRESS_REPORT.md) · [Readiness report](https://github.com/tamilvanan0916/BiteSync/blob/integration-yuvashri/frontend/STAGE_8C_FINAL_READINESS_REPORT.md)
