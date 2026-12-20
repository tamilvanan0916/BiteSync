# BiteSync Decisions

Hackathon prototype. Private repository. Last updated 2026-12-20.

## Approved decisions

| ID | Decision | Status |
|---|---|---|
| J | Illustrative savings with clear labels. Actual savings stay unavailable until a real group order exists. | ACCEPTED |
| K | Members with empty carts are excluded from bill allocation, savings, and payable totals. Shown as "Not counted – No items in cart". | ACCEPTED |
| L | Anonymous group creation and joining, with rate limits, unique join codes, separate member tokens, group-scoped authorization, token-kind validation, and generic errors for invalid join attempts. | ACCEPTED (recorded in Phase 3, implemented in later phases) |
| Demo session | Demo token for pre-group catalog browsing via POST /api/demo-session. Never authorizes group operations, cart changes, payments, or orders. | ACCEPTED |
| Group size | Maximum 10 members. | ACCEPTED |
| Shared delivery charge | Simulated 3000 paise (₹30). Labelled "Simulated shared delivery charge – ₹30". Never presented as a Swiggy quote. | ACCEPTED |
| Solo delivery fee | Assumed 3000 paise (₹30). Labelled as an assumption. | ACCEPTED |
| Money | Integer paise only. | ACCEPTED |
| Prices | Server-side only. Cart items accept only `swiggy_item_id` and `quantity`. | ACCEPTED |
| Bind address | `127.0.0.1` only. `localhost`, `0.0.0.0`, `::`, `::1`, other addresses, and hostnames are refused. Default port 8000, allowed range 1024 to 65535. | ACCEPTED (strict, modified) |
| Frontend origin | `http://127.0.0.1:5173`, provisional until Yuvashri confirms. | PROVISIONAL |
| Packaging | `requirements.txt`, not `pyproject.toml`. | ACCEPTED |
| Swiggy SDK | Test `mcp==1.30.0` first. Consider `2.4.0` only after the Phase 6 spike passes. | ACCEPTED |
| Token storage | Own store outside the repository, restricted with NTFS permissions. No AES key stored beside the token store. DPAPI for production. | ACCEPTED |
| Swiggy tools | Read-only tools only for the demo. Ordering, payment, cart mutation, and address tools are excluded. | ACCEPTED |

## Phase 3 scope

Documentation, bind-address validation, backend skeleton, and tests. No endpoints, no database code, no Swiggy code, no authentication code, and no frontend code.

## Open human items

1. Yuvashri confirms `http://127.0.0.1:5173` and sets the Vite dev host to `127.0.0.1`.
2. Organizers confirm the deadline (22 December 2026, with time and time zone), video length (4 to 5 minutes), submission method, and whether simulated functionality and illustrative savings are acceptable.
3. A human confirms in GitHub Settings that the repository is Private.
4. A human confirms that `github.com/tamilvanan0916/campus-pulse` does not redirect to BiteSync.
5. A human confirms collaborator access.
6. A human checks that the Swiggy test account has no real addresses, payment methods, or personal data, before Phase 6. The agent must not inspect this.
7. Confirm that Swiggy's terms allow MCP use in this prototype.
8. The compressed schedule is not approved and is not treated as confirmed.

## Network record

- Phase 1: one more request to `https://mcp.swiggy.com/food` than permitted (deviation).
- Phase 2: the second metadata request used a URL from documentation instead of the one named in the first document (deviation). Some GitHub and PyPI requests went beyond the listed permissions. Full logs were not available, so the counts are UNVERIFIED.
- Phase 3: package installation requests to PyPI only. No Swiggy requests.

## Known limitations

- Demo-session tokens protect against abuse, not data theft.
- Savings depend entirely on the assumed fee inputs.
- The frontend must use `127.0.0.1`, not `localhost`.
- Only a single backend worker is supported, because rate limits are kept in memory.
