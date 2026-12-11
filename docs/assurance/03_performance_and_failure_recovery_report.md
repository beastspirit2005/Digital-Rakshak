# Digital Rakshak — Phase 11 Performance & Failure Recovery Report

**Document ID:** DR-P11-PERF-REC-01  
**Date:** 2026-12-11  

---

## 1. Observed Performance & Build Metrics

| Metric | Observed Measurement | Source / Command |
| :--- | :--- | :--- |
| **Phases 1–11 Architecture Suite (73 tests)** | **47.90s** (`~0.66s/test` incl. ASGI setup & ML init) | `pytest` on 12 phase/bridge modules |
| **Full Offline Backend Regression (288 tests)** | **85.54s** (`0` failures, `0` skipped) | `pytest tests/ --ignore=<11 live/legacy modules>` |
| **Standalone Guardian Test Suite (14 tests)** | **1.27s** (`0` failures, `0` skipped) | `services/guardian`: `pytest tests/ -v` |
| **Next.js Production Bundle Build (54 routes)** | **15s** total (`3.6s` compile, `5.7s` `tsc`, `481ms` static gen) | `npm --prefix frontend run build` |
| **Guardian Admin Proxy HTTP Timeout & Circuit** | `3.0s` request timeout; circuit opens after `3` consecutive failures for `15.0s` cooldown | `backend/api/v1/guardian_proxy.py` |
| **Redis Stream Reconnect Cooldown** | `30.0s` cooldown between failed connects with `asyncio.wait_for(..., timeout=0.5)` ping bound | `backend/infrastructure/event_bus/redis_streams.py` |
| **PostgreSQL Async Pool Settings** | `pool_size=15`, `max_overflow=10`, `pool_timeout=30s`, `pool_recycle=300s`, `pool_pre_ping=True` | `backend/infrastructure/db/session.py` |

---

## 2. Failure Recovery Verification Matrix

| Failure Mode | Detection / Containment Mechanism | Verified Recovery Behavior |
| :--- | :--- | :--- |
| **PostgreSQL Connection Outage** | FastAPI handlers for `OperationalError`, `InterfaceError`, `SQLAlchemyTimeoutError` in `backend/main.py` | Returns HTTP `503` (`DATABASE_UNAVAILABLE`, `status: degraded`) with valid CORS headers instead of unhandled `500` crash. |
| **Redis Streams / Nonce Store Interruption** | Outbox flusher catches Redis lookup/publish errors; HMAC verifier fails closed | `TaskDispatchService.flush_outbox_to_streams` transitions claimed events to `RETRY_SCHEDULED` and clears `locked_by` leases; `verify_guardian_hmac_request` rejects requests with `503` instead of bypassing replay checks. |
| **Standalone Guardian Unreachable** | Bounded `3.0s` timeout + `3`-strike circuit breaker in `guardian_proxy.py` | Platform investigations & public routes remain unaffected; `GET /v1/guardian/pulse` returns `200` with `guardian_reachable: false`, `overall_status: "UNAVAILABLE"`. |
| **DR-IO Orchestrator Execution Crash** | `try/except` around `distributor.execute_plan` in `backend/raic/drio/orchestrator.py` | Transitions `InvestigationPlan.status` to `"FAILED"`, logs `DRIO_ORCHESTRATOR_EXECUTION_FAILED` audit event, and emits degraded report (`DEGRADED_OR_INCOMPLETE`) flagged for human review. |
| **Agent Unavailability / Isolation** | `TaskDispatchService.create_task` & `TaskDistributionEngine` runtime guard | Isolated/unavailable agents rejected (`TaskAuthorizationError`); missing runtime adapters emit scoped error contracts without halting peer DAG branches. |
| **Agent Timeout / Slow Branch** | `asyncio.wait_for(..., timeout=float(spec.timeout_seconds))` per DAG task | Timed-out branch records `FAILED` contract cleanly while sibling branches in the same DAG layer finish normally. |
| **Swarm Sustained Degrade -> Failover** | `GuardianSwarmSupervisor` requires `>=2` consecutive abnormal samples, checks capability compatibility & cooldown | Opens circuit (`OPEN`), recommends L0 failover; when L2-certified, `SWARM_FAILOVER_REDIRECT` isolates primary, promotes standby, requeues idempotent tasks, and flags non-idempotent tasks as `RECONCILIATION_REQUIRED`. |
| **Candidate Agent Regression / Post-Promo Degradation** | `EvolutionEvaluator` + `EvolutionGovernor` regression & security gates + `rollback_generation` | Rejects regressions/prompt-injection failures prior to shadow/canary; instant rollback reverts `AgentDefinition.current_version` to last approved `AgentVersion` and zeros canary traffic. |
| **DR-DAE Canary Compromise** | Isolated `ISOLATED_SYNTHETIC` boundary, separate SHA-256 hashed canary tokens | Revokes canary token/session, creates incident, preserves immutable interaction hash chain, and resets decoy state without touching production Evidence Vault or cases. |
