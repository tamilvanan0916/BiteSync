# BiteSync API Contract

**Status: PROVISIONAL.** Response fields are confirmed only after the Phase 6 Swiggy spike. No endpoint is implemented in Phase 3.

## Base URL

- Default: `http://127.0.0.1:8000`
- Configured port: `http://127.0.0.1:<BITESYNC_PORT>`
- Never use `localhost`.

## Authentication

| Token | Header | Issued by | Scope | Lifetime |
|---|---|---|---|---|
| Demo token | `X-Demo-Token` | `POST /api/demo-session` | Catalog reads only | 2 hours, in memory, hash only |
| Member token | `X-Member-Token` | Group create or join | One group | 24 hours, SHA-256 hash in database |

Rules:
- A demo token never authorizes group operations, cart changes, payments, or orders.
- A member token works only for its own group. Another group returns 403.
- Deleting an item is allowed only for the item's owner.
- Missing or invalid tokens return 401.
- Unknown and expired join codes return the same generic error.

## Endpoints

| Method | Path | Auth | Client sends | Server decides |
|---|---|---|---|---|
| GET | /api/health | none | nothing | Status and configuration readiness. No Swiggy call. |
| POST | /api/demo-session | none (rate-limited) | nothing | Issues a demo token, returned once |
| GET | /api/restaurants/search | demo or member | `q`, `offset` | Location and address (server-side) |
| GET | /api/restaurants/{restaurant_id}/menu | demo or member | `page`, `page_size` | Address (server-side) |
| GET | /api/food/search | demo or member | `q`, `restaurant_id`, `veg_only`, `offset` | Location and address (server-side) |
| GET | /api/coupons | demo or member | `restaurant_id` | Address (server-side). No coupon codes in the MVP. |
| POST | /api/groups | none (rate-limited, decision L) | `restaurant_id`, `display_name` | Group ID, join code, expiry, owner member token (returned once), maximum size 10 |
| POST | /api/groups/join | none (rate-limited, decision L) | `join_code`, `display_name` | Member ID, join order, member token (returned once) |
| GET | /api/groups/{group_id} | member of group | nothing | Group, members, cart. Join code shown to the owner only. |
| POST | /api/groups/{group_id}/items | member of group | `swiggy_item_id`, `quantity` only | Price and price timestamp (server lookup), owner, name snapshot |
| DELETE | /api/groups/{group_id}/items/{item_id} | item owner | nothing | Deleted flag |
| GET | /api/groups/{group_id}/split | member of group | nothing | Money fields in paise |
| GET | /api/groups/{group_id}/savings | member of group | nothing | Illustrative savings fields |
| GET | /api/groups/{group_id}/tracking | member of group | nothing | Status or `unavailable` (optional for the demo) |

## Rate limits (proposed defaults, tuned in Phase 4)

- Health: 60 per minute.
- Demo session issue: 10 per minute globally, at most 50 active sessions.
- Catalog reads: 60 per minute per demo token, 120 per minute per member token.
- Group create: 10 per minute globally.
- Join: 10 failed attempts per join code per 15 minutes, and 30 per minute globally.
- Group reads: 120 per minute per member token.
- Item add: 60 per minute per member token.
- Tracking: 30 per minute per member token.
- Exceeded limits return 429 `RATE_LIMITED` with a `Retry-After` header.

## Item rules

- Extra fields, including any price field, return 422 `VALIDATION_ERROR`.
- The item must belong to the group's restaurant, otherwise 422 `ITEM_NOT_IN_RESTAURANT`.
- If the price lookup fails, return 503 `PRICE_UNAVAILABLE`. Nothing unverified is stored.

## Savings conventions

- Every savings field has `estimated: true`.
- `shared_charge_source: "simulated"`, value 3000 paise, labelled "Simulated shared delivery charge – ₹30".
- `solo_fee_source: "assumption"`, value 3000 paise, labelled "Assumed solo delivery fee – ₹30 (not a Swiggy quote)".
- `actual_savings_status: "not_available"` until a real group order exists.
- Members with empty carts: `counted: false`, reason "Not counted – No items in cart".

## Response conventions

- Money fields are integers in paise, named with the `_paise` suffix.
- Swiggy-backed responses include `data_source` (`swiggy_mcp`, `simulated`, or `unavailable`) and `fetched_at`.
- Errors use `{"error": {"code": "...", "message": "..."}}`.
- Raw provider text and stack traces are never returned.

## Error codes

| HTTP | Codes |
|---|---|
| 400 | INVALID_HOST, INVALID_JOIN_CODE |
| 401 | UNAUTHORIZED, DEMO_SESSION_EXPIRED |
| 403 | FORBIDDEN |
| 404 | NOT_FOUND |
| 409 | DISPLAY_NAME_TAKEN, GROUP_FULL |
| 422 | VALIDATION_ERROR, ITEM_NOT_IN_RESTAURANT |
| 429 | RATE_LIMITED, DEMO_SESSION_LIMIT |
| 502 | PROVIDER_BAD_RESPONSE |
| 503 | PROVIDER_UNAVAILABLE, PRICE_UNAVAILABLE, DATABASE_BUSY |
