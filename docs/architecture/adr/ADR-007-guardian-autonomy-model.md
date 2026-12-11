# ADR 007: Guardian Autonomy Governance & Non-Bypass Invariants

## Status
Accepted

## Context
Automated remediation systems introduce the risk of cascading failures, feedback loops (flapping), privilege escalation, or unauthorized legal/statutory actions if permitted unchecked autonomy. In Digital Rakshak, legal mandates (such as evidence custody under BSA 2023 Section 63 and citizen fund protection) dictate strict limits on automated authority.

## Decision
We implemented a **Four-Tier Progressive Autonomy Model (L0–L3)** governed by a hard-coded Policy Authority with absolute non-bypass invariants.

| Level | Name | Automated Recovery Permissions |
|:---|:---|:---|
| **L0** | Observe Only | Telemetry and health signal collection only. No actions proposed or executed. |
| **L1** | Recommend | Anomaly diagnosis and recovery proposals written to DB; all require human approval. |
| **L2** | Controlled | Bounded, reversible low-risk actions in `L2_ALLOWLIST` execute automatically; high-risk actions require human sign-off. |
| **L3** | Governed | High-risk recovery actions permitted with emergency audit logging and human review gates. |

### Hard-Coded Non-Bypass Invariants
1. **Evidence Vault Immutability:** Guardian can NEVER modify, recalculate, or forge evidence hash chains or Section 63 certificates. Remediation is strictly read-only flagging (`FLAG_EVIDENCE_CHAIN_FOR_REVIEW`).
2. **Statutory Freezes Forbidden:** Financial freezes, account holds, or statutory notices cannot be initiated autonomously (`FORBIDDEN_ACTIONS`).
3. **Privilege Boundary:** Guardian cannot modify user credentials, alter RBAC roles, or grant itself admin access.
4. **AI Safety Perimeter (`ANALYSIS_DEGRADED`):** An offline or failing AI provider must NEVER yield an automated `SAFE` classification. Total AI failure trips the system into `ANALYSIS_DEGRADED`, forcing human investigator triage.
5. **Anti-Flapping & Blast Radius Gates:** Mandatory 15-minute cooldown between repeated recovery actions, max 3 retries, and blast radius thresholds (>3 downstream subsystems forces human review).

## Rationale
1. **Legal & Forensic Defensibility:** Preserves the evidentiary chain-of-custody required by Indian courts.
2. **Operational Safety:** Prevents automated recovery actions from destabilizing connected banking infrastructure.
3. **Progressive Confidence:** Enables platform operators to start at L0/L1 and gradually elevate to L2 as operational confidence is established.

## Consequences
- Requires administrators to review the Guardian Command Center (`/admin/guardian/recovery`) for actions outside the `L2_ALLOWLIST`.
- Ensures zero unauthorized financial or statutory actions can occur under any failure condition.
