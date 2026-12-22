# Smart Combo Intelligence — frontend progress

TEAM SPARKS · Yuvashri N · 22 December 2026<br>
Branch integration-yuvashri, starting commit 8bab4ef. Local working changes only.

## Delivered

- Student discovery, search, diet, cuisine, restaurant, budget per diner, group size and meal filters, sorting, portion assignment, group creation and cart suggestions.
- Shared local offer review, editing, approval, activation, rejection, pause, reactivation and reset. Sample offers are explicitly simulated. Active offers must be paused before editing.
- Matching reserves canonical quantities in cart order. Only one pack applies. Coupon stacking, invalid variants, cross-restaurant lines, unknown charge changes and nonpositive savings are rejected. Unmatched items and ownership are retained. Apply and Undo reset readiness.
- Proportional matched-value discounts use integer paise and deterministic largest remainder. Item-wise mode preserves individual charges. Equal mode splits the discounted total, displaying attribution before equalization. Local delivery is fixed at ₹30 and incremental taxes are assumed zero.
- Seed 2516 creates 1,024 completed baskets across eight campus/restaurant combinations and separate solo/group strata. Two campuses and six restaurant menus are represented. Each stratum has 64 baskets. Existing pack purchases are excluded from organic analysis. The last sorted dish ID is the consequent for each distinct pair or triple.
- Partner filters, configurable thresholds, completed history, six interactive Recharts charts, adoption, repeat frequency and a business scenario calculator. GOV means food value after discounts, excluding delivery. Repeat frequency excludes local orders with no persistent customer ID. No causal business claims.
- Simulation stores review decisions and local group snapshots in the existing React context with browser persistence. With FastAPI configured it uses a separate sandbox key. Return to FastAPI restores the existing app. No partner credentials, provider calls or server discounts are used.

## Demonstration click sequence

Use a fresh private browser profile at http://127.0.0.1:5173/partner/dashboard for an untouched baseline. Keep both roles in the same tab. No environment edits are needed.

1. On Overview, expand Completed order history. Baseline is 1,024 orders and 56 combo purchases. Open Purchase Patterns and review the restaurant, campus, group segment and support, confidence and lift.
2. Open Combo Recommendations. On the first Vel Tech High Tech group recommendation, Dum Biryani Buddy Trio, click View Details. The group rule has 19 of 56 organic baskets, 33.9% support, 73.1% confidence and 1.64× lift.
3. Change Modify Price to 299. Review the ₹364 menu subtotal and ₹65 saving. Click Approve Combo, then Activate Combo. Check Active Combos.
4. Choose Student View. Search for Buddy Trio and click View Details. Leave the default assignments or select a recipient per serving.
5. Click Add to Group Cart. With no open group, this creates a local Host and Diner 2 and adds individual dishes. The offer is not applied automatically.
6. For a manual alternative, create a group at Avadi Dum Biryani House and join a second member using the local code. From Add items, select Classic Chicken Dum Biryani and Rose Milk for the host, then Chicken 65 for the second diner. Return to Cart.
7. The cart shows ₹394 before the offer and ₹329 after. Click Apply Combo. Default assignments produce ₹203.11 and ₹125.89. Try Undo Combo, then Apply Combo again. Total estimated savings versus separate orders are ₹95, comprising ₹65 food discount and ₹30 shared delivery savings.
8. Mark ready as Host. Switch Ordering as to Diner 2, mark ready, then switch back to Host. Click Review order, Confirm simulated order and accept the browser dialog. Advance the simulated timeline four times if desired. Confirmation is the local completed checkout event.
9. Return to Partner View. Expect 1,025 baskets, 57 combo orders, ₹24,449.72 combo GOV and ₹3,358.28 cumulative estimated combo savings. Adoption moves from 5.5% to 5.6%. Reopening an order does not duplicate it.
10. To test withdrawal, add the pack to another open cart and apply it. Open Partner View, Active Combos, View Details on the trio, Pause Combo and confirm. Open Cart to see the removal explanation and original prices.
11. Reset Demo Data restores starter offers, excludes earlier local orders from combo metrics and removes open combo discounts. It preserves normal order history, groups and unrelated storage. A fresh private profile is easiest for repeating the exact walkthrough.

## Files and dependencies

New modules in src/combos are Portal.jsx, Student.jsx, Partner.jsx, Charts.jsx, combos.css, catalog.js, analysis.js, matcher.js and service.js. Added tests/combos.test.js, SMART_COMBO_API_REQUIREMENTS.md and this report.

Modified src/App.jsx, src/Checkout.jsx, src/services/orders.js and src/utils/billSplit.js. No backend changes or new runtime dependencies. Reused React Router, Lucide, Recharts, existing images and testing tools.

## Validation

- npm test passed 33 tests across five files, including all 12 existing tests and 21 new cases.
- npm run build succeeded with 2,082 modules. Partner charts load on demand.
- Browser checks at 1280px and 375px covered planning, pricing, activation, assignment, apply/undo, readiness, review, confirmation, tracking, dashboard updates, filtering, zero baseline, pause, reset and return to FastAPI. Six charts rendered. No horizontal overflow or captured console errors on checked journeys.
- No new backend integration endpoints were exercised. The standalone backend test suite was outside this frontend-only change.

## Remaining work

Tamilvanan should review SMART_COMBO_API_REQUIREMENTS.md for partner authorization, catalog identifiers, pricing, atomic apply/undo, completed order ingestion and analytics. The local rules are direct counts, not a trained model. Backend FP-Growth, provider authorization, real taxes, costs, availability, permanent partner storage and cross-device updates are pending. No provider-backed offer or revenue outcome is claimed.

Yuvashri should coordinate API mapping and final presentation review. The simulation supports standard portions only, one pack per cart and two seeded campuses. Recommended diner count and meal are advisory. Multiple tabs can receive storage updates but concurrent edits have no transaction lock. The role selector is a demonstration control only.
