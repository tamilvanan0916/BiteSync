# BiteSync API Contract

**Status:** Synchronized with the implemented backend (`app.main` version `0.6.0`, SQLite schema version `5`).
All catalog, delivery-charge, and savings data served by the current MVP is **simulated / assumed** (`data_source: "simulated"`). There is **no** live Swiggy MCP connection in the backend.

## Base URL & Transport

- Default: `http://127.0.0.1:8000`
- Configured port: `http://127.0.0.1:<BITESYNC_PORT>` (allowed `1024–65535`)
- Host must be exactly `127.0.0.1`. Never use `localhost`.
- Default CORS allowed origin: `http://127.0.0.1:5173` (provisional; configurable via `BITESYNC_FRONTEND_ORIGIN`). Allowed methods: `GET`, `POST`, `DELETE`, `OPTIONS`. Allowed headers: `Content-Type`, `X-Demo-Token`, `X-Member-Token`. Exposed header: `Retry-After`. `allow_credentials: false`.
- Security headers: `X-Content-Type-Options: nosniff` on normal responses, `413` responses, and unexpected `500` responses.
- Interactive docs: `/docs`, `/redoc`, `/openapi.json`.

## Request-Body Size Limit

- Maximum JSON request body: **`16384` bytes (`16 KiB`)** (`MAX_JSON_BODY_BYTES = 16384`), enforced by pure ASGI middleware (`_MaxJsonBodySizeMiddleware`).
- Applies to `application/json` and any media type ending in `+json` (case-insensitive, ignoring parameters such as `charset`).
- Valid oversized `Content-Length` headers are rejected immediately without reading the body. Missing, malformed, signed, negative, duplicated, or undersized headers fall back to streaming byte counting and stop immediately once `> 16384` bytes are received.
- Oversized requests return HTTP `413` with `Content-Type: application/json`, `X-Content-Type-Options: nosniff`, and:
  ```json
  {
    "error": {
      "code": "PAYLOAD_TOO_LARGE",
      "message": "Request body exceeds the maximum allowed size."
    }
  }
  ```
- Empty-body and non-JSON requests pass through the JSON-scoped guard untouched.

## Authentication

| Token | Header | Issued by | Accepted on | Lifetime & Storage |
|---|---|---|---|---|
| Demo token | `X-Demo-Token` | `POST /api/demo-session` | Catalog endpoints only (`/api/campuses`, `/api/restaurants/search`, `/api/restaurants/{restaurant_id}/menu`) | 2 hours (default), in memory, SHA-256 digest only (max 50 active, 500 expired hashes tracked) |
| Member token | `X-Member-Token` | `POST /api/groups`, `POST /api/groups/join` | Group endpoints only (`/api/groups/{group_id}*`), scoped to one group | 24 hours, SQLite `group_members`, SHA-256 digest only |

Rules:
- Catalog endpoints accept `X-Demo-Token` **only** (`X-Member-Token` is rejected with `401 UNAUTHORIZED`). A joined member who needs to browse the menu must also obtain a demo token.
- Group endpoints accept `X-Member-Token` **only** (`X-Demo-Token` is rejected with `401 UNAUTHORIZED`).
- A member token from another group returns `403 FORBIDDEN`.
- Missing, invalid, or `LEFT` member tokens return `401 UNAUTHORIZED`. Expired member tokens also return `401 UNAUTHORIZED` (no separate `MEMBER_TOKEN_EXPIRED` code in MVP).
- Expired demo tokens return `401 DEMO_SESSION_EXPIRED` (while tracked in the bounded 500-hash expired store; otherwise `401 UNAUTHORIZED`).
- Tokens are returned **once** with `Cache-Control: no-store` and never serialized in subsequent reads.
- Unknown, malformed, expired, and non-`OPEN` join codes all return generic `400 INVALID_JOIN_CODE`.
- Public group listing (`GET /api/groups`) is **not implemented**.

