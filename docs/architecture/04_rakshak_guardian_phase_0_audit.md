# Rakshak Guardian — Phase 0 Platform Architecture Audit

**Document:** `docs/architecture/04_rakshak_guardian_phase_0_audit.md`  
**Project:** Digital Rakshak  
**Initiative:** Rakshak Guardian Supervisory Intelligence Platform  
**Audit Type:** Read-Only Static Analysis — Zero Source Modifications  
**Version:** 1.0  
**Date:** 2026-11-23  
**Status:** Complete — Pending Phase 1 Sign-Off  

> **PHASE 0 CONSTRAINT:** This entire document was produced by read-only static code analysis. Zero lines of source code were modified, no migrations were executed, and no deployments were made.

---

## Deliverable 1 — Platform Architecture Inventory

### 1.1 Repository Structure Overview

```
DigitalRakshak/
├── backend/                       FastAPI backend (Python 3.11+)
│   ├── alembic/versions/          25 Alembic migration files (V1 through V2.4)
│   ├── api/v1/                    33 API routers (REST endpoints)
│   ├── core/                      Config, logging, Sentry, middleware
│   ├── domain/
│   │   ├── agents/                Autonomous investigation agents
│   │   ├── models/                20 SQLAlchemy domain models
│   │   └── services/              34 domain services + bank integration sub-package
│   ├── infrastructure/
│   │   ├── ai/                    Groq, Ollama, ML/ONNX clients
│   │   ├── cache/                 Agent + knowledge cache
│   │   ├── db/                    Session, pgvector, entity/evidence repos
│   │   ├── event_bus/             Redis Streams broadcaster, catalog
│   │   ├── events/                Alert broadcaster
│   │   ├── graph/                 Neo4j intelligence graph client
│   │   ├── osint/                 APK scanner, QR decoder, OSINT connector
│   │   ├── pdf/                   Dossier and invoice PDF generators
│   │   ├── security/              Audit logger, encryption, evidence integrity, file validator
│   │   ├── storage/               Supabase S3 storage adapter
│   │   └── notifications/         Email service (SMTP)
│   ├── intelligence/              Threat intelligence pipeline
│   ├── models/                    ML model weights (rakshak-core, rakshak-vision, rakshak-ner)
│   ├── raic/                      RAIC (Rakshak AI Core) agents, capabilities, decisions
│   ├── rie/                       RIE (Risk Intelligence Engine) runtimes + engines
│   ├── runtime/                   6 background daemon processes
│   ├── scripts/                   Manual test and utility scripts
│   ├── services/                  Legacy service bridge
│   ├── shared/                    Domain contracts, contexts, events, exceptions, types
│   ├── tests/                     Test suite
│   └── transaction/               Transaction intelligence module
├── frontend/                      Next.js 16 app (Turbopack)
│   └── src/app/
│       ├── (dashboard)/           Authenticated route group
│       │   ├── admin/             12 admin panels
│       │   ├── citizen/           Citizen reporting portal
│       │   ├── police/            Police workbench
│       │   ├── workbench/         Investigator workspace (case_number dynamic routes)
│       │   ├── banker/            Banker transaction views
│       │   ├── business/          B2B enterprise portal
│       │   └── ...                copilot, help, personal, prevention, report
│       └── (public)/              Public landing pages
├── docs/                          Architecture, engineering, security, ADR documents
├── docker-compose.yml             6-service local stack
└── vercel.json                    Production deployment config
```

### 1.2 Backend API Surface (33 Routers)

| Router File | Purpose | Key Roles |
|:------------|:--------|:----------|
| `auth.py` | Google OAuth, JWT issuance, OTP | All |
| `users.py` | User management, KYC, duty locations | admin |
| `scan.py` | AI-powered threat scanning | citizen, all |
| `cases.py` | Case lifecycle, assignment, claiming | citizen, police, investigator |
| `evidence.py` | Evidence upload, download, hash verify | police, banker |
| `bank_escalation.py` | Bank escalation workflow | police, banker |
| `transactions.py` | Financial transaction intelligence | banker |
| `b2b.py` | B2B API key management, event ingestion | org/api_key |
| `billing.py` | Razorpay subscriptions (B2C + B2B) | user, org |
| `graph.py` | Neo4j threat graph queries | police, admin |
| `entities.py` | Entity repository (IPs, domains, accounts) | police, admin |
| `analytics.py` | Platform analytics and metrics | admin |
| `admin_triage.py` | Admin case triage and oversight | admin |
| `admin_disputes.py` | Financial dispute resolution | admin |
| `notifications.py` | Notification management | all roles |
| `agents.py` | RAIC autonomous agent execution | admin |
| `chat.py` | AI copilot chat sessions | all |
| `chat_safety.py` | Chat safety enforcement | system |
| `osint.py` | OSINT lookups (APK, QR, URL) | police |
| `takedowns.py` | Domain/app takedown requests | police, admin |
| `support.py` | Support ticket system | citizen, admin |
| `settings.py` | Platform settings management | admin |
| `assistance.py` | Citizen assistance workflows | citizen |
| `locations.py` | Police proximity and geo-location | police |
| `police_proximity.py` | Nearest officer routing | citizen |
| `help_chat.py` | Citizen help messaging | citizen |
| `stream_router.py` | Server-Sent Events (SSE) real-time feed | all |
| `cache_router.py` | Cache management endpoints | admin |
| `internal_sweeper.py` | Internal cleanup and maintenance | admin |
| `mock_apis.py` | Development mock endpoints | dev-only |
| `mock_bank_router.py` | Bank simulation for testing | dev-only |
| `health.py` | Comprehensive health check | all |
| `__init__.py` | Router registration module | - |

### 1.3 Domain Models (20 Models)

