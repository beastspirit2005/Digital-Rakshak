"""
Rakshak Guardian — Autonomous Supervisory Intelligence & Resilience Platform.

Hierarchical supervisory system that continuously monitors Digital Rakshak,
detects operational failures, coordinates domain-aware recovery engines, and
independently verifies outcomes through the 6-stage lifecycle:

    OBSERVE → UNDERSTAND → COORDINATE → ACT → VERIFY → IMPROVE

Architecture:
    Level 1: Guardian Core  — central coordinator, policy authority, event correlation
    Level 2: 10 Specialized Engines — domain-specific monitoring and recovery
    Level 3: Supervised Subsystems — all Digital Rakshak infrastructure components

Non-bypass invariants (enforced at policy layer):
    • Financial freezes and statutory certificates require L3 human authorisation.
    • Evidence records are read-only for all Guardian engines.
    • Guardian never grants itself or any engine elevated permissions.
    • An incident is never closed without an independent VERIFY pass.
    • A missing AI provider never defaults to SAFE — only ANALYSIS_DEGRADED.
"""