## Endpoints

| Method | Path | Auth / Permission | Success | Rate Limit |
|---|---|---|---|---|
| `GET` | `/api/health` | None | `200` | `60/min` global (configurable) |
| `POST` | `/api/demo-session` | None | `201` (`no-store`) | `10/min` global (configurable; max `50` active) |
| `GET` | `/api/campuses` | `X-Demo-Token` | `200` | `60/min` per demo token (shared `catalog:` bucket) |
| `GET` | `/api/restaurants/search` | `X-Demo-Token` | `200` | `60/min` per demo token (shared `catalog:` bucket) |
| `GET` | `/api/restaurants/{restaurant_id}/menu` | `X-Demo-Token` | `200` | `60/min` per demo token (shared `catalog:` bucket) |
| `POST` | `/api/groups` | None | `201` (`no-store`) | `10/min` global |
| `POST` | `/api/groups/join` | None | `201` (`no-store`) | `30/min` global + `10` failures / `15 min` per hashed code |
| `GET` | `/api/groups/{group_id}` | `X-Member-Token` (same group) | `200` | `120/min` per member token |
| `POST` | `/api/groups/{group_id}/leave` | `X-Member-Token` (same group) | `200` | `30/min` per member token |
| `POST` | `/api/groups/{group_id}/items` | `X-Member-Token` (same group) | `201` (new) / `200` (merged) | `60/min` per member token |
| `DELETE` | `/api/groups/{group_id}/items/{item_id}` | `X-Member-Token` (**item owner only**) | `200` | `60/min` per member token |
| `GET` | `/api/groups/{group_id}/split` | `X-Member-Token` (same group) | `200` | `120/min` per member token |
| `GET` | `/api/groups/{group_id}/savings` | `X-Member-Token` (same group) | `200` | `120/min` per member token |
| `POST` | `/api/groups/{group_id}/finalize` | `X-Member-Token` (**group owner only**) | `200` | `10/min` per member token |

All request and response DTOs enforce `extra="forbid"`. All monetary fields are integer paise with the `_paise` suffix.

---

### 1. Health — `GET /api/health`
- **Response `200` (`HealthResponse`):** `status` (`"ok"`), `db_ready` (`bool`), `env_source` (`"default_env" | "custom_env" | "disabled" | "absent"`), `swiggy_token_dir_configured` (`bool`), `swiggy_connected` (`false`), `pooled_ordering_available` (`false`), `host`, `port`, `shared_charge_simulated_paise`, `solo_fee_assumed_paise`, `single_worker_only` (`true`), `openapi_enabled` (`true`).
- **Errors:** `429 RATE_LIMITED`.

### 2. Demo Session — `POST /api/demo-session`
- **Request:** empty body or `{}` (any fields or invalid JSON return `422 VALIDATION_ERROR`).
- **Response `201` (`DemoSessionResponse`, `Cache-Control: no-store`):** `demo_token`, `token_kind` (`"demo"`), `expires_at` (UTC ISO-8601 `Z`).
- **Errors:** `413 PAYLOAD_TOO_LARGE`, `422 VALIDATION_ERROR`, `429 DEMO_SESSION_LIMIT`, `429 RATE_LIMITED`.

### 3. Campuses — `GET /api/campuses`
- **Auth:** `X-Demo-Token`.
- **Response `200` (`CampusListResponse`):** `data_source` (`"simulated"`), `campuses[]` (`id`, `code`, `name`, `city`, `is_active`).
- **Errors:** `401 UNAUTHORIZED` / `DEMO_SESSION_EXPIRED`, `429 RATE_LIMITED`.

