# BITESYNC Smart Combo API proposal

For Tamilvanan G · TEAM SPARKS · 22 December 2026

No routes below exist in the current v0.6.0 contract. The client sends no combo requests. Partner View is a local role demonstration without privileges. The existing FastAPI app remains authoritative for all server carts. Only the backend may communicate with a future Swiggy MCP provider.

## Service boundary

Replace the local adapter in src/combos/service.js with an authorized client after agreeing on the contract. Local analysis uses deterministic pair and triple counting. A future Python service can implement the same pattern response using FP-Growth. Do not send names, member tokens or individual histories to partner clients.

Use integer INR paise, UTC ISO timestamps, opaque IDs, basis points for price discount rates and 0–1 fractions for support and confidence. Lift is a nonnegative ratio. Include data_source, fetched_at and pricing_complete. Distinguish simulated and verified provider data. Require server-issued partner authorization scoped to each restaurant for management and analytics. A catalog token or a UI role selection conveys no partner permissions. Reuse existing group-scoped membership and owner checks for bill changes.

## Proposed routes

| Method and resource | Request | Success |
|---|---|---|
| GET /api/combos | campus_id, optional restaurant_id, meal, diners, veg_only, budget_paise, q, sort, cursor | 200 with active Combo list and next_cursor |
| GET /api/combos/{id} | campus_id | 200 with Combo and availability |
| GET /api/combos/recommendations | Segment, thresholds, cursor | 200 with Rule list and next_cursor |
| GET /api/combos/analytics | Segment | 200 with Summary |
| PATCH /api/combos/{id}/price | expected_version, price_paise, optional name and simulated_cost_paise | 200 with updated Combo |
| POST /api/combos/{id}/approve | expected_version, recommendation_id, name, price_paise, parts | 200 with approved Combo |
| POST /api/combos/{id}/reject | expected_version, optional reason | 200 with rejected record |
| POST /api/combos/{id}/activate | expected_version | 200 with active Combo |
| POST /api/combos/{id}/pause | expected_version | 200 with paused Combo |
| GET /api/groups/{group_id}/combo-quotes | cart_version | 200 with ranked Quote list |
| POST /api/groups/{group_id}/apply-combo | combo_id, quote_id, expected_cart_version, idempotency_key | 200 with GroupQuote |
| DELETE /api/groups/{group_id}/apply-combo | expected_cart_version as query | 200 with undiscounted GroupQuote |

## Schemas

Example Combo response using illustrative IDs only.

```json
{
  "id": "combo_01", "version": 2, "status": "active",
  "restaurant_id": "restaurant_01", "campus_id": "campus_01",
  "name": "Buddy Pack", "diners": 2, "meal": "Lunch",
  "parts": [
    {"swiggy_item_id":"item_a","quantity":2,"variant_id":"standard","portion_id":"standard","unit_price_paise":14900,"available":true},
    {"swiggy_item_id":"item_b","quantity":1,"variant_id":"standard","portion_id":"standard","unit_price_paise":6000,"available":true}
  ],
  "original_paise":35800,"price_paise":29900,"discount_paise":5900,
  "veg_only":false,"stackable":false,"pricing_complete":true,
  "data_source":"simulated","fetched_at":"2026-12-22T00:00:00Z"
}
```

- Segment contains campus_id, restaurant_id, from, through, meal, category, diner_count and population (individual or group). Thresholds contain min_baskets, min_count, min_support, min_confidence and min_lift.
- Rule contains recommendation_id, version, segment, antecedent_ids, consequent_id, eligible_baskets, joint_baskets, antecedent_baskets, consequent_baskets, support, confidence, lift, eligible, suggested_combo, status and calculated_at. Use completed organic baskets only. Deduplicate order IDs and count distinct dish presence once per basket. Exclude purchases of existing packs. Never mix individual and collaborative populations.
- Summary contains completed_orders, combo_orders, adoption, food_gov_paise, combo_gov_paise, estimated_combo_savings_paise, average_food_basket_paise, orders_per_known_customer and arrays by_month, by_restaurant, by_meal and by_group_size with the same additive counts and monetary totals. Suppress small cohorts as agreed. GOV is after food discounts and excludes delivery. No commission or profit inference.
- Quote contains quote_id, expires_at, combo_id, cart_version, matched_lines (cart_item_id, member_id, quantity), remaining_lines, before_total_paise, after_total_paise, fees_paise, tax_paise, net_savings_paise and pricing_complete. Never guarantee incomplete quotes.
- GroupQuote contains group, cart_version, applied_combo or null, invalidation_reason or null and split. Extend the current GroupSplitResponse with combo_discount_paise, other_discount_paise, tax_paise and corresponding member allocations. The returned group_total_paise must equal the sum of member payable_paise values.

## Invariants and failure handling

Server-side mutations must recheck membership, restaurant, campus, status, stock, canonical variants and portions, ownership, terms, price and coupon conflicts inside one transaction. Preserve unmatched quantities. Use one active pack per cart and allocate its discount only across matched member values using largest remainder with deterministic ties. Compare full quotes including changing fees and taxes. Revalidate every change including partner pauses and freeze snapshots at finalization.

Return the existing error envelope with error.code and error.message. Suggested codes include 401 for expired credentials, 403 for insufficient scope, 409 for outdated versions, closed groups, duplicate offers or coupon conflicts, 422 for invalid prices or mismatched portions, 429 for rate limits and 503 for unavailable prices. Refetch on stale versions. Never replace failed live quotes with local discounts.