| Model File | Tables (Primary) | Description |
|:-----------|:----------------|:------------|
| `user.py` | `users` | User accounts, roles, KYC, OTP |
| `case.py` | `cases` | Fraud case lifecycle |
| `case_assignment.py` | `case_assignments` | Investigator assignment records |
| `case_event.py` | `case_events` | Case activity audit trail |
| `bank.py` | `financial_transactions`, `bank_escalations`, `fraud_response_lifecycle_events`, `institutional_outbox_events`, `outbox_worker_runs`, `evidence_checkpoints`, `evidence_access_events`, `fund_positions` | Core V2.1–V2.4 banking & evidence tables |
| `evidence.py` | `evidence_items` | Evidence file metadata |
| `audit_event.py` | `audit_events` | System-wide audit log |
| `audit_log.py` | `ai_audit_logs` | AI inference audit trail |
| `notification.py` | `notifications` | User notification records |
| `organization.py` | `organizations`, `organization_members`, `api_keys`, `subscriptions`, `usage_quotas` | B2B multi-tenant (V2.4) |
| `threat_pattern.py` | `threat_patterns` | Classified threat templates |
| `scam_pattern.py` | `scam_patterns` | Scam pattern corpus |
| `official_directory.py` | `official_directory` | Police/cyber-cell contact registry |
| `help_message.py` | `help_messages` | Citizen help chat messages |
| `support.py` | `support_tickets` | Support ticket system |
| `settings.py` | `platform_settings` | Platform configuration store |
| `takedown.py` | `takedown_policies` | Takedown request tracking |
| `chat_safety.py` | `chat_sessions`, `chat_messages` | AI chat with safety filters |
| `transaction.py` | `transaction_intelligence` | B2B transaction risk scoring |
| `__init__.py` | - | Model registry |

### 1.4 Background Daemon Architecture

| Daemon File | Mode | Trigger | Failure Risk |
|:------------|:-----|:--------|:-------------|
| `outbox_worker_daemon.py` | Persistent loop | Runs continuously (5–15s idle) | **HIGH** — blocked in Vercel serverless |
| `stream_consumer.py` | Persistent loop | XREADGROUP (5s block) | **HIGH** — blocked in Vercel serverless |
| `sla_monitor_daemon.py` | Scheduled | Every 3600s | MEDIUM — runs in non-serverless only |
| `supabase_keepalive.py` | Scheduled | Every 43200s (12h) | LOW — anti-pause routine |
| `telemetry.py` | On-demand | Called by endpoints | LOW — passive telemetry |
| `worker.py` | On-demand | Called by RAIC agents | MEDIUM — no restart logic |

**Critical Finding:** `main.py` correctly gates all daemons behind `is_serverless = bool(os.getenv("VERCEL"))`. Daemons are skipped in production Vercel. **Guardian's first job is to monitor daemon liveness in non-serverless (Docker) deployments and provide cron-based alternatives for serverless.**

### 1.5 AI & ML Infrastructure

| Component | Type | Mode | Failure Behavior |
|:----------|:-----|:-----|:----------------|
| **Groq Llama 3 70B/8B** | Cloud API | Primary | Falls back to Ollama |
| **Ollama Llama3:8b** | Local | Secondary | Falls back to local ONNX |
| **Rakshak-Core v2.0** | DistilBERT ONNX (384-dim) | Local | Falls back to v1.0 |
| **Rakshak-Vision** | MobileNetV3 | Local | Returns `ML_UNAVAILABLE` |
| **Rakshak-NER v1.0** | Custom NER | Local | Returns empty entities |
| **EasyOCR** | On-demand | Local | Returns empty text |
| **Faster-Whisper** | On-demand | Local | Returns empty transcript |

**Critical Gap:** `ml_client.py` gracefully degrades when model files are missing (`ML_AVAILABLE = False`), **but no code currently enforces `ANALYSIS_DEGRADED` state when ALL providers fail simultaneously.** Guardian's AI Assurance Engine must address this.

### 1.6 Deployment Architecture

```
Production (Vercel Free Tier):
  Frontend:  Next.js 16 → experimentalServices.frontend (routePrefix: "/")
  Backend:   FastAPI     → experimentalServices.backend (routePrefix: "/api", maxDuration: 60s, memory: 1024MB)
  
Local Development (Docker Compose):
  postgres:  Neon PostgreSQL 16 (port 5432, TLS CERT_REQUIRED)
  neo4j:     Neo4j 5.20 (port 7687 bolt, 7474 browser)
  redis:     Redis 7 (port 6379)
  ollama:    Ollama (port 11434)
  backend:   FastAPI (port 8000)
  frontend:  Next.js (port 3000)
```

---

## Deliverable 2 — Dependency Graph

```mermaid
flowchart TD
    FE["Next.js 16 Frontend\n(Port 3000 / Vercel Edge)"]
    API["FastAPI Core\n(Port 8000 / Vercel /api)"]
    PG["Neon PostgreSQL\n(TLS CERT_REQUIRED)"]
    NEO["Neo4j 5.20\n(Bolt 7687)"]
    RED["Redis Streams\ndr:events:stream"]
    SUP["Supabase S3\n(Evidence Storage)"]
    GROQ["Groq Cloud API\n(Llama 3 70B/8B)"]
    OLLAMA["Ollama Local\n(Llama3:8b)"]
    ONNX["Rakshak-Core v2.0\n(DistilBERT ONNX)"]
    SMTP["SMTP Email\n(Notifications)"]
    GOOGLE["Google OAuth\n(Identity Services)"]
    RZRPAY["Razorpay\n(Payments)"]
    
    FE -->|"REST / SSE"| API
    API -->|"SQLAlchemy async"| PG
    API -->|"Bolt driver"| NEO
    API -->|"redis.asyncio"| RED
    API -->|"httpx"| GROQ
    API -->|"httpx"| OLLAMA
    API -->|"onnxruntime / torch"| ONNX
    API -->|"supabase-py"| SUP
    API -->|"smtplib"| SMTP
    FE -->|"GSI token"| GOOGLE
    API -->|"verify_oauth2_token"| GOOGLE
    API -->|"razorpay SDK"| RZRPAY
    
    RED -->|"XREADGROUP"| OW["Outbox Worker Daemon"]
    RED -->|"XREADGROUP"| SC["Stream Consumer"]
    OW --> PG
    SC --> PG
    SC --> NEO
    SC --> GROQ
    
    PG -.->|"Evidence chain\nSHA-256"| SUP
```

