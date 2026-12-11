"""Guardian Subsystem Dependency Graph."""

from typing import Dict, List, Set


class DependencyGraph:
    def __init__(self) -> None:
        self._depends_on: Dict[str, Set[str]] = {
            "postgres": set(),
            "redis": set(),
            "neo4j": set(),
            "outbox": {"postgres", "redis"},
            "auth": {"postgres", "redis"},
            "bank_gateway": {"postgres", "redis", "outbox"},
            "evidence_vault": {"postgres"},
            "case_management": {"postgres", "outbox"},
            "payment_reconciliation": {"postgres", "bank_gateway"},
            "groq_api": set(),
            "ollama": set(),
            "gemini_api": set(),
            "pytorch_inference": set(),
            "ai_router": {"groq_api", "ollama", "gemini_api"},
            "attack_dna": {"postgres", "neo4j", "ai_router"},
            "mule_detector": {"postgres", "neo4j"},
            "notification_service": {"redis", "postgres"},
            "email_smtp": set(),
            "sms_gateway": set(),
            "api_gateway": {"postgres", "redis", "auth"},
            "police_workbench": {"api_gateway", "postgres", "evidence_vault", "attack_dna"},
            "citizen_portal": {"api_gateway", "ai_router"},
        }
        self._depended_on_by: Dict[str, Set[str]] = {}
        self._build_inverted_index()

    def _build_inverted_index(self) -> None:
        for node in self._depends_on:
            self._depended_on_by.setdefault(node, set())
        for node, upstream_nodes in self._depends_on.items():
            for upstream in upstream_nodes:
                self._depended_on_by.setdefault(upstream, set()).add(node)

    def get_upstream_dependencies(self, subsystem: str) -> List[str]:
        visited: Set[str] = set()
        def _traverse(node: str) -> None:
            for dep in self._depends_on.get(node, set()):
                if dep not in visited:
                    visited.add(dep)
                    _traverse(dep)
        _traverse(subsystem.lower())
        return sorted(list(visited))

    def get_downstream_impact(self, subsystem: str) -> List[str]:
        visited: Set[str] = set()
        def _traverse(node: str) -> None:
            for ds in self._depended_on_by.get(node, set()):
                if ds not in visited:
                    visited.add(ds)
                    _traverse(ds)
        _traverse(subsystem.lower())
        return sorted(list(visited))

    def calculate_blast_radius(self, subsystem: str) -> int:
        return len(self.get_downstream_impact(subsystem))

    def is_critical(self, subsystem: str) -> bool:
        if subsystem.lower() in {"postgres", "redis", "database", "auth", "api_gateway"}:
            return True
        return self.calculate_blast_radius(subsystem) >= 3
