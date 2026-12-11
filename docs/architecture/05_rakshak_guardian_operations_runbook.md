# Rakshak Guardian — Operational Runbook & System Specification

**Project:** Digital Rakshak  
**Subsystem:** Rakshak Guardian Autonomous Supervisory Intelligence & Resilience System  
**Classification:** Internal Operational System — Confidential  
**Version:** 1.0.0  

---

## 1. Executive Summary & System Hierarchy

Rakshak Guardian is a proprietary supervisory intelligence and autonomous resilience system designed to ensure the operational availability, cryptographic integrity, security, and continuity of the Digital Rakshak platform.

It is structured across three architectural tiers:

```
┌────────────────────────────────────────────────────────────────────────┐
│                        LEVEL 1 — GUARDIAN CORE                         │
│   Observer • Dependency Intelligence • Incident Correlator             │
│   Policy Authority • Coordinator • Recovery Verification Engine        │
└──────────────────────────────────┬─────────────────────────────────────┘
                                   │
┌──────────────────────────────────┴─────────────────────────────────────┐
│                 LEVEL 2 — 10 SPECIALISED ENGINES                       │
│  1. Sentinel Monitoring Engine          6. Threat Intelligence         │
│  2. Infrastructure Guardian             7. Evidence Integrity          │
│  3. Security Guardian                   8. Data Resilience             │
│  4. Workflow Guardian                   9. Continuity Guardian         │
│  5. AI Assurance Guardian              10. Notification & Escalation   │
└──────────────────────────────────┬─────────────────────────────────────┘
                                   │
┌──────────────────────────────────┴─────────────────────────────────────┐
│               LEVEL 3 — DIGITAL RAKSHAK SUBSYSTEMS                     │
│  PostgreSQL • Redis Streams • Neo4j • Outbox Workers • AI Runtimes     │
│  FastAPI • Bank Gateway • Evidence Vault • Next.js Frontend • APIs     │
└────────────────────────────────────────────────────────────────────────┘
```

---

## 2. Operating Philosophy & Lifecycle Contract

Guardian operates on a deterministic, 6-stage lifecycle loop:

$$\text{OBSERVE} \longrightarrow \text{UNDERSTAND} \longrightarrow \text{COORDINATE} \longrightarrow \text{ACT} \longrightarrow \text{VERIFY} \longrightarrow \text{IMPROVE}$$

1. **OBSERVE**: Engines probe platform components, collect telemetry, measure latencies, and record time-series metrics.
2. **UNDERSTAND**: The Dependency Graph and Incident Correlator aggregate symptoms, suppress cascading alerts (e.g. database pool exhaustion causing outbox latency), and assign deterministic P0–P4 severity ratings.
3. **COORDINATE**: Guardian Core synthesizes recovery proposals from responsible engines, evaluates the policy matrix, calculates blast radius, and checks cooldown budgets.
4. **ACT**: Permitted actions at L2+ are executed autonomously; high-risk actions are queued in the Command Center for human approval.
5. **VERIFY**: The originating engine independently verifies that the subsystem returned to a healthy state (`passed=True`). **No incident can transition to `RESOLVED` without a verified pass.**
6. **IMPROVE**: Every state transition, proposal, approval, action, and verification result is cryptographically appended to a tamper-evident SHA-256 hash chain.

---

## 3. Four-Tier Autonomy Governance Model

Each engine is assigned an autonomy level configured in `guardian_engines.autonomy_level`:

| Level | Name | Description | Execution Behavior |
|:---|:---|:---|:---|
| **L0** | **Observe Only** | Telemetry and health signal collection only. | No actions permitted; proposals are not created. |
| **L1** | **Recommend** | Diagnoses issues and generates proposed plans. | Never auto-executed. Always queued for human administrator approval. |
| **L2** | **Controlled Recovery** | Autonomous execution of pre-approved low/medium-risk actions. | Actions in `L2_ALLOWLIST` execute automatically; High-risk actions require human sign-off. |
| **L3** | **Governed Intervention** | Autonomous execution of high-risk actions with an emergency audit gate. | Only authorized under explicit chief administrator policy. |