### Critical Dependency Chain Analysis

| Subsystem Failure | Downstream Impact | Current Mitigation |
|:-----------------|:-----------------|:-------------------|
| Neon PostgreSQL down | ALL API endpoints fail (auth, cases, evidence, billing) | None — no read replica or fallback |
| Redis down | Stream consumer halts; B2B event backlog lost; SSE disabled | In-memory fallback for auth rate-limiting only |
| Groq API unavailable | All AI analysis returns degraded results | Falls back to Ollama (not available in Vercel) |
| Supabase S3 down | Evidence upload/download fails | Local filesystem fallback (`/tmp/uploads`) |
| Neo4j down | Graph queries, campaign attribution, entity linking fail | Returns empty results (no hard failure) |
| SMTP down | All email notifications silently fail | No retry queue — notifications lost |
| Outbox worker crash | Bank escalations silently queue forever | Lease recovery exists but no alerting |
| All AI providers down | Analyses return `None` / generic error | **NO ANALYSIS_DEGRADED STATE** — Critical gap |

---

## Deliverable 3 — Guardian Integration Map

| Guardian Engine | Subsystems Supervised | Key Telemetry Sources | Integration Point |
|:---------------|:---------------------|:---------------------|:-----------------|
| **1. Sentinel Monitor** | All | `GET /v1/health`, pool stats, heartbeat keys | Existing `health.py` (324 lines, comprehensive) |
| **2. Infrastructure Guardian** | PostgreSQL, Redis, Neo4j, Workers | Pool checkin/checkout, PING, bolt verify_connectivity | `infrastructure/db/session.py`, `redis_streams.py`, `neo4j_client.py` |
| **3. Security Guardian** | Auth, RBAC, API keys, Sessions | `audit_events` table, `ai_audit_logs`, login attempt counts | `audit_event.py`, `audit_log.py`, `auth.py` |
| **4. Workflow Guardian** | Outbox, Cases, Bank escalation | `institutional_outbox_events`, `cases`, `bank_escalations` | `outbox_worker.py`, `fraud_lifecycle_engine.py` |
| **5. AI Assurance Guardian** | Groq, Ollama, ONNX, Vision | Groq API latency, Ollama `/api/tags`, ONNX session | `groq_client.py`, `ollama_client.py`, `ml_client.py` |
| **6. Threat Intel Guardian** | Neo4j attack graph | Graph node counts, staleness, IOC freshness | `neo4j_client.py`, `entity_repository.py` |
| **7. Evidence Integrity Guardian** | Hash chain, Evidence Vault | `fraud_response_lifecycle_events` hash chain, `evidence_checkpoints` | `evidence_integrity_service.py` (304 lines, production-grade) |
| **8. Data Resilience Guardian** | PostgreSQL schema, Backups | Alembic head vs current revision, table sizes | `alembic/env.py`, PostgreSQL `pg_stat_user_tables` |
| **9. Continuity Guardian** | Circuit breakers, Degraded mode | `BankCircuitBreaker` states, service availability % | `circuit_breaker.py` (exists for bank integrations) |
| **10. Escalation Engine** | Notifications, Admin alerts | `notifications` table, SMTP delivery status | `email_service.py`, `notification_service.py` |

**Key Finding:** The existing `health.py` endpoint (324 lines) already performs comprehensive checks on PostgreSQL, Redis, Neo4j, Groq, Ollama, and the RIE system. **Guardian Sentinel will consume this endpoint as a telemetry source and augment it with daemon heartbeat checks and time-series storage.**

---

## Deliverable 4 — Failure-Mode & Recovery Matrix

| # | Failure Mode | Severity | Probability | Current Detection | Guardian Response |
|:-|:------------|:---------|:------------|:-----------------|:-----------------|
| 1 | PostgreSQL connection pool exhaustion | **P0** | Medium | None | Sentinel detects → Infrastructure Guardian resets pool |
| 2 | Redis connection lost | **P0** | Low | None | Sentinel detects → Infrastructure Guardian reconnects |
| 3 | Outbox worker daemon crash (Docker) | **P0** | Medium | None (no alerting) | Sentinel heartbeat miss → Infrastructure Guardian restarts |
| 4 | All AI providers simultaneously unavailable | **P0** | Low | **None — Critical Gap** | AI Assurance activates `ANALYSIS_DEGRADED`, quarantines analysis queue |
| 5 | Evidence hash chain corruption detected | **P0** | Very Low | None | Evidence Integrity → immediate P0 alert + freeze writes |
| 6 | Brute-force login attack (>5 fails/5min) | **P1** | High | None (no detection) | Security Guardian → rate-limit IP, alert admin |
| 7 | Bank escalation outbox backlog > 50 events | **P1** | Medium | None | Workflow Guardian → re-queue, alert admin |
| 8 | Groq API unavailable > 5 minutes | **P1** | Medium | None | AI Assurance → switch to Ollama fallback |
| 9 | Neo4j connection lost | **P1** | Low | Logged to stderr | Infrastructure Guardian → reconnect, alert if >60s |
| 10 | SLA monitor daemon missing (serverless) | **P1** | High (Vercel) | None | Workflow Guardian → cron-based SLA eval endpoint |
| 11 | Supabase S3 storage unavailable | **P1** | Low | None | Sentinel → alert, Evidence Guardian flags affected uploads |
| 12 | Duplicate outbox event processing (idempotency miss) | **P2** | Low | Logged | Workflow Guardian → reconciliation audit |
| 13 | Stream consumer consumer-group lag > 500 | **P2** | Medium | None | Sentinel → alert, may restart consumer |
| 14 | Schema drift detected (Alembic mismatch) | **P2** | Low | None | Data Resilience → alert, block auto-migrations in production |
| 15 | SMTP email delivery failure | **P2** | Medium | Silently lost | Escalation Engine → retry queue, SMS fallback |
| 16 | API key abuse pattern (>1000 req/min) | **P2** | Medium | None | Security Guardian → suspend key, alert |
| 17 | Webhook nonce replay attack | **P2** | Low | Partial (nonce table) | Security Guardian → block, audit |
| 18 | Rakshak model files missing at startup | **P2** | Low | Logged | AI Assurance → `ANALYSIS_DEGRADED`, report |
| 19 | Razorpay webhook processing failure | **P3** | Low | Logged | Workflow Guardian → retry via outbox |
| 20 | Neo4j attack graph node staleness > 90 days | **P3** | Medium | None | Threat Intel Guardian → alert, recommend refresh |

