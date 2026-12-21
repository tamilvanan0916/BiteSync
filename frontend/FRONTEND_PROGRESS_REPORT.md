# BITESYNC frontend progress — 21 December 2026

Yuvashri N · TEAM SPARKS · frontend-yuvashri

## Delivered

Landing, student dashboard, restaurant discovery, categorized menus, create and join, collaborative cart, bill split, host review, simulated tracking and savings analytics. Demo activity persists in the same browser. No public deployment or real transaction.

The existing untracked starter was retained. Added src/main.jsx, src/App.jsx, src/Checkout.jsx, src/index.css, src/services/backend.js, src/services/orders.js, 31 local photos under public, tests/setupTests.js, tests/app.test.jsx, tests/backend.test.js, tests/live.test.jsx and both frontend documents. The contribution includes starter configuration, package manifest and lock, data, utilities and services.

npm install confirmed the existing React, React Router, Vite, Axios, Lucide, Recharts, Tailwind/PostCSS, Vitest, jsdom and Testing Library packages. The UI uses custom CSS and native meters. No new runtime dependency was needed.

## Verification

- npm test passed 7 tests across 3 files. Covered search and filtering, invite and capacity validation, cart ownership and quantities, empty diners, largest remainder, both splits, host review, tracking, scoped requests, session expiry, network failure and backend isolation.
- npm run build passed. npm run dev served 127.0.0.1 port 5173.
- Browser checks at 375 × 812 covered navigation, group creation and joining, two diners, GROUP40, readiness, review, confirmation, delivery and analytics. Verified ₹313 total, ₹145.55 and ₹167.45 shares and ₹70 estimated savings. No horizontal overflow detected on the checked mobile journey.
- Desktop checks at 1280 and 1440 included landing and discovery. Seven restaurant photos loaded and all 24 menu photos decoded. No console errors captured during the menu sweep.

## Pending with Tamilvanan

Use the origin/backend v0.6.0 contract and enable the frontend origin http://127.0.0.1:5173. Run the service on 127.0.0.1 port 8000. Follow README backend settings and verify catalog, two independent sessions, group refresh, item merge and deletion, split and finalize against FastAPI. Only mocked transport failures have been tested here.

Agree on the delivery allocation rule before presenting backend totals alongside demo totals. Confirm support for session recovery, collection points, readiness, offers, equal split, tracking and history before exposing those controls in backend mode. Provider integration remains server-side. No backend files changed.