### 4. Restaurant Search — `GET /api/restaurants/search`
- **Auth:** `X-Demo-Token`.
- **Query params:** `q` (default `""`, max `100`), `campus_id` (optional, `^[A-Za-z0-9_-]{1,64}$`), `offset` (`0–10000`, default `0`), `limit` (`1–50`, default `20`).
- **Response `200` (`RestaurantSearchResponse`):** `data_source` (`"simulated"`), `fetched_at` (`str | null`), `restaurants[]` (`id`, `campus_id`, `external_provider_id`, `name`, `cuisine_summary`, `availability_status`, `eta_minutes`, `data_source`, `fetched_at`), `next_offset` (`int | null`).
- **Errors:** `401`, `404 NOT_FOUND` (unknown/inactive `campus_id`), `422 VALIDATION_ERROR`, `429 RATE_LIMITED`.

### 5. Restaurant Menu — `GET /api/restaurants/{restaurant_id}/menu`
- **Auth:** `X-Demo-Token`.
- **Path / query params:** `restaurant_id` (`^[A-Za-z0-9_-]{1,64}$`), `page` (`1–1000`, default `1`), `page_size` (`1–50`, default `20`), `veg_only` (`bool`, default `false`).
- **Response `200` (`RestaurantMenuResponse`):** `data_source` (`"simulated"`), `fetched_at` (`str | null`), `restaurant` (`RestaurantDTO`), `items[]` (`id`, `restaurant_id`, `swiggy_item_id`, `name`, `category`, `price_paise`, `is_veg`, `is_available`, `data_source`, `price_fetched_at`), `page`, `page_size`, `has_more`.
- **Note for clients:** pass `item.swiggy_item_id` (not `item.id`) when calling `POST /api/groups/{group_id}/items`.
- **Errors:** `401`, `404 NOT_FOUND`, `422 VALIDATION_ERROR`, `429 RATE_LIMITED`.

### 6. Create Group — `POST /api/groups`
- **Request (`CreateGroupRequest`):** `campus_id` (`^[A-Za-z0-9_-]{1,64}$`), `restaurant_id` (`^[A-Za-z0-9_-]{1,64}$`), `display_name` (trimmed length `1–40`), `title` (default `""`, trimmed max `80`), `max_members` (optional strict `int` `1–10`, `bool` rejected; defaults to configured `BITESYNC_MAX_GROUP_SIZE`).
- **Validation:** campus must be active, restaurant must exist, belong to that campus, and have `availability_status == "OPEN"`.
- **Response `201` (`CreateGroupResponse`, `Cache-Control: no-store`):** `group_id`, `campus_id`, `restaurant_id`, `title`, `status` (`"OPEN"`), `join_code` (8-char unambiguous uppercase CSPRNG), `join_code_expires_at`, `max_members`, `member_id`, `display_name`, `join_order` (`1`), `is_owner` (`true`), `member_token`, `token_expires_at`.
- **Errors:** `404 NOT_FOUND`, `413 PAYLOAD_TOO_LARGE`, `422 VALIDATION_ERROR`, `429 RATE_LIMITED`, `500 INTERNAL_ERROR`, `503 DATABASE_BUSY`.

### 7. Join Group — `POST /api/groups/join`
- **Request (`JoinGroupRequest`):** `join_code` (length `1–32`, normalized via `strip().upper()`), `display_name` (trimmed length `1–40`, normalized via `strip().casefold()`).
- **Rate-limit accounting:** global `30/min` counts all requests. Per-code `10` failed attempts per `15` minutes hashes the normalized code with SHA-256 (raw codes are never stored in limiter memory or logs). Only invalid/unknown/expired/non-`OPEN` join codes increment the per-code failure counter; successful joins, `DISPLAY_NAME_TAKEN`, and `GROUP_FULL` do not.
- **Response `201` (`JoinGroupResponse`, `Cache-Control: no-store`):** `group_id`, `member_id`, `display_name`, `join_order`, `is_owner` (`false`), `member_token`, `token_expires_at`.
- **Errors:** `400 INVALID_JOIN_CODE`, `409 DISPLAY_NAME_TAKEN`, `409 GROUP_FULL`, `413 PAYLOAD_TOO_LARGE`, `422 VALIDATION_ERROR`, `429 RATE_LIMITED`, `503 DATABASE_BUSY`.