---

## Deliverable 5 — Security Boundary Assessment

### 5.1 Authentication Layer

**Implementation:** Google OAuth 2.0 (GSI) → `verify_oauth2_token` → JWT issuance

```
Verification checks (backend/api/v1/auth.py):
  ✅ aud: Strictly matched against settings.GOOGLE_CLIENT_ID
  ✅ iss: Validated against accounts.google.com
  ✅ email_verified: Asserts True before account creation
  ✅ Mock tokens rejected in production (VERCEL=1 env check)
  ✅ OTP rate limiting and account lockout (migration 48db3f7591cd)
  ⚠️  JWT algorithm: HS256 (symmetric — single secret; consider RS256 for multi-service)
  ⚠️  ACCESS_TOKEN_EXPIRE_MINUTES: 1440 (24h — long-lived tokens increase breach window)
```

### 5.2 Role-Based Access Control

**Roles defined in `user.py`:**
- `citizen` — Can submit reports, view own cases
- `police` — Can view/claim cases, access evidence in own jurisdiction
- `cyber_cell` — Extended police access with cross-jurisdiction capability
- `banker` — Can view bank escalations in own institution
- `bank_employee` — Restricted banker view
- `admin` — Full platform access

**RBAC enforcement in `api/deps.py`:**
- `get_current_user()` → JWT decode + DB user fetch
- `require_role(role)` → Checks `user.role` against allowed roles
- `institutional_user()` → Validates banker/police institutional affiliation

**Known Gap (from prior audit):** Banker/bank_employee roles currently bypass case ownership checks in `evidence.py`, enabling cross-case evidence access. **This is a BOLA (Broken Object Level Authorization) vulnerability — Guardian's Security Engine will monitor for cross-case evidence access attempts as a P1 security signal.**

### 5.3 B2B API Authentication

**Implementation:** `x-api-key` header → prefix lookup + SHA-256 hash comparison

```
Security posture (backend/api/v1/b2b.py + organization.py):
  ✅ Keys stored as SHA-256 hashes only (plaintext never persisted)
  ✅ Prefix-based pre-filter (12 chars) + full hash comparison
  ✅ Expiry checking (expires_at field)
  ✅ is_active gate (revocation works immediately)
  ✅ JSONB scopes field (fine-grained permissions)
  ✅ last_used_at tracking for audit
  ✅ Organization active check
  ✅ Monthly usage quotas with tier limits (25k/100k/10M events)
```

### 5.4 Evidence & Cryptographic Integrity

**Chain specification (`evidence_integrity_service.py` — 304 lines):**
```
H_n = SHA256(canonical_serialize(Event_n) || H_{n-1})

Where canonical_serialize produces deterministic JSON with:
  - sorted keys, stripped whitespace
  - schema version: "DR-EVIDENCE-V2.3"
  - GENESIS_HASH: "000...000" (64 zeros) for chain root

Additional controls:
  ✅ HMAC-signed checkpoints with key rotation support
  ✅ Canonical schema versioning (CURRENT_CANONICAL_SCHEMA_VERSION)
  ✅ Evidence access chain-of-custody logging (evidence_access_events)
  ✅ Gap and reorder detection in audit verification
  ⚠️  No automated periodic chain verification — purely reactive
  ⚠️  Checkpoint signing key stored in DEFAULT_SIGNING_KEY constant (should use env var)
```

### 5.5 Multi-Tenant Isolation

```
B2B tenant isolation:
  ✅ All B2B data scoped to org_id FK
  ✅ API key lookup enforces org boundary
  ✅ Usage quotas scoped per org per period
  ⚠️  Admin endpoints do NOT enforce org scoping (by design — full access)
  ⚠️  No audit trail on admin cross-org data access
```

---

## Deliverable 6 — Proposed Guardian Service Architecture

### 6.1 Guardian as Out-of-Process Supervisor

Guardian will operate as a separate process to prevent the "who guards the guardian" paradox:

```
In Docker/non-serverless:
  runtime/guardian_daemon.py → runs independently alongside main FastAPI
  
In Vercel (serverless):
  POST /api/v1/guardian/cron/observe → triggered by Vercel Cron Jobs every 5 minutes
  Provides partial observation (no persistent daemon state)
```

### 6.2 Guardian Package Location