### Non-Bypass Invariants (Hard-Coded Security Gates)
The Policy Authority (`guardian.core.policy`) enforces the following absolute constraints:
1. **Evidence Vault Immutability:** No recovery operation may ever modify, overwrite, delete, recalculate, or forge an evidence hash chain, Section 65B/63 certificate, or chain-of-custody record. Remediation is strictly read-only flagging (`FLAG_EVIDENCE_CHAIN_FOR_REVIEW`).
2. **No Automated Financial Freezes:** Statutory financial holds, account freezes, or formal legal notices cannot be executed by Guardian.
3. **No Credential or Permission Elevation:** Guardian cannot alter user roles, grant itself admin permissions, or modify user passwords.
4. **AI Safety Perimeter (`ANALYSIS_DEGRADED`):** An offline, rate-limited, or failing AI engine must **NEVER** produce an automated `SAFE` classification. Total AI failure trips the system into `ANALYSIS_DEGRADED`, routing citizen reports to human investigation queues.
5. **Anti-Flapping Cooldown:** Identical recovery actions on a subsystem must wait for a configurable cooldown window (default: 15 minutes) before re-attempting, with a maximum auto-retry budget of 3 attempts.

---

## 4. Specialised Engines Overview

### 1. Sentinel Monitoring Engine (`sentinel`)
- **Focus:** Continuous platform observation, connection pool metrics, API latencies, worker heartbeats.
- **Recovery Actions:** `REINITIALISE_CONNECTION_POOL`, `RECONNECT_REDIS`.

### 2. Infrastructure Guardian (`infrastructure_guardian`)
- **Focus:** PostgreSQL connection pool saturation, worker process stall detection, Redis memory backpressure.
- **Recovery Actions:** `REINITIALISE_CONNECTION_POOL`, `REQUEUE_STUCK_OUTBOX_EVENTS`, `RESTART_WORKER_PROCESS` (requires approval).

### 3. Security Guardian (`security_guardian`)
- **Focus:** Authentication brute-force spikes, API key abuse, replay attacks, session anomalies.
- **Recovery Actions:** `FLAG_SESSION_FOR_REVIEW`, `RATE_LIMIT_IP`, `SUSPEND_API_KEY`, `BLOCK_WEBHOOK_REPLAY`.

### 4. Workflow Guardian (`workflow_guardian`)
- **Focus:** Transactional outbox dead-letter queue (DLQ) accumulation, bank escalation SLA timeouts.
- **Recovery Actions:** `REQUEUE_STUCK_OUTBOX_EVENTS`, `OPEN_CIRCUIT_BREAKER`, `CLOSE_CIRCUIT_BREAKER`.

### 5. AI Assurance Guardian (`ai_assurance_guardian`)
- **Focus:** Groq Cloud API, Google Gemini, Ollama local inference, and PyTorch model health.
- **Recovery Actions:** `SWITCH_AI_PROVIDER_FALLBACK`, `ACTIVATE_ANALYSIS_DEGRADED`, `DEACTIVATE_ANALYSIS_DEGRADED`.

### 6. Threat Intelligence Guardian (`threat_intelligence_guardian`)
- **Focus:** Attack DNA knowledge graph synchronization, Neo4j cluster connectivity, mule account syndicates.
- **Recovery Actions:** `RECONNECT_NEO4J`.

### 7. Evidence Integrity Guardian (`evidence_integrity_guardian`)
- **Focus:** Bharatiya Sakshya Adhiniyam 2023 (BSA Section 63) SHA-256 evidence checkpoint verification.
- **Recovery Actions:** `FLAG_EVIDENCE_CHAIN_FOR_REVIEW` (strictly read-only).

### 8. Data Resilience Guardian (`data_resilience_guardian`)
- **Focus:** Cloud storage availability (Supabase Storage), backup snapshot timestamps, volume storage.
- **Recovery Actions:** `TRIGGER_BACKUP_VERIFICATION`.

### 9. Continuity Guardian (`continuity_guardian`)
- **Focus:** Operational continuity during systemic degradation, queue throttling, disaster mode.
- **Recovery Actions:** `PAUSE_QUEUE_PROCESSING`, `RESUME_QUEUE_PROCESSING`, `ACTIVATE_OFFLINE_MODE` (requires approval).

### 10. Notification and Escalation Engine (`escalation_guardian`)
- **Focus:** Multi-channel alerting (UI, Email, Webhook, SMS), alert-storm deduplication, on-call escalation ladders.
- **Recovery Actions:** `RETRY_FAILED_NOTIFICATION`, `DISPATCH_EMERGENCY_BROADCAST`.

---

## 5. Cryptographic Incident Hash-Chaining

Every incident lifecycle event is linked to its predecessor using canonical JSON serialization and SHA-256 hashing:

$$\text{hash}_n = \text{SHA-256}(\text{hash}_{n-1} \,\|\, \text{event\_type} \,\|\, \text{canonical\_payload} \,\|\, \text{timestamp})$$

Any modification of an event's payload, timestamp, or sequence breaks subsequent hashes in the chain, enabling immediate tamper detection by auditors.

---

## 6. Operational Procedures & Runbooks