### 8. Get Group Details & Cart — `GET /api/groups/{group_id}`
- **Auth:** `X-Member-Token` (same group).
- **Response `200` (`GroupDetailResponse`):** `group_id`, `campus_id`, `restaurant` (`id`, `campus_id`, `name`, `availability_status`, `data_source`), `title`, `status` (`"OPEN" | "CLOSED" | "CANCELLED"`), `join_code` (**owner only; `null` for non-owners**), `join_code_expires_at` (**owner only; `null` for non-owners**), `max_members`, `member_count`, `owner_member_id`, `members[]` (`id`, `display_name`, `join_order`, `is_owner`, `status`, `joined_at`), `items[]` (`CartItemDTO`: `id`, `group_id`, `owner_member_id`, `owner_display_name`, `swiggy_item_id`, `name_snapshot`, `unit_price_paise`, `quantity`, `line_total_paise`, `price_source`, `price_fetched_at`, `added_at`), `created_at`, `closed_at`.
- **Security:** `token_hash` and plaintext tokens are never returned.
- **Errors:** `401 UNAUTHORIZED`, `403 FORBIDDEN`, `404 NOT_FOUND`, `429 RATE_LIMITED`.

### 9. Leave Group — `POST /api/groups/{group_id}/leave`
- **Auth:** `X-Member-Token` (same group).
- **Request:** empty body or `{}`.
- **Rules (atomic `BEGIN IMMEDIATE`):**
  - Group must be `OPEN` (else `409 GROUP_NOT_OPEN`).
  - Owner with other active members cannot leave (`409 OWNER_CANNOT_LEAVE`).
  - Sole active owner leaving deletes owner's cart items, marks owner `LEFT`, and sets group `CANCELLED` with `closed_at`.
  - Non-owner leaving deletes only their own cart items and marks them `LEFT`; group remains `OPEN`.
  - Departed member tokens immediately fail auth with `401 UNAUTHORIZED`.
- **Response `200` (`LeaveGroupResponse`):** `left` (`true`), `group_status` (`"OPEN" | "CANCELLED"`).
- **Errors:** `401`, `403`, `404`, `409 GROUP_NOT_OPEN` / `OWNER_CANNOT_LEAVE`, `413`, `422`, `429`, `503`.

### 10. Add / Merge Cart Item — `POST /api/groups/{group_id}/items`
- **Auth:** `X-Member-Token` (same group).
- **Request (`CartItemRequest`):** strictly `swiggy_item_id` (`^[A-Za-z0-9_-]{1,64}$`) and `quantity` (strict `int` `1–50`, `bool` rejected). Any extra field (including client-supplied price or name) returns `422 VALIDATION_ERROR`.
- **Rules (atomic `BEGIN IMMEDIATE`):**
  - Group must be `OPEN` (else `409 GROUP_NOT_OPEN`).
  - Item must exist for the group's restaurant (else `422 ITEM_NOT_IN_RESTAURANT`) and have `is_available == 1` (else `503 PRICE_UNAVAILABLE`).
  - Server supplies `name_snapshot`, `unit_price_paise`, `price_source`, and `price_fetched_at`.
  - Same `(group_id, owner_member_id, swiggy_item_id)` merges quantities atomically; merged quantity `> 50` returns `422 VALIDATION_ERROR` with no partial update. Merging preserves the existing row's original `unit_price_paise`, `name_snapshot`, and `price_fetched_at`.
  - Different members create separate cart rows.
- **Response:** `201` (`merged: false`) on insert or `200` (`merged: true`) on merge (`CartItemMutationResponse`: `item` (`CartItemDTO`), `merged`).
- **Errors:** `401`, `403`, `404`, `409 GROUP_NOT_OPEN`, `413`, `422 VALIDATION_ERROR` / `ITEM_NOT_IN_RESTAURANT`, `429`, `503 PRICE_UNAVAILABLE` / `DATABASE_BUSY`.