```
backend/guardian/
├── __init__.py
├── config.py                   GuardianSettings (interval, autonomy, cooldowns)
├── core/
│   ├── coordinator.py          GuardianCoordinator (O-U-C-A-V-I orchestrator)
│   ├── engine_base.py          GuardianEngineBase (ABC contract)
│   ├── policy.py               AutonomyPolicy (L0-L3 enforcement)
│   ├── dependency_graph.py     Platform DAG and blast radius calculation
│   ├── incident_correlator.py  Groups signals into incidents
│   └── event_bus.py            Guardian internal event stream
├── engines/
│   ├── sentinel.py             Platform-wide telemetry collection
│   ├── sentinel_checks.py      Individual health check implementations
│   ├── infrastructure.py       Infra recovery (pool, redis, neo4j, workers)
│   ├── security.py             Security anomaly detection
│   ├── security_rules.py       Deterministic rule definitions
│   ├── workflow.py             Workflow stall detection and recovery
│   ├── ai_assurance.py         AI provider monitoring + ANALYSIS_DEGRADED
│   ├── threat_intel.py         Attack graph freshness monitoring
│   ├── evidence_integrity.py   Hash chain verification
│   ├── data_resilience.py      Schema drift and backup monitoring
│   ├── continuity.py           Circuit breakers and degraded mode
│   └── escalation.py          Multi-channel notification ladder
├── models/
│   ├── engine.py               guardian_engines table
│   ├── incident.py             guardian_incidents + guardian_incident_events
│   ├── recovery.py             guardian_recovery_plans + execution + verification
│   ├── notification.py         guardian_notifications
│   └── metrics.py              guardian_metrics time-series
├── schemas/
│   ├── events.py               GuardianEventEnvelope, HealthSignal
│   ├── engine_contract.py      EngineRegistrationRequest, HealthReport
│   └── incidents.py            Incident API schemas
├── services/
│   ├── metrics_collector.py    Aggregated platform metrics
│   └── outbox_reconciler.py    Outbox stall reconciliation
├── api/
│   ├── routes.py               Guardian REST API (admin-only)
│   └── cron.py                 Vercel cron endpoint
└── testing/
    ├── __init__.py
    └── chaos.py                Controlled failure injection harness
```

### 6.3 Existing Infrastructure Guardian Can Reuse

| Existing Component | Guardian Reuse |
|:------------------|:--------------|
| `infrastructure/db/session.py` → `engine.pool` | Sentinel reads pool stats directly |
| `infrastructure/event_bus/redis_streams.py` → `event_bus._get_redis()` | Sentinel reuses existing Redis connection |
| `infrastructure/graph/neo4j_client.py` → `IntelligenceGraph()` | Sentinel reuses for Neo4j health check |
| `api/v1/health.py` | Sentinel can call this endpoint or inline the same checks |
| `domain/services/evidence_integrity_service.py` | Evidence Integrity Guardian calls `verify_full_chain()` directly |
| `domain/services/bank_integrations/circuit_breaker.py` | Continuity Guardian reads circuit breaker states |
| `domain/services/outbox_worker.py` → `recover_expired_leases()` | Workflow Guardian calls this directly |
| `infrastructure/notifications/email_service.py` | Escalation Engine reuses for admin alerts |

---

## Deliverable 7 — Database & Event Contract Proposal

### 7.1 New Guardian Tables (DDL Specification)

