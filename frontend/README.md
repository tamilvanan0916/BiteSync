# BITESYNC — Order Together. Save Together.

TEAM SPARKS · Swiggy Food for Thought Challenge 2.0
Vel Tech High Tech Dr. Rangarajan Dr. Sakunthala Engineering College, Chennai
Frontend developer — Yuvashri N · Backend developer — Tamilvanan G

BITESYNC helps students share campus food deliveries while keeping individual choices and costs visible. The private prototype models how pooled orders affect basket size and estimated delivery savings. It places no real orders and handles no payments.

## Run locally

Use Node 24 and npm from the frontend directory. Run npm install, then npm run dev. Open http://127.0.0.1:5173. Vite binds to loopback and requires that port. Mock mode is the default. The example environment file documents both settings. Keep local overrides in .env and keep credentials out of Vite.

## Demo walkthrough

1. Select campus, explore restaurants, filter by budget, cuisine, vegetarian kitchens or offers, and open a menu. The dashboard shows the current group and recent checkouts.
2. Create a group at Avadi Dum Biryani House. Pick a collection point and a limit up to ten. Copy the cart code. Use Join Group in the same browser tab to add another student. Codes and history use localStorage on this origin only. Use one tab at a time.
3. Use Ordering as to choose a diner. Add one paneer biryani for one person and one chicken biryani for the other. Use the cart to edit quantities. The group is bound to its restaurant.
4. Select GROUP40 and the default item method, or try equal split. Changes reset readiness. Mark each participating diner ready, switch back to the host and review. Confirm the simulation and advance through delivery.
5. Savings shows confirmed local activity, monthly totals, frequency and member contributions. Resume unfinished groups there. No sample orders are counted.

## How the bill works

Amounts use integer paise. Multiply each unit price by quantity and sum per diner. Ignore empty members. Divide simulated delivery equally. Allocate discounts in proportion to food subtotals. For each allocation floor the exact shares, then distribute remaining paise by descending fractional remainder, breaking ties by join order. Equal mode allocates the final total with equal weights. Taxes are unavailable.

For ₹149 and ₹174, the ₹40 discount divides into ₹18.45 and ₹21.55. Add ₹15 delivery each for ₹145.55 and ₹167.45. The group pays ₹313 versus an assumed ₹383 separately with ₹30 delivery each and no individual discounts. The ₹70 difference is illustrative. Actual Swiggy savings are unavailable.

## Architecture

- React 18, Vite, React Router, Context, Lucide, CSS and Axios. Native meters show monthly spending.
- src/main.jsx mounts the router. src/App.jsx owns context, navigation, discovery, menus and forms. src/Checkout.jsx renders carts, contributions, review, tracking and analytics.
- src/services/orders.js implements immutable local changes using src/utils/billSplit.js. src/data contains the starter catalog. public holds local Unsplash images identified by the corresponding starter data IDs. Photos are illustrative. The starter mockService supplies timeline labels.
- src/services/backend.js handles the FastAPI transport and DTO mapping. src/services/api.js provides configuration and error normalization.
- tests contains Vitest and React Testing Library checks. Run npm test, npm run build and optionally npm run preview for the production bundle on loopback port 4173. Use port 5173 for backend CORS.

## Backend handoff

Target the implemented origin/backend API contract v0.6.0. Set VITE_USE_MOCK=false and VITE_API_BASE_URL=http://127.0.0.1:8000 in .env and restart Vite. Start FastAPI separately. The browser contacts only FastAPI for ordering data. Any future Swiggy MCP connection belongs behind FastAPI.

The adapter requests a demo session for campus and catalog reads. Create and join supply member tokens for group operations. Prices never enter item mutation requests. Refresh cart fetches group details and authoritative split totals. Backend availability, error messages and session failures surface without a local fallback. Tokens are held in memory. Reloading loses membership access. Use separate browser sessions for different members. The current server uses proportional delivery shares and simulated inventory. Finalization closes a group only.

Backend mode lacks invitation preview, readiness, coupons, equal split, shared collection point, history and tracking. Collection point is local to the creator. Remove a whole line and add again to reduce backend quantities. Catalog photos in backend mode are placeholders. There is no cross-tab synchronization or automatic cart refresh. Backend connectivity still needs an end-to-end check with Tamilvanan's running service.