### 11. Delete Cart Item — `DELETE /api/groups/{group_id}/items/{item_id}`
- **Auth:** `X-Member-Token` (same group; **item owner only** — even the group owner receives `403 FORBIDDEN` when attempting to delete another member's item).
- **Rules:** group must be `OPEN` (else `409 GROUP_NOT_OPEN`).
- **Response `200` (`DeleteCartItemResponse`):** `deleted` (`true`), `item_id`.
- **Errors:** `401`, `403`, `404 NOT_FOUND`, `409 GROUP_NOT_OPEN`, `422`, `429`, `503`.

### 12. Bill Split — `GET /api/groups/{group_id}/split`
- **Auth:** `X-Member-Token` (same group).
- **Behaviour:** dynamically computed via `calculate_bill_split()` while `OPEN` (`snapshot: false`, `computed_at: null`); read verbatim from persisted `bill_splits` / `bill_split_lines` when `CLOSED` (`snapshot: true`, `computed_at` set); `409 GROUP_NOT_OPEN` when `CANCELLED`.
- **Response `200` (`GroupSplitResponse`):** `group_id`, `group_status`, `snapshot`, `computed_at`, `currency` (`"INR"`), `food_subtotal_paise`, `shared_charge_paise`, `shared_charge_source`, `shared_charge_label`, `solo_fee_assumed_paise`, `solo_fee_source`, `solo_fee_label`, `group_total_paise`, `total_solo_baseline_paise`, `total_estimated_savings_paise`, `rounding_remainder_paise`, `tie_break_rule` (`"largest_remainder_then_earliest_join_order"`), `estimated` (`true`), `actual_savings_status` (`"not_available"`), `actual_savings_label` (`"Actual savings unavailable"`), `order_disclaimer` (`"Not a live Swiggy order"`), `members[]` (`SplitMemberDTO`: `member_id`, `display_name`, `join_order`, `counted`, `reason`, `food_subtotal_paise`, `allocated_shared_charge_paise`, `remainder_paise_applied`, `payable_paise`, `solo_baseline_paise`, `estimated_savings_paise`, `estimated`).
- **Errors:** `401`, `403`, `404`, `409 GROUP_NOT_OPEN`, `429`.

### 13. Estimated Savings — `GET /api/groups/{group_id}/savings`
- **Auth:** `X-Member-Token` (same group).
- **Behaviour:** same live (`OPEN`) / immutable snapshot (`CLOSED`) / `409 GROUP_NOT_OPEN` (`CANCELLED`) semantics as `/split`.
- **Response `200` (`GroupSavingsResponse`):** same totals and disclaimers as `GroupSplitResponse` (omitting `rounding_remainder_paise`, `tie_break_rule`, and per-member `remainder_paise_applied`), plus `estimated_label` (`"Estimated"`), with `members[]` (`SavingsMemberDTO`).
- **Errors:** `401`, `403`, `404`, `409 GROUP_NOT_OPEN`, `429`.

### 14. Finalize Group — `POST /api/groups/{group_id}/finalize`
- **Auth:** `X-Member-Token` (**active group owner only**).
- **Request:** empty body or `{}`.
- **Rules (single atomic `BEGIN IMMEDIATE` transaction):**
  - Re-validates group is `OPEN` (else `409 GROUP_NOT_OPEN`) and caller is active owner.
  - Requires at least one cart item (empty cart returns `409 GROUP_EMPTY`; group stays `OPEN`).
  - Persists immutable `bill_splits` and `bill_split_lines` rows (including active members with empty carts marked `counted: false`, `reason: "Not counted – No items in cart"`, all money `0`).
  - Transitions group status to `CLOSED` with `closed_at`. Any failure rolls back the entire transaction.
  - Re-finalizing a `CLOSED` or `CANCELLED` group returns `409 GROUP_NOT_OPEN`.
- **Response `200` (`FinalizeGroupResponse`):** `group_id`, `status` (`"CLOSED"`), `closed_at`, `bill_split_id`, `split` (`GroupSplitResponse` with `snapshot: true`).
- **Errors:** `401`, `403`, `404`, `409 GROUP_EMPTY` / `GROUP_NOT_OPEN`, `413`, `422`, `429`, `503`.

## Bill-Splitting & Savings Conventions

- Exact Python integer arithmetic in **paise only** (zero floating-point money).
- Proportional largest-remainder allocation:
  - `floor_i = (shared_charge_paise * subtotal_i) // total_subtotal`
  - `remainder_i = (shared_charge_paise * subtotal_i) % total_subtotal`
  - Leftover paise go to highest `remainder_i`, tie-breaking by earliest `join_order`.
  - Conservation invariant: `sum(allocated_shared_charge_paise) == shared_charge_paise` and `sum(payable_paise) == total_subtotal + shared_charge_paise`.
- If `total_subtotal == 0`, allocated shared charge is `0` and all members have `counted: false`.
- Empty-cart members: `counted: false`, `reason: "Not counted – No items in cart"`, all money fields `0`.
- Savings: `solo_baseline = food_subtotal + solo_fee_assumed_paise`; `estimated_savings = solo_baseline - payable`. **Negative values are preserved verbatim (never clamped to zero).**
- No verified coupons or discount fields exist in the MVP schema or responses.
- Required labels:
  - `"Simulated shared delivery charge – ₹30"` (`shared_charge_source: "simulated"`)
  - `"Assumed solo delivery fee – ₹30 (not a Swiggy quote)"` (`solo_fee_source: "assumption"`)
  - `"Estimated"` (`estimated: true`)
  - `"Actual savings unavailable"` (`actual_savings_status: "not_available"`)
  - `"Not a live Swiggy order"`

## Error Envelope & HTTP Status Codes

All errors use:
```json
{
  "error": {
    "code": "ERROR_CODE",
    "message": "Safe user-facing message."
  }
}
```
Validation inputs, tokens, token hashes, raw join codes, SQL statements, database paths, and tracebacks are never echoed.

| HTTP | Codes |
|---|---|
| `400` | `INVALID_JOIN_CODE` |
| `401` | `UNAUTHORIZED`, `DEMO_SESSION_EXPIRED` |
| `403` | `FORBIDDEN` |
| `404` | `NOT_FOUND` |
| `405` | `METHOD_NOT_ALLOWED` |
| `409` | `DISPLAY_NAME_TAKEN`, `GROUP_FULL`, `GROUP_NOT_OPEN`, `OWNER_CANNOT_LEAVE`, `GROUP_EMPTY` |
| `413` | `PAYLOAD_TOO_LARGE` |
| `422` | `VALIDATION_ERROR`, `ITEM_NOT_IN_RESTAURANT` |
| `429` | `RATE_LIMITED` (`Retry-After` header), `DEMO_SESSION_LIMIT` |
| `500` | `INTERNAL_ERROR` (`X-Content-Type-Options: nosniff`) |
| `503` | `DATABASE_BUSY`, `PRICE_UNAVAILABLE` |

*(Unmapped HTTP exceptions fall back to `REQUEST_ERROR`.)*

## Not Implemented / Out of Scope

- No public `GET /api/groups`.
- No `/api/food/search`, `/api/coupons`, or `/api/groups/{group_id}/tracking`.
- No backend Swiggy MCP client, OAuth flow, live pricing, live availability, real checkout, payments, pooled delivery quotes, or order placement.
- `BITESYNC_HOST` validation failures exit the CLI/launcher with code `2` before any HTTP server starts (not an HTTP response code).