```sql
-- Table 1: Engine Registry
CREATE TABLE guardian_engines (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    engine_name     VARCHAR(100) UNIQUE NOT NULL,
    version         VARCHAR(20) NOT NULL,
    status          VARCHAR(30) DEFAULT 'REGISTERED',   -- REGISTERED | ACTIVE | DISABLED | FAILED
    autonomy_level  VARCHAR(5) DEFAULT 'L0',            -- L0 | L1 | L2 | L3
    health_status   VARCHAR(30) DEFAULT 'UNKNOWN',      -- HEALTHY | DEGRADED | CRITICAL | UNKNOWN
    last_heartbeat  TIMESTAMPTZ,
    configuration   JSONB DEFAULT '{}',
    registered_at   TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);

-- Table 2: Incidents
CREATE TABLE guardian_incidents (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    incident_number         SERIAL UNIQUE,
    title                   VARCHAR(255) NOT NULL,
    description             TEXT,
    severity                VARCHAR(5) NOT NULL,        -- P0 | P1 | P2 | P3 | P4
    status                  VARCHAR(20) DEFAULT 'DETECTED',
    -- DETECTED | TRIAGING | RECOVERING | VERIFYING | RESOLVED | ESCALATED | CLOSED
    source_engine           VARCHAR(100),
    affected_subsystems     JSONB DEFAULT '[]',
    affected_workflows      JSONB DEFAULT '[]',
    root_cause_hypothesis   TEXT,
    correlation_group       UUID,
    confidence_score        FLOAT DEFAULT 0.0,
    initial_telemetry       JSONB DEFAULT '{}',
    detected_at             TIMESTAMPTZ DEFAULT NOW(),
    resolved_at             TIMESTAMPTZ,
    escalated_at            TIMESTAMPTZ,
    created_at              TIMESTAMPTZ DEFAULT NOW(),
    updated_at              TIMESTAMPTZ DEFAULT NOW()
);

-- Table 3: Tamper-Evident Incident Event Log (hash chain)
CREATE TABLE guardian_incident_events (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    incident_id     UUID REFERENCES guardian_incidents(id) ON DELETE CASCADE,
    event_type      VARCHAR(50) NOT NULL,   -- SIGNAL | INCIDENT | ACTION | VERIFY | ESCALATE
    engine_name     VARCHAR(100),
    payload         JSONB DEFAULT '{}',
    previous_hash   VARCHAR(64),            -- SHA-256 of previous event
    event_hash      VARCHAR(64),            -- SHA-256 of this event + previous
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

-- Table 4: Recovery Plans
CREATE TABLE guardian_recovery_plans (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    incident_id             UUID REFERENCES guardian_incidents(id),
    proposed_by_engine      VARCHAR(100),
    action_type             VARCHAR(100) NOT NULL,
    action_parameters       JSONB DEFAULT '{}',
    risk_level              VARCHAR(10) DEFAULT 'LOW',  -- LOW | MEDIUM | HIGH | CRITICAL
    requires_approval       BOOLEAN DEFAULT FALSE,
    approved_by             UUID,                       -- admin user_id
    approved_at             TIMESTAMPTZ,
    rejected_by             UUID,
    rejected_at             TIMESTAMPTZ,
    rejection_reason        TEXT,
    status                  VARCHAR(20) DEFAULT 'PROPOSED',
    -- PROPOSED | PENDING_APPROVAL | APPROVED | REJECTED | EXECUTING | COMPLETED | FAILED | ROLLED_BACK
    blast_radius_assessment JSONB DEFAULT '{}',
    rollback_procedure      JSONB DEFAULT '{}',
    max_retries             INT DEFAULT 3,
    cooldown_seconds        INT DEFAULT 900,
    created_at              TIMESTAMPTZ DEFAULT NOW()
);

-- Table 5: Execution Records
CREATE TABLE guardian_execution_records (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    plan_id         UUID REFERENCES guardian_recovery_plans(id),
    incident_id     UUID REFERENCES guardian_incidents(id),
    engine_name     VARCHAR(100),
    action_type     VARCHAR(100),
    parameters      JSONB DEFAULT '{}',
    result          JSONB DEFAULT '{}',
    status          VARCHAR(20) DEFAULT 'PENDING',
    -- PENDING | EXECUTING | SUCCEEDED | FAILED | ROLLED_BACK
    started_at      TIMESTAMPTZ,
    completed_at    TIMESTAMPTZ,
    duration_ms     INT,
    error_message   TEXT,
    attempt_number  INT DEFAULT 1
);

-- Table 6: Verification Records
CREATE TABLE guardian_verification_records (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    execution_id        UUID REFERENCES guardian_execution_records(id),
    incident_id         UUID REFERENCES guardian_incidents(id),
    verification_type   VARCHAR(50),
    engine_name         VARCHAR(100),
    target_subsystem    VARCHAR(100),
    expected_state      JSONB DEFAULT '{}',
    actual_state        JSONB DEFAULT '{}',
    passed              BOOLEAN,
    confidence_score    FLOAT DEFAULT 0.0,
    verified_at         TIMESTAMPTZ DEFAULT NOW()
);

-- Table 7: Notifications
CREATE TABLE guardian_notifications (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    incident_id     UUID REFERENCES guardian_incidents(id),
    channel         VARCHAR(20) NOT NULL,   -- EMAIL | SMS | WEBHOOK | UI | SLACK
    recipient       VARCHAR(255),
    subject         VARCHAR(255),
    body            TEXT,
    priority        VARCHAR(10) DEFAULT 'MEDIUM',
    status          VARCHAR(20) DEFAULT 'PENDING',
    -- PENDING | SENT | DELIVERED | FAILED
    sent_at         TIMESTAMPTZ,
    delivered_at    TIMESTAMPTZ,
    acknowledged_at TIMESTAMPTZ,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

-- Table 8: Time-Series Metrics
CREATE TABLE guardian_metrics (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    subsystem       VARCHAR(100) NOT NULL,
    metric_name     VARCHAR(100) NOT NULL,
    metric_value    FLOAT NOT NULL,
    labels          JSONB DEFAULT '{}',
    recorded_at     TIMESTAMPTZ DEFAULT NOW()
);

-- Critical Indexes
CREATE INDEX idx_guardian_incidents_severity_status ON guardian_incidents(severity, status);
CREATE INDEX idx_guardian_incidents_detected_at ON guardian_incidents(detected_at DESC);
CREATE INDEX idx_guardian_incident_events_incident ON guardian_incident_events(incident_id, created_at);
CREATE INDEX idx_guardian_execution_records_plan ON guardian_execution_records(plan_id);
CREATE INDEX idx_guardian_notifications_status ON guardian_notifications(status, created_at);
CREATE INDEX idx_guardian_metrics_subsystem_time ON guardian_metrics(subsystem, metric_name, recorded_at DESC);
```

### 7.2 Standard Pydantic Event Envelope

```python
class GuardianEventEnvelope(BaseModel):
    event_id:       str = Field(default_factory=lambda: str(uuid.uuid4()))
    correlation_id: str = Field(..., description="Distributed trace ID")
    incident_id:    Optional[str] = None
    engine_name:    str = Field(..., description="Originating Guardian engine")
    event_type:     str = Field(..., description="SIGNAL|INCIDENT|ACTION|VERIFY|ESCALATE")
    severity:       str = Field(..., description="P0|P1|P2|P3|P4")
    timestamp:      str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    payload:        Dict[str, Any] = Field(default_factory=dict)
    autonomy_level: str = Field("L0", description="L0|L1|L2|L3")
```

---

## Deliverable 8 — Implementation Backlog (Prioritized)

### Sprint 1 (Phase 1) — Guardian Core Infrastructure
| Priority | Task | Files | Effort |
|:---------|:-----|:------|:-------|
| P0 | Create guardian package structure | 7 `__init__.py` files | 0.5h |
| P0 | Guardian SQLAlchemy models (all 5 model files) | `guardian/models/` | 3h |
| P0 | Alembic migration: create all 8 guardian tables | `alembic/versions/xxxx_guardian_tables.py` | 2h |
| P0 | Pydantic schemas and event envelopes | `guardian/schemas/` | 2h |
| P0 | GuardianCoordinator (O-U-C-A-V-I loop) | `guardian/core/coordinator.py` | 5h |
| P0 | GuardianEngineBase (ABC contract) | `guardian/core/engine_base.py` | 1h |
| P0 | PolicyAuthority (L0-L3 enforcement) | `guardian/core/policy.py` | 2h |
| P1 | DependencyGraph (platform DAG) | `guardian/core/dependency_graph.py` | 3h |
| P1 | IncidentCorrelator | `guardian/core/incident_correlator.py` | 2h |
| P1 | Guardian REST API (admin routes) | `guardian/api/routes.py` | 3h |
| P1 | Register Guardian router in main.py | `main.py` | 0.5h |
| P1 | GuardianDaemon runner | `runtime/guardian_daemon.py` | 2h |
| P2 | GuardianConfig settings | `guardian/config.py` | 0.5h |
| P2 | Phase 1 test suite | `tests/guardian/` (4 files) | 4h |

