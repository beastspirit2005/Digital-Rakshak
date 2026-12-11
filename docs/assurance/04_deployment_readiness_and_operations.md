# Digital Rakshak — Phase 11 Deployment Readiness & Operations Guide

**Document ID:** DR-P11-OPS-01  
**Date:** 2026-12-11  

---

## 1. Pre-Deployment Readiness Checklist

### 1.1 Secrets & Configuration (Fail-Closed in Production)
Verify all environment variables are provisioned out-of-band in Vercel / Host secrets (never commit `.env*` files):
- **Backend (`DigitalRakshak`):**
  - `DATABASE_URL` (PostgreSQL with TLS verified in prod)
  - `SECRET_KEY` (>= 32 chars, strong entropy)
  - `EVIDENCE_CHECKPOINT_SIGNING_KEY` (>= 32 chars, non-default)
  - `CRON_SECRET` (if internal sweeper crons invoked externally)
  - `REDIS_URL` (required for Guardian HMAC nonce replay protection & stream transport)
  - `GUARDIAN_BRIDGE_MODE=proxy` (when routing `/api/v1/guardian/*` to standalone Guardian)
  - `GUARDIAN_SERVICE_URL` & `GUARDIAN_SERVICE_SECRETS` (JSON key-id map, e.g. `{"v1": "<random-secret>"}`)
  - `GUARDIAN_CERTIFIED=false` & `GUARDIAN_REMOTE_ACTIONS_ENABLED=false` (keep locked at **L0** until formal certification sign-off)
- **Standalone Guardian (`services/guardian/`):**
  - `GUARDIAN_DATABASE_URL` (dedicated isolated PostgreSQL DB; never share platform credentials)
  - `GUARDIAN_REDIS_URL` (for fail-closed inbound HMAC nonce cache)
  - `PLATFORM_BASE_URL` & matching `GUARDIAN_SERVICE_SECRETS` / `GUARDIAN_SERVICE_KEY_ID`
  - `GUARDIAN_CERTIFIED=false` (L0 baseline)
- **Frontend (`frontend/`):**
  - `NEXT_PUBLIC_API_URL` (backend base URL; no hardcoded admin emails or credentials)

### 1.2 Database Migration Sequence (Order-Sensitive)
1. **Platform Database:** Run Alembic upgrade from `backend/` to head `m1d2e3f4a5b6`:
   ```powershell
   cd backend
   python -m alembic -c alembic.ini upgrade head
   ```
   Key recent revisions: `k1b2c3d4e5f6` (DR-DAE deception) -> `l1c2d3e4f5a6` (DR-VIS voice) -> `m1d2e3f4a5b6` (Agent Evolution).
2. **Guardian Database:** Run Alembic upgrade from `services/guardian/` to head `0003_agent_evolution_governance`:
   ```powershell
   cd services/guardian
   python -m alembic -c alembic.ini upgrade head
   ```

### 1.3 Registry & Evolution Bootstrap
After database migration, an authenticated `admin` user initializes canonical reusable agents & swarms once:
- `POST /api/v1/agents/bootstrap`
- Verify canonical agents & golden evaluation datasets via `GET /api/v1/agents` and `GET /api/v1/agents/evolution/datasets`.

---

## 2. Operational Procedures & Runbooks

### 2.1 Guardian L0 -> L2 Certification Promotion Procedure
Guardian MUST remain in **L0 (Observe Only)** until all institutional certification criteria pass:
1. Confirm `audit_all_secrets.py` returns `0` findings and both Alembic heads match deployed schemas.
2. Confirm Redis nonce replay store is online (`503` fail-closed must NOT trigger on healthy traffic).
3. Only after formal written security review: set `GUARDIAN_CERTIFIED=true` (Guardian & Platform) and `GUARDIAN_REMOTE_ACTIONS_ENABLED=true` (Platform). Even at L2, remote actions still require valid human admin approval snapshots on sensitive plans (`AGENT_PROMOTE`, high-risk recovery).

### 2.2 Agent Evolution Promotion & Emergency Rollback SOP
1. **Register Candidate (Never Auto-Promotes):** `POST /v1/agents/{agent_key}/generations`
2. **Evaluate Offline + Adversarial Security + Regression:** `POST /v1/agents/{agent_key}/generations/{version}/evaluate`
   - Any drop below thresholds (`overall_passed == false`) automatically transitions the candidate to `REJECTED`.
3. **Passive Shadow Validation:** `POST /v1/agents/{agent_key}/generations/{version}/shadow`
   - Verifies agreement and latency passively without mutating baseline outputs.
4. **Bounded Canary (1–25%):** `POST /v1/agents/{agent_key}/generations/{version}/canary`
5. **Dual Approval Promotion:**
   - Guardian clearance: `POST /api/v1/guardian/agents/{agent_key}/lifecycle/approve`
   - Platform human admin promotion: `POST /v1/agents/{agent_key}/generations/{version}/promote` with `guardian_approved=true`.
6. **Emergency Rollback:** `POST /v1/agents/{agent_key}/rollback` (or via Guardian `POST /api/v1/guardian/agents/{agent_key}/lifecycle/rollback`) immediately restores the previous approved `AgentVersion` and resets canary traffic to `0%`.

### 2.3 DR-DAE Deception Containment SOP
- If a high-severity decoy interaction or canary token trigger occurs, `GET /v1/deception/incidents` lists synthetic incident correlation leads.
- Execute defensive containment via `POST /v1/deception/environments/{env_key}/reset` to rotate synthetic tokens and reset decoy sessions. Never execute uploaded adversary payloads manually.
