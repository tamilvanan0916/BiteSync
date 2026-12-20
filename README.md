# BiteSync

**Order Together. Save Together.**

BiteSync is a campus food discovery and group ordering prototype for a hackathon. It helps students find food and offers, order together with friends, split the bill fairly, and see estimated savings.

**Team SPARKS**
- Tamilvanan G: backend and Swiggy MCP integration
- Yuvashri N: frontend and UI/UX

## Status

Phase 3: project skeleton, bind-address validation, and tests. No API endpoints and no Swiggy integration exist yet.

## Local backend rules

- The backend binds to `127.0.0.1` only. `localhost`, `0.0.0.0`, IPv6 addresses, and hostnames are refused.
- Default address: `http://127.0.0.1:8000`. Allowed ports: 1024 to 65535.
- The frontend must use the configured port and never `localhost`.

## Backend setup (Windows PowerShell)

```
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe run.py
```

In Phase 3, `run.py` only validates configuration. It never starts a server.

## Privacy and security

- This repository is private. Do not publish the code, screenshots, or demo video without Swiggy's approval.
- Never commit `.env` files, tokens, credentials, or personal account data.
- Swiggy data, when integrated, comes from a separate test account.

## Documentation

- `docs/decisions.md`: approved decisions and open items
- `docs/api-contract.md`: provisional API contract