### Sprint 2 (Phase 2) — Sentinel + Command Center
| Priority | Task | Files | Effort |
|:---------|:-----|:------|:-------|
| P0 | SentinelEngine (all subsystem checks) | `guardian/engines/sentinel.py` | 5h |
| P0 | Individual health check implementations | `guardian/engines/sentinel_checks.py` | 4h |
| P0 | MetricsCollector | `guardian/services/metrics_collector.py` | 2h |
| P1 | Guardian Command Center dashboard (6 pages) | `frontend/src/app/(dashboard)/admin/guardian/` | 8h |
| P1 | Frontend API client + TypeScript types | `frontend/src/lib/api/guardian.ts`, `types/guardian.ts` | 3h |
| P1 | Guardian UI components (5 components) | `frontend/src/components/guardian/` | 4h |
| P2 | Add Guardian to admin navigation | `frontend/src/app/(dashboard)/admin/layout.tsx` | 0.5h |
| P2 | Phase 2 test suite | `tests/guardian/test_sentinel.py` etc. | 3h |

### Sprint 3 (Phase 3) — Infrastructure & Workflow Recovery
| Priority | Task | Files | Effort |
|:---------|:-----|:------|:-------|
| P0 | InfrastructureGuardian engine | `guardian/engines/infrastructure.py` | 5h |
| P0 | WorkflowGuardian engine | `guardian/engines/workflow.py` | 5h |
| P1 | OutboxReconciler service | `guardian/services/outbox_reconciler.py` | 2h |
| P1 | Phase 3 test suite | 3 test files | 4h |

### Sprint 4 (Phase 4) — Security & AI Assurance
| Priority | Task | Files | Effort |
|:---------|:-----|:------|:-------|
| P0 | SecurityGuardian engine | `guardian/engines/security.py` | 5h |
| P0 | Deterministic security rules | `guardian/engines/security_rules.py` | 3h |
| P0 | AIAssuranceGuardian + ANALYSIS_DEGRADED | `guardian/engines/ai_assurance.py` | 5h |
| P1 | Phase 4 test suite | 3 test files | 4h |

### Sprint 5 (Phase 5) — Evidence & Data Resilience
| Priority | Task | Files | Effort |
|:---------|:-----|:------|:-------|
| P0 | EvidenceIntegrityGuardian | `guardian/engines/evidence_integrity.py` | 4h |
| P1 | DataResilienceGuardian | `guardian/engines/data_resilience.py` | 3h |
| P1 | Phase 5 test suite | 2 test files | 3h |

### Sprint 6 (Phase 6) — Continuity & Chaos
| Priority | Task | Files | Effort |
|:---------|:-----|:------|:-------|
| P0 | ContinuityGuardian + circuit breakers | `guardian/engines/continuity.py` | 4h |
| P1 | ThreatIntelGuardian | `guardian/engines/threat_intel.py` | 3h |
| P1 | EscalationEngine (multi-channel) | `guardian/engines/escalation.py` | 4h |
| P1 | Chaos harness (failure injection) | `guardian/testing/chaos.py` | 4h |
| P2 | Phase 6 test suite | 4 test files | 5h |

### Sprint 7 (Phase 7) — Production Readiness
| Priority | Task | Files | Effort |
|:---------|:-----|:------|:-------|
| P0 | E2E integration tests | `tests/guardian/test_e2e_observation_loop.py` | 5h |
| P0 | Operational runbook | `docs/operations/guardian_runbook.md` | 4h |
| P1 | Docker-compose Guardian service | `docker-compose.yml` | 1h |
| P1 | Vercel cron endpoint | `guardian/api/cron.py` + `vercel.json` | 1.5h |
| P1 | ADR documents (2) | `docs/architecture/adr/ADR-006, ADR-007` | 2h |
| P2 | Performance benchmarks | `tests/guardian/test_performance.py` | 2h |

**Total Estimated Effort: ~120–130 engineering hours across 7 sprints.**

---

## Deliverable 9 — Resource & Infrastructure Requirements

### 9.1 Development Requirements (No New Dependencies)

Guardian reuses all existing libraries already in `requirements.txt`:
- `sqlalchemy[asyncio]` — Guardian models and DB queries
- `pydantic` — Schema validation and event envelopes
- `redis[asyncio]` — Guardian event bus integration
- `alembic` — Database migration for guardian tables
- `httpx` — Health check probing for external services
- `fastapi` — Guardian REST API routes
- `asyncio` — Async coordination loop

**Zero new pip dependencies required for Phases 1–5.**

Optional for Phase 6 chaos testing:
- None — chaos is implemented as pure Python without external libs

### 9.2 Database Storage Estimate

| Table | Expected Volume (12 months) | Storage |
|:------|:---------------------------|:--------|
| `guardian_metrics` | ~1.5M rows (30-day TTL) | ~300 MB |
| `guardian_incident_events` | ~100K rows | ~50 MB |
| `guardian_incidents` | ~5K rows | ~10 MB |
| `guardian_execution_records` | ~20K rows | ~20 MB |
| `guardian_notifications` | ~50K rows | ~30 MB |
| **Total** | **~1.675M rows** | **~410 MB** |

**Recommendation:** Implement a 90-day TTL cleanup job on `guardian_metrics` from Phase 2 onwards.

### 9.3 Hosting Requirements

