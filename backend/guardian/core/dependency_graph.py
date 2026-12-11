"""
Guardian Dependency Graph
==========================
Maintains an in-memory directed acyclic graph (DAG) of all Digital Rakshak
subsystems, their dependencies, and business workflows.

Enables Guardian Core to:
  1. Determine downstream blast radius when a subsystem degrades or fails.
  2. Identify root causes by traversing upstream dependencies.
  3. Validate recovery actions against dependency safety constraints.
  4. Enforce blast-radius policy limits prior to executing auto-recovery.
"""

from typing import Dict, List, Set


class DependencyGraph:
    """
    Subsystem dependency mapping for Digital Rakshak.
    Nodes are platform subsystems; edges represent 'depends on' relationships.
    """

    def __init__(self) -> None:
        # Adjacency list: Subsystem -> list of subsystems that it DEPENDS ON
        self._depends_on: Dict[str, Set[str]] = {
            # Core Storage / State (Foundation tier)
            "postgres": set(),
            "redis": set(),
            "neo4j": set(),

            # Services depending on Foundation
            "outbox": {"postgres", "redis"},
            "auth": {"postgres", "redis"},
            "bank_gateway": {"postgres", "redis", "outbox"},
            "evidence_vault": {"postgres"},
            "case_management": {"postgres", "outbox"},
            "payment_reconciliation": {"postgres", "bank_gateway"},
            
            # AI Inference tier
            "groq_api": set(),
            "ollama": set(),
            "gemini_api": set(),
            "pytorch_inference": set(),
            "ai_router": {"groq_api", "ollama", "gemini_api"},

            # Analysis & Graph Intelligence
            "attack_dna": {"postgres", "neo4j", "ai_router"},
            "mule_detector": {"postgres", "neo4j"},

            # Communication & Notification
            "notification_service": {"redis", "postgres"},
            "email_smtp": set(),
            "sms_gateway": set(),

            # API & User Interfaces
            "api_gateway": {"postgres", "redis", "auth"},
            "police_workbench": {"api_gateway", "postgres", "evidence_vault", "attack_dna"},
            "citizen_portal": {"api_gateway", "ai_router"},
        }

        # Inverted index: Subsystem -> set of subsystems that DEPEND ON IT (Downstream impact)
        self._depended_on_by: Dict[str, Set[str]] = {}
        self._build_inverted_index()

    def _build_inverted_index(self) -> None:
        for node in self._depends_on:
            self._depended_on_by.setdefault(node, set())

        for node, upstream_nodes in self._depends_on.items():
            for upstream in upstream_nodes:
                self._depended_on_by.setdefault(upstream, set()).add(node)

    def get_upstream_dependencies(self, subsystem: str) -> List[str]:
        """
        Returns all immediate and transitive upstream dependencies of this subsystem.
        If X depends on Y and Y depends on Z, get_upstream(X) -> [Y, Z].
        """
        visited: Set[str] = set()
        sub_lower = subsystem.lower()

        def _traverse(node: str) -> None:
            for dep in self._depends_on.get(node, set()):
                if dep not in visited:
                    visited.add(dep)
                    _traverse(dep)

        _traverse(sub_lower)
        return sorted(list(visited))

    def get_downstream_impact(self, subsystem: str) -> List[str]:
        """
        Returns all subsystems directly or transitively affected if this subsystem fails.
        If X depends on Y, and Y fails, X is in the downstream impact.
        """
        visited: Set[str] = set()
        sub_lower = subsystem.lower()

        def _traverse(node: str) -> None:
            for downstream in self._depended_on_by.get(node, set()):
                if downstream not in visited:
                    visited.add(downstream)
                    _traverse(downstream)

        _traverse(sub_lower)
        return sorted(list(visited))

    def calculate_blast_radius(self, subsystem: str) -> int:
        """
        Computes the numerical blast radius (count of affected downstream systems)
        if this subsystem goes down.
        """
        impacted = self.get_downstream_impact(subsystem)
        return len(impacted)

    def is_critical(self, subsystem: str) -> bool:
        """
        Determines if a subsystem is critical (blast radius >= 3 or tier 0 core).
        """
        sub_lower = subsystem.lower()
        if sub_lower in {"postgres", "redis", "database", "auth", "api_gateway"}:
            return True
        return self.calculate_blast_radius(subsystem) >= 3