### Runbook 1: Triaging a Critical (P0/P1) Incident
1. **Alert Reception:** On-call administrator receives alert via Webhook/Email/UI banner.
2. **Command Center Access:** Navigate to `/admin/guardian/incidents/[id]`.
3. **Inspect Diagnostics:**
   - Review primary affected subsystem and correlated downstream symptoms.
   - Inspect the initial telemetry snapshot and root-cause hypothesis.
4. **Review Recovery Plan:**
   - If an action was auto-executed (L2), verify the Execution Record and Verification Record.
   - If pending human approval, review proposed parameters, blast radius, and click **Approve** or **Reject** with rationale.
5. **Post-Resolution:** Verify the incident status shows `RESOLVED` with passing verification.

### Runbook 2: Responding to Total AI Blackout (`ANALYSIS_DEGRADED`)
1. When all AI endpoints fail, `ai_assurance_guardian` trips into `ANALYSIS_DEGRADED`.
2. Citizen reports remain accepted and saved, but automatic risk scoring is disabled.
3. Citizen cases are flagged with status `MANUAL_TRIAGE_REQUIRED` in the Police Workbench.
4. Once AI endpoints (Groq/Ollama) are restored, the engine verifies model ping and proposes `DEACTIVATE_ANALYSIS_DEGRADED`.
5. Upon confirmation, normal automated triage resumes.

### Runbook 3: Modifying Engine Autonomy Levels
1. Open Command Center: `/admin/guardian/engines`.
2. Locate target engine (e.g., `workflow_guardian`).
3. Select desired level (L0 to L3) from the dropdown.
4. The change takes effect immediately without application restart.

---

## 7. API Reference Summary

| Endpoint | Method | Auth | Description |
|:---|:---:|:---:|:---|
| `/api/v1/guardian/pulse` | `GET` | Admin | Real-time platform pulse snapshot and subsystem health |
| `/api/v1/guardian/engines` | `GET` | Admin | List all 10 engines with health, heartbeat, and autonomy |
| `/api/v1/guardian/engines/{name}` | `GET` | Admin | Detail and live health report for an engine |
| `/api/v1/guardian/engines/{name}/autonomy` | `PATCH` | Admin | Update autonomy level (L0–L3) |
| `/api/v1/guardian/incidents` | `GET` | Admin | Filterable incident registry (P0–P4, active/resolved) |
| `/api/v1/guardian/incidents/{id}` | `GET` | Admin | Full incident detail with cryptographic hash chain |
| `/api/v1/guardian/incidents/manual` | `POST` | Admin | Manually raise an operational incident |
| `/api/v1/guardian/recovery/pending` | `GET` | Admin | List recovery plans awaiting human approval |
| `/api/v1/guardian/recovery/{id}/approve` | `POST` | Admin | Approve pending plan for immediate execution |
| `/api/v1/guardian/recovery/{id}/reject` | `POST` | Admin | Reject pending plan with mandatory reason |
| `/api/v1/guardian/metrics` | `GET` | Admin | Query time-series telemetry metrics |
| `/api/v1/guardian/cron/observe` | `POST` | Cron Secret | External/Serverless scheduled observation trigger |

---

## 8. Isolated Standalone Service (`services/guardian/`) & Rollback Cutover

The standalone Guardian supervisory control plane (`guardian_app`) resides under `services/guardian/` in the `DigitalRakshak` repository while preserving complete logical, persistence, and runtime separation from `backend/`:

- **Code & Transport Isolation:** `services/guardian/guardian_app/` imports zero modules from `backend/`. Production communication crosses strictly over signed HMAC-SHA256 HTTP contracts (`/v1/internal/guardian/telemetry/platform`, `/v1/internal/guardian/telemetry/swarms`, `/v1/internal/guardian/telemetry/deception`, and `GUARDIAN_BRIDGE_MODE=proxy` via `backend/api/v1/guardian_proxy.py`).
- **Database & Cache Isolation:** `services/guardian/alembic/` (`0001_initial_guardian_schema`, `0002_swarm_supervision_tables`) targets a dedicated PostgreSQL (`GUARDIAN_DATABASE_URL`, Docker port `5455`) and Redis (`GUARDIAN_REDIS_URL`, Docker port `6380`) stack configured in `services/guardian/docker-compose.yml`.
- **Certification Gate:** The standalone control plane stays locked at **L0 Observe** until Phase 0.5A certification (`GUARDIAN_CERTIFIED=true`).
- **Rollback Safety:** Legacy `backend/guardian/` and `backend/runtime/guardian_daemon.py` remain preserved so `GUARDIAN_BRIDGE_MODE=legacy` serves as an immediate fallback during staged cutover.
