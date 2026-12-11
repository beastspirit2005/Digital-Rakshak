# ADR 006: Rakshak Guardian Architecture & Supervisory Hierarchy

## Status
Accepted

## Context
Digital Rakshak operates in high-stakes environments where financial fraud, law enforcement investigations, bank freeze escalations, and statutory Section 63 BSA 2023 evidence preservation intersect. Operational failures (database connection exhaustion, worker crash, AI provider outages, webhook replay) cannot be solved by passive logging or citizen-facing retry messages.

We needed a supervisory intelligence platform that continuously protects the operational integrity, availability, and continuity of the system without delegating critical business state transitions to probabilistic large language models (LLMs).

Options considered:
- **Option A (External APM Only):** Sentry/Datadog alerting human operators to take manual recovery steps.
- **Option B (Unbounded LLM Auto-Healer):** An autonomous LLM agent equipped with arbitrary terminal and database permissions to fix broken services.
- **Option C (Rakshak Guardian 3-Tier Supervisory Architecture):** A deterministic, 3-tier hierarchy with specialized domain engines, strict non-bypass invariants, cryptographic audit hash chains, and an independent verification gate.

## Decision
We adopted **Option C: Rakshak Guardian 3-Tier Supervisory Architecture**.
- **Level 1 (Guardian Core):** Coordinates the platform-wide `OBSERVE → UNDERSTAND → COORDINATE → ACT → VERIFY → IMPROVE` lifecycle.
- **Level 2 (Ten Specialised Engines):** Domain-specific engines (Sentinel, Infrastructure, Security, Workflow, AI Assurance, Threat Intelligence, Evidence Integrity, Data Resilience, Continuity, Notification Escalation).
- **Level 3 (Digital Rakshak Subsystems):** Supervises existing and future platform components (PostgreSQL, Redis, Neo4j, Workers, AI Runtimes, APIs).

## Rationale
1. **Domain-Aware Intelligence:** General APM tools do not understand fraud workflows, Section 63 BSA evidence rules, or bank escalation circuit breakers. Guardian understands business and forensic context.
2. **Deterministic State Transitions:** Business processes and recovery procedures must follow strict, auditable state machines rather than unpredictable LLM generation.
3. **Cryptographic Tamper-Evidence:** Every incident event is chained with SHA-256 hashes ($H_n = \text{SHA-256}(H_{n-1} \parallel \text{payload})$), ensuring forensic accountability.
4. **Mandatory Verification Gate:** No incident transitions to `RESOLVED` without an independent verification check confirming system recovery.

## Consequences
- **Codebase Scope:** Introduces an isolated `guardian/` package with dedicated tables and API routes.
- **Resource Footprint:** Negligible overhead (<100MB RAM, <1% CPU) using non-blocking asynchronous probes.
- **Dual Runtime Support:** Guardian operates as an out-of-process background daemon in containerized environments with an authenticated serverless cron fallback (`/api/v1/guardian/cron/observe`) for Vercel.