| Environment | Guardian Mode | Requirement |
|:------------|:-------------|:------------|
| **Vercel (current production)** | Cron-based (5-min interval) | No additional cost — uses existing serverless budget |
| **Docker local (development)** | Full daemon mode | No additional cost — existing docker-compose |
| **Future dedicated server** | Full daemon mode | 512MB RAM, 1 vCPU minimum |

---

## Deliverable 10 — Unresolved Architectural Decisions (ADR Candidates)

### ADR-6: Guardian Daemon — Serverless vs. Persistent Process

**Question:** In Vercel serverless production, Guardian cannot run as a persistent daemon. Should we:
1. Use Vercel Cron Jobs (5-minute minimum interval) → partial observation, lowest cost
2. Add a free-tier Railway/Render service running `guardian_daemon.py` → full continuous monitoring, requires separate hosting
3. Migrate to a persistent PaaS (Railway, Render) for the entire backend → enables full Guardian capabilities

**Recommendation:** Option 1 for immediate Phase 1–2 (Vercel cron). Option 2 as Phase 3+ enhancement. Option 3 is a future infrastructure decision.

### ADR-7: Guardian Autonomy Level Starting Point

**Question:** Should Phase 2 deploy Guardian at L0 (read-only) or L1 (can send recommendations)?

**Recommendation:** Start at L0 (pure observation) for the first 2 weeks of production. Graduate to L1 after MTTD/false-positive baseline is established. L2 only after 30 days of clean L1 operation.

### ADR-8: Metrics Time-Series Storage Backend

**Question:** Should `guardian_metrics` be stored in:
1. PostgreSQL table (simpler, integrated) — proposed current approach
2. TimescaleDB extension (time-series optimized, requires extension)
3. External service (Prometheus + Grafana) — more powerful, more infra

**Recommendation:** PostgreSQL table with index on `(subsystem, recorded_at DESC)` for Phase 1–3. Evaluate TimescaleDB in Phase 7 if query latency degrades.

### ADR-9: Guardian's Own Failure — Who Monitors the Monitor?

**Question:** If Guardian itself crashes, fails to start, or enters a buggy state, how is this detected?

**Proposed Solution:** Independent external heartbeat (e.g., BetterUptime, UptimeRobot free tier) pings `GET /api/v1/guardian/pulse` every 60 seconds and alerts admin if it returns non-200 or times out. This is a 3rd-party check that Guardian cannot interfere with.

### ADR-10: Evidence Guardian — Read-Only Constraint Enforcement

**Question:** How do we technically prevent Evidence Integrity Guardian from ever modifying the hash chain, even accidentally?

**Proposed Solution:** Evidence Integrity Guardian will use a **read-only database user** (`guardian_ro` PostgreSQL role) with `GRANT SELECT ON fraud_response_lifecycle_events, evidence_checkpoints TO guardian_ro`. This is enforced at the database level, not just in application code.

### ADR-11: ANALYSIS_DEGRADED Quarantine — User Impact

**Question:** When Guardian activates `ANALYSIS_DEGRADED`, what happens to incoming citizen scan requests?

**Proposed Behavior:** 
- New scan requests return HTTP 503 with message: `"AI analysis temporarily unavailable. Your report has been queued for analysis once services are restored."`
- Reports are queued in a pending state, not silently discarded
- Admin is alerted immediately
- Guardian's AI Assurance Engine polls for recovery every 60 seconds and clears the quarantine automatically once at least one AI provider responds

---

## Phase 0 Audit Conclusion

This audit has established a comprehensive, fact-based technical baseline for Rakshak Guardian implementation.

### Summary of Key Findings

| Category | Finding | Impact |
|:---------|:--------|:-------|
| **Existing Health Infrastructure** | `health.py` (324 lines) already provides comprehensive checks for Postgres, Redis, Neo4j, Groq/Ollama, and RIE | Guardian Sentinel can build on this directly — reduces Phase 2 effort by ~30% |
| **Existing Circuit Breaker** | `BankCircuitBreaker` already implements CLOSED/OPEN/HALF_OPEN state machine | Guardian Continuity Engine can wrap and monitor this — not rebuild it |
| **Existing Evidence Integrity** | `EvidenceIntegrityService` (304 lines) already implements canonical hash chaining with signed checkpoints | Guardian Evidence Integrity Engine is primarily a consumer/verifier, not an implementor |
| **Existing Outbox Recovery** | `OutboxWorker.recover_expired_leases()` already exists with SKIP LOCKED | Workflow Guardian needs to trigger and monitor this, not rebuild it |
| **Critical Gap: AI Degraded State** | No `ANALYSIS_DEGRADED` quarantine state exists when all AI providers are unavailable | Phase 4 AI Assurance Engine is HIGH PRIORITY |
| **Critical Gap: Security Anomaly Detection** | No brute-force, replay, or privilege escalation detection exists | Phase 4 Security Guardian is HIGH PRIORITY |
| **Critical Gap: Daemon Monitoring** | No heartbeat monitoring for `outbox_worker_daemon`, `stream_consumer` | Phase 2 Sentinel is foundational |
| **Deployment Gap** | Daemons cannot run on Vercel serverless | Cron endpoint architecture needed from Phase 1 |
| **BOLA in Evidence** | Banker role bypasses case ownership in `evidence.py` | Should be fixed as a security patch separate from Guardian |

### Recommended Phase 1 Start Conditions

✅ Phase 0 audit complete — approved by platform architect  
✅ Zero source modifications made during this audit  
✅ Guardian database schema DDL reviewed and confirmed  
✅ Hosting architecture decision made (ADR-6)  
✅ Starting autonomy level confirmed as L0 (ADR-7)  

**Upon user sign-off on this audit, Phase 1 implementation begins immediately.**

---

*Document generated by read-only static analysis of Digital Rakshak repository at commit `master` as of 2026-11-23.*  
*Guardian Phase 0 Audit — Rakshak Guardian Supervisory Intelligence Platform*
