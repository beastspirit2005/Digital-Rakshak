# Digital Rakshak Guardian — Independent Supervisory Control Plane

Standalone private repository for **Rakshak Guardian**: the independent, hybrid supervisory control plane for Digital Rakshak.

## Architectural Guarantees
1. **Complete Code & Runtime Isolation:** Zero Python imports from `DigitalRakshak`. Communicates strictly via signed HMAC-SHA256 HTTP contracts (`/v1/internal/guardian/*`).
2. **Dedicated Persistence:** Owns its own PostgreSQL database (`GUARDIAN_DATABASE_URL`), Alembic migration history, and Redis instance (`GUARDIAN_REDIS_URL`). User identities are stored as immutable snapshots (`actor_id`, `actor_email`) rather than foreign keys.
3. **Fail-Closed Service Auth:** Inbound and outbound service requests use HMAC-SHA256 with timestamp validation (±60s), rotated keys (`GUARDIAN_SERVICE_SECRETS`), `hmac.compare_digest`, and fail-closed Redis nonce replay protection.
4. **Strict L0 Lock:** Runs at **L0 (Observe Only)** until Phase 0.5A certification (`GUARDIAN_CERTIFIED=true`) is formally satisfied.

## Running Locally (Hybrid)
```bash
# 1. Start dedicated Guardian Postgres & Redis + API + Daemon
docker compose up --build

# 2. Or run directly with Python 3.11+
uvicorn guardian_app.main:app --host 0.0.0.0 --port 8001
python -m guardian_app.daemon
```

## Running Tests
```bash
pytest tests/ -v
```
