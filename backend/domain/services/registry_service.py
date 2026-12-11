"""
Phase 2 Registry Service — Canonical Agent & Swarm Catalog Management
=======================================================================
Manages PostgreSQL definitions, capabilities, versions, health metrics,
and reusable M:N swarm memberships without duplicating specialist agents.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from core.case_access import record_audit_event_safe
from core.config import settings
from domain.models.registry import (
    AgentCapability,
    AgentDefinition,
    AgentDeployment,
    AgentHealthRecord,
    AgentVersion,
    SwarmDefinition,
    SwarmDeployment,
    SwarmHealthRecord,
    SwarmMembership,
    SwarmVersion,
)
from domain.models.user import User
from shared.contracts.registry import (
    AgentHealthReportRequest,
    AgentRegistrationRequest,
    SwarmModeUpdateRequest,
)


# Canonical consolidated agent catalog mapped to RAIC/Domain capabilities (zero duplication)
CANONICAL_AGENTS: List[Dict[str, Any]] = [
    {
        "agent_key": "transaction_agent",
        "display_name": "Transaction Pattern & Flow Agent",
        "description": "Evaluates financial transactions, velocity, mule rings, and adaptive friction scores.",
        "owner_subsystem": "RAIC",
        "model_version": "txn-v2.0",
        "runtime_class": "raic.agents.transaction_agent.TransactionAgent",
        "required_permissions": ["case:read", "transaction:read"],
        "capabilities": [{
            "capability_key": "financial.transaction_analysis",
            "supported_tasks": ["transaction_pattern_analysis", "transaction_flow_analysis", "bank_psp_check"],
            "supported_evidence_types": ["application/json", "text/plain"],
            "expected_latency_ms": 180,
            "cost_tier": "LOW",
            "required_data_scopes": ["financial_transactions"],
        }],
    },
    {
        "agent_key": "threat_agent",
        "display_name": "Threat Classification & IOC Agent",
        "description": "Classifies cyber threat categories and extracts scam signatures from text.",
        "owner_subsystem": "RAIC",
        "model_version": "rakshak-text-1.0",
        "runtime_class": "raic.agents.threat_agent.ThreatAgent",
        "required_permissions": ["case:read"],
        "capabilities": [{
            "capability_key": "threat.classification",
            "supported_tasks": ["threat_classification", "phishing_url_analysis", "ioc_matching"],
            "supported_evidence_types": ["text/plain"],
            "expected_latency_ms": 250,
            "cost_tier": "LOW",
            "required_data_scopes": ["case_narrative"],
        }],
    },
    {
        "agent_key": "behaviour_agent",
        "display_name": "Fraud Behaviour & Social Engineering Agent",
        "description": "Detects impersonation, urgency, fear, OTP harvesting, and ATT&CK behavioural signals.",
        "owner_subsystem": "RAIC",
        "model_version": "rakshak-behav-1.0",
        "runtime_class": "raic.agents.behaviour_agent.BehaviourAgent",
        "required_permissions": ["case:read"],
        "capabilities": [{
            "capability_key": "behaviour.social_engineering",
            "supported_tasks": ["fraud_behaviour_analysis", "social_engineering_detection", "network_behaviour_analysis"],
            "supported_evidence_types": ["text/plain"],
            "expected_latency_ms": 220,
            "cost_tier": "LOW",
            "required_data_scopes": ["case_narrative"],
        }],
    },
    {
        "agent_key": "campaign_agent",
        "display_name": "Campaign Correlation & Entity NER Agent",
        "description": "Extracts entities and semantic embeddings for campaign clustering and cross-case similarity.",
        "owner_subsystem": "RAIC",
        "model_version": "minilm-ner-1.0",
        "runtime_class": "raic.agents.campaign_agent.CampaignAgent",
        "required_permissions": ["case:read", "intelligence:correlate"],
        "capabilities": [{
            "capability_key": "campaign.correlation",
            "supported_tasks": ["campaign_correlation", "entity_extraction", "case_similarity"],
            "supported_evidence_types": ["text/plain"],
            "expected_latency_ms": 300,
            "cost_tier": "MEDIUM",
            "required_data_scopes": ["case_narrative", "entities"],
        }],
    },
    {
        "agent_key": "vision_agent",
        "display_name": "Visual Forensics & Brand Impersonation Agent",
        "description": "Extracts OCR evidence, visual scam templates, and counterfeit signals from screenshots/images.",
        "owner_subsystem": "RAIC",
        "model_version": "rakshak-vision-1.0",
        "runtime_class": "raic.agents.vision_agent.VisionAgent",
        "required_permissions": ["case:read", "evidence:read"],
        "capabilities": [{
            "capability_key": "forensics.image_analysis",
            "supported_tasks": ["image_analysis", "ocr_extraction", "brand_impersonation_visual"],
            "supported_evidence_types": ["image/png", "image/jpeg", "image/webp"],
            "expected_latency_ms": 800,
            "cost_tier": "MEDIUM",
            "required_data_scopes": ["evidence_artifacts"],
        }],
    },
    {
        "agent_key": "voice_agent",
        "display_name": "Audio Evidence Forensics Agent",
        "description": "Transcribes audio evidence recordings (Whisper / Groq) for investigation pipelines.",
        "owner_subsystem": "RAIC",
        "model_version": "whisper-base-1.0",
        "runtime_class": "raic.agents.voice_agent.VoiceAgent",
        "required_permissions": ["case:read", "evidence:read"],
        "capabilities": [{
            "capability_key": "forensics.audio_transcription",
            "supported_tasks": ["audio_evidence_transcription"],
            "supported_evidence_types": ["audio/mpeg", "audio/wav", "audio/webm", "audio/ogg"],
            "expected_latency_ms": 1200,
            "cost_tier": "MEDIUM",
            "required_data_scopes": ["evidence_artifacts"],
        }],
    },
    {
        "agent_key": "evidence_agent",
        "display_name": "Digital Evidence & Chain-of-Custody Verification Agent",
        "description": "Verifies evidence payloads, SHA-256 hash format, and sequential chain-of-custody integrity.",
        "owner_subsystem": "RAIC",
        "model_version": "evr-integrity-2.3",
        "runtime_class": "raic.agents.domain_adapters.EvidenceVerificationAgent",
        "required_permissions": ["case:read", "evidence:read", "evidence:verify"],
        "capabilities": [{
            "capability_key": "forensics.integrity_validation",
            "supported_tasks": ["evidence_verification", "hash_verification", "chain_of_custody_validation", "financial_evidence_correlation"],
            "supported_evidence_types": ["text/plain", "image/png", "image/jpeg", "application/pdf", "application/json"],
            "expected_latency_ms": 150,
            "cost_tier": "LOW",
            "required_data_scopes": ["evidence_artifacts", "evidence_checkpoints"],
        }],
    },
    {
        "agent_key": "knowledge_agent",
        "display_name": "Regulatory & Threat Knowledge Agent",
        "description": "Queries pgvector regulatory guidelines (RBI, IT Act, BNSS) and known OSINT fraud templates.",
        "owner_subsystem": "RAIC",
        "model_version": "kb-pgvector-1.0",
        "runtime_class": "raic.agents.domain_adapters.KnowledgeEnrichmentAgent",
        "required_permissions": ["knowledge:read"],
        "capabilities": [{
            "capability_key": "knowledge.regulatory_lookup",
            "supported_tasks": ["regulatory_enrichment", "public_domain_intelligence"],
            "supported_evidence_types": ["text/plain"],
            "expected_latency_ms": 300,
            "cost_tier": "LOW",
            "required_data_scopes": ["knowledge_base"],
        }],
    },
    {
        "agent_key": "trust_validation_agent",
        "display_name": "Zero-Trust Provenance & Consistency Validator",
        "description": "Scores report provenance, evidence attachment consistency, and poisoning/burst anomalies.",
        "owner_subsystem": "DOMAIN",
        "model_version": "ztivf-1.0",
        "runtime_class": "raic.agents.domain_adapters.TrustValidationRAICAgent",
        "required_permissions": ["case:read"],
        "capabilities": [{
            "capability_key": "validation.provenance_trust",
            "supported_tasks": ["intelligence_validation", "source_trust_scoring"],
            "supported_evidence_types": ["text/plain", "application/json"],
            "expected_latency_ms": 120,
            "cost_tier": "LOW",
            "required_data_scopes": ["case_narrative"],
        }],
    },
    {
        "agent_key": "timeline_agent",
        "display_name": "Temporal & Chronology Reconstruction Agent",
        "description": "Extracts event chronologies and temporal correlation sequences.",
        "owner_subsystem": "DOMAIN",
        "model_version": "timeline-1.0",
        "runtime_class": "raic.agents.domain_adapters.TimelineAnalysisAgent",
        "required_permissions": ["case:read"],
        "capabilities": [{
            "capability_key": "temporal.timeline_reconstruction",
            "supported_tasks": ["temporal_analysis", "evidence_timeline", "temporal_correlation"],
            "supported_evidence_types": ["text/plain"],
            "expected_latency_ms": 400,
            "cost_tier": "LOW",
            "required_data_scopes": ["case_narrative"],
        }],
    },
    {
        "agent_key": "geo_agent",
        "display_name": "Geospatial & Containment Intelligence Agent",
        "description": "Evaluates coordinate clusters, spatial risk, and infrastructure proximity.",
        "owner_subsystem": "DOMAIN",
        "model_version": "geo-1.0",
        "runtime_class": "raic.agents.domain_adapters.GeoAnalysisAgent",
        "required_permissions": ["case:read", "spatial:read"],
        "capabilities": [{
            "capability_key": "spatial.anomaly_analysis",
            "supported_tasks": ["geospatial_analysis", "infrastructure_relationship_analysis"],
            "supported_evidence_types": ["text/plain", "application/json"],
            "expected_latency_ms": 300,
            "cost_tier": "LOW",
            "required_data_scopes": ["case_location"],
        }],
    },
    {
        "agent_key": "cluster_agent",
        "display_name": "Network & Campaign Cluster Summary Agent",
        "description": "Synthesizes connected case graphs and multi-incident relationship leads without inferring guilt.",
        "owner_subsystem": "DOMAIN",
        "model_version": "cluster-llama3-1.0",
        "runtime_class": "raic.agents.domain_adapters.ClusterAnalysisAgent",
        "required_permissions": ["case:read", "graph:read"],
        "capabilities": [{
            "capability_key": "graph.cluster_synthesis",
            "supported_tasks": ["campaign_clustering", "relationship_discovery", "account_relationship_analysis"],
            "supported_evidence_types": ["text/plain", "application/json"],
            "expected_latency_ms": 600,
            "cost_tier": "MEDIUM",
            "required_data_scopes": ["graph_leads"],
        }],
    },
]

# Six Specialist Swarms composed strictly via reusable SwarmMembership links (Spec Part 3.2)
CANONICAL_SWARMS: List[Dict[str, Any]] = [
    {
        "swarm_key": "SWARM_01_UPI_FRAUD",
        "name": "UPI & Financial Fraud Swarm",
        "category": "FINANCIAL_FRAUD",
        "priority": "CRITICAL",
        "description": "Investigates suspicious UPI/bank transactions, PSP routing, timelines, and financial evidence.",
        "capabilities": ["transaction_relationship_analysis", "suspicious_pattern_identification", "timeline_reconstruction"],
        "members": [
            ("transaction_agent", "LEAD_SPECIALIST", True, 1),
            ("behaviour_agent", "SPECIALIST", False, 2),
            ("timeline_agent", "SPECIALIST", False, 3),
            ("evidence_agent", "VALIDATOR", True, 4),
            ("campaign_agent", "CORRELATOR", False, 5),
            ("trust_validation_agent", "VALIDATOR", False, 6),
        ],
    },
    {
        "swarm_key": "SWARM_02_PHISHING",
        "name": "Phishing & Social Engineering Swarm",
        "category": "PHISHING",
        "priority": "HIGH",
        "description": "Analyzes suspicious URLs, messages, impersonation cues, and phishing campaigns.",
        "capabilities": ["suspicious_url_analysis", "message_classification", "campaign_identification"],
        "members": [
            ("threat_agent", "LEAD_SPECIALIST", True, 1),
            ("behaviour_agent", "SPECIALIST", True, 2),
            ("campaign_agent", "CORRELATOR", False, 3),
            ("vision_agent", "SPECIALIST", False, 4),
            ("knowledge_agent", "ENRICHER", False, 5),
            ("evidence_agent", "VALIDATOR", False, 6),
        ],
    },
    {
        "swarm_key": "SWARM_03_MULE_NETWORK",
        "name": "Mule Network Investigation Swarm",
        "category": "MULE_NETWORK",
        "priority": "HIGH",
        "description": "Reconstructs potential transaction networks and analytical graph leads between suspicious accounts.",
        "capabilities": ["relationship_graph_analysis", "transaction_network_reconstruction", "cross_incident_correlation"],
        "members": [
            ("transaction_agent", "LEAD_SPECIALIST", True, 1),
            ("cluster_agent", "CORRELATOR", True, 2),
            ("timeline_agent", "SPECIALIST", False, 3),
            ("geo_agent", "SPECIALIST", False, 4),
            ("behaviour_agent", "SPECIALIST", False, 5),
        ],
    },
    {
        "swarm_key": "SWARM_04_EVIDENCE_FORENSICS",
        "name": "Digital Evidence Forensics Swarm",
        "category": "FORENSICS",
        "priority": "HIGH",
        "description": "Validates uploaded evidence integrity, extracts media signals, and builds custody timelines.",
        "capabilities": ["evidence_integrity_verification", "metadata_extraction", "chain_of_custody_validation"],
        "members": [
            ("evidence_agent", "LEAD_SPECIALIST", True, 1),
            ("vision_agent", "SPECIALIST", False, 2),
            ("voice_agent", "SPECIALIST", False, 3),
            ("timeline_agent", "SPECIALIST", False, 4),
            ("trust_validation_agent", "VALIDATOR", True, 5),
        ],
    },
    {
        "swarm_key": "SWARM_05_THREAT_INTEL",
        "name": "Threat Intelligence Swarm",
        "category": "THREAT_INTELLIGENCE",
        "priority": "HIGH",
        "description": "Correlates IOCs, threat patterns, OSINT knowledge, and historical campaign indicators.",
        "capabilities": ["known_indicator_matching", "threat_pattern_classification", "historical_correlation"],
        "members": [
            ("threat_agent", "LEAD_SPECIALIST", True, 1),
            ("campaign_agent", "CORRELATOR", True, 2),
            ("knowledge_agent", "ENRICHER", False, 3),
            ("cluster_agent", "SPECIALIST", False, 4),
            ("geo_agent", "SPECIALIST", False, 5),
        ],
    },
    {
        "swarm_key": "SWARM_06_CROSS_CASE",
        "name": "Cross-Case Investigation Swarm",
        "category": "CROSS_CASE",
        "priority": "MEDIUM",
        "description": "Identifies analytical campaign clusters and shared indicators across incidents.",
        "capabilities": ["similarity_analysis", "fraud_campaign_clustering", "multi_case_timeline_analysis"],
        "members": [
            ("campaign_agent", "LEAD_SPECIALIST", True, 1),
            ("cluster_agent", "CORRELATOR", True, 2),
            ("geo_agent", "SPECIALIST", False, 3),
            ("timeline_agent", "SPECIALIST", False, 4),
            ("evidence_agent", "VALIDATOR", False, 5),
            ("trust_validation_agent", "VALIDATOR", True, 6),
        ],
    },
]


class RegistryService:
    """Service layer managing Agents, Capabilities, Versions, Swarms, and Health."""

    @classmethod
    async def bootstrap_canonical_catalog(
        cls,
        db: AsyncSession,
        *,
        actor: Optional[User] = None,
    ) -> Dict[str, int]:
        """Idempotently seeds/updates canonical reusable agents and the 6 swarm manifests."""
        agents_upserted = 0
        swarms_upserted = 0
        memberships_upserted = 0
        agent_by_key: Dict[str, AgentDefinition] = {}

        for spec in CANONICAL_AGENTS:
            existing = (
                await db.execute(
                    select(AgentDefinition)
                    .where(AgentDefinition.agent_key == spec["agent_key"])
                    .options(
                        selectinload(AgentDefinition.versions),
                        selectinload(AgentDefinition.capabilities),
                    )
                )
            ).scalar_one_or_none()

            if existing is None:
                agent = AgentDefinition(
                    agent_key=spec["agent_key"],
                    display_name=spec["display_name"],
                    description=spec["description"],
                    owner_subsystem=spec["owner_subsystem"],
                    is_reusable=True,
                    required_permissions=spec["required_permissions"],
                    current_version="1.0.0",
                    status="ACTIVE",
                    health_status="HEALTHY",
                    availability=True,
                )
                db.add(agent)
                await db.flush()

                ver = AgentVersion(
                    agent_id=agent.id,
                    version="1.0.0",
                    model_version=spec["model_version"],
                    runtime_class=spec["runtime_class"],
                    status="APPROVED",
                    is_approved=True,
                    approved_by_snapshot=getattr(actor, "email", "SYSTEM_BOOTSTRAP"),
                )
                db.add(ver)
                await db.flush()

                db.add(AgentDeployment(
                    agent_version_id=ver.id,
                    environment=settings.ENVIRONMENT,
                    deployment_identifier=f"{spec['agent_key']}-1.0.0-{settings.ENVIRONMENT}",
                    execution_mode="ACTIVE",
                    status="HEALTHY",
                ))

                for cap in spec["capabilities"]:
                    db.add(AgentCapability(
                        agent_id=agent.id,
                        capability_key=cap["capability_key"],
                        supported_tasks=cap["supported_tasks"],
                        supported_evidence_types=cap["supported_evidence_types"],
                        expected_latency_ms=cap["expected_latency_ms"],
                        cost_tier=cap["cost_tier"],
                        required_data_scopes=cap["required_data_scopes"],
                    ))
                agents_upserted += 1
                agent_by_key[agent.agent_key] = agent
            else:
                agent_by_key[existing.agent_key] = existing

        await db.flush()

        for s_spec in CANONICAL_SWARMS:
            swarm = (
                await db.execute(
                    select(SwarmDefinition)
                    .where(SwarmDefinition.swarm_key == s_spec["swarm_key"])
                    .options(selectinload(SwarmDefinition.memberships))
                )
            ).scalar_one_or_none()

            member_keys = [m[0] for m in s_spec["members"]]
            is_new_swarm = swarm is None
            if is_new_swarm:
                swarm = SwarmDefinition(
                    swarm_key=s_spec["swarm_key"],
                    name=s_spec["name"],
                    category=s_spec["category"],
                    priority=s_spec["priority"],
                    description=s_spec["description"],
                    current_version="1.0.0",
                    execution_mode="ACTIVE",
                    health_status="HEALTHY",
                    deployment_status="ACTIVE",
                    security_evaluation_status="APPROVED",
                    capabilities=s_spec["capabilities"],
                    compatibility_info={"min_agent_schema": "1.0.0", "member_keys": member_keys},
                    last_health_check=datetime.now(timezone.utc),
                )
                db.add(swarm)
                await db.flush()

                s_ver = SwarmVersion(
                    swarm_id=swarm.id,
                    version="1.0.0",
                    deployment_identifier=f"{s_spec['swarm_key']}-1.0.0-{settings.ENVIRONMENT}",
                    manifest_json={"capabilities": s_spec["capabilities"], "members": member_keys},
                    compatibility_info={"min_agent_schema": "1.0.0"},
                    execution_mode="ACTIVE",
                    is_approved=True,
                )
                db.add(s_ver)
                await db.flush()

                db.add(SwarmDeployment(
                    swarm_version_id=s_ver.id,
                    environment=settings.ENVIRONMENT,
                    deployment_identifier=s_ver.deployment_identifier,
                    active_mode="ACTIVE",
                    status="HEALTHY",
                ))
                swarms_upserted += 1

            existing_member_ids = set() if is_new_swarm else {m.agent_id for m in (swarm.memberships or [])}
            for agent_key, role_in_swarm, is_required, priority_order in s_spec["members"]:
                member_agent = agent_by_key.get(agent_key)
                if member_agent and member_agent.id not in existing_member_ids:
                    db.add(SwarmMembership(
                        swarm_id=swarm.id,
                        agent_id=member_agent.id,
                        role_in_swarm=role_in_swarm,
                        is_required=is_required,
                        priority_order=priority_order,
                    ))
                    existing_member_ids.add(member_agent.id)
                    memberships_upserted += 1

        await record_audit_event_safe(
            db,
            actor=actor,
            action="REGISTRY_CATALOG_BOOTSTRAPPED",
            resource_type="swarm_registry",
            resource_id="canonical_catalog",
            metadata_json={
                "agents_upserted": agents_upserted,
                "swarms_upserted": swarms_upserted,
                "memberships_upserted": memberships_upserted,
            },
        )
        await db.commit()
        return {
            "agents_upserted": agents_upserted,
            "swarms_upserted": swarms_upserted,
            "memberships_upserted": memberships_upserted,
        }

    @classmethod
    async def register_agent(
        cls,
        db: AsyncSession,
        req: AgentRegistrationRequest,
        *,
        actor: User,
    ) -> Dict[str, Any]:
        """Registers a new agent or adds a new unpromoted/approved version & capabilities."""
        existing = (
            await db.execute(
                select(AgentDefinition)
                .where(AgentDefinition.agent_key == req.agent_key)
                .options(selectinload(AgentDefinition.versions), selectinload(AgentDefinition.capabilities))
            )
        ).scalar_one_or_none()

        if existing is None:
            agent = AgentDefinition(
                agent_key=req.agent_key,
                display_name=req.display_name,
                description=req.description,
                owner_subsystem=req.owner_subsystem,
                is_reusable=req.is_reusable,
                required_permissions=req.required_permissions,
                current_version=req.version,
                status="ACTIVE",
                health_status="HEALTHY",
                availability=True,
            )
            db.add(agent)
            await db.flush()
        else:
            agent = existing
            agent.display_name = req.display_name
            agent.description = req.description
            agent.required_permissions = req.required_permissions

        ver_match = next((v for v in (existing.versions if existing else []) if v.version == req.version), None)
        if ver_match is None:
            ver = AgentVersion(
                agent_id=agent.id,
                version=req.version,
                model_version=req.model_version,
                runtime_class=req.runtime_class,
                input_schema=req.input_schema,
                output_schema=req.output_schema,
                status="APPROVED",
                is_approved=True,
                approved_by_snapshot=actor.email,
            )
            db.add(ver)

        existing_cap_keys = {c.capability_key for c in (existing.capabilities if existing else [])}
        for cap in req.capabilities:
            if cap.capability_key not in existing_cap_keys:
                db.add(AgentCapability(
                    agent_id=agent.id,
                    capability_key=cap.capability_key,
                    supported_tasks=cap.supported_tasks,
                    supported_evidence_types=cap.supported_evidence_types,
                    expected_latency_ms=cap.expected_latency_ms,
                    cost_tier=cap.cost_tier,
                    required_data_scopes=cap.required_data_scopes,
                ))

        await record_audit_event_safe(
            db,
            actor=actor,
            action="AGENT_REGISTERED",
            resource_type="agent_definition",
            resource_id=req.agent_key,
            metadata_json={"version": req.version, "capabilities": [c.capability_key for c in req.capabilities]},
        )
        await db.commit()
        return {"agent_key": agent.agent_key, "version": req.version, "status": agent.status}

    @classmethod
    async def list_agents(cls, db: AsyncSession) -> List[Dict[str, Any]]:
        rows = (
            await db.execute(
                select(AgentDefinition)
                .options(selectinload(AgentDefinition.capabilities), selectinload(AgentDefinition.versions))
                .order_by(AgentDefinition.agent_key)
            )
        ).scalars().all()
        return [
            {
                "id": str(a.id),
                "agent_key": a.agent_key,
                "display_name": a.display_name,
                "owner_subsystem": a.owner_subsystem,
                "current_version": a.current_version,
                "status": a.status,
                "health_status": a.health_status,
                "availability": a.availability,
                "is_reusable": a.is_reusable,
                "required_permissions": a.required_permissions or [],
                "capabilities": [
                    {
                        "capability_key": c.capability_key,
                        "supported_tasks": c.supported_tasks or [],
                        "supported_evidence_types": c.supported_evidence_types or [],
                        "expected_latency_ms": c.expected_latency_ms,
                        "cost_tier": c.cost_tier,
                    }
                    for c in (a.capabilities or [])
                ],
            }
            for a in rows
        ]

    @classmethod
    async def get_agent_capabilities(cls, db: AsyncSession, agent_key: str) -> Optional[Dict[str, Any]]:
        agent = (
            await db.execute(
                select(AgentDefinition)
                .where(AgentDefinition.agent_key == agent_key)
                .options(selectinload(AgentDefinition.capabilities), selectinload(AgentDefinition.versions))
            )
        ).scalar_one_or_none()
        if not agent:
            return None
        return {
            "agent_key": agent.agent_key,
            "current_version": agent.current_version,
            "required_permissions": agent.required_permissions or [],
            "health_status": agent.health_status,
            "availability": agent.availability,
            "versions": [
                {
                    "version": v.version,
                    "model_version": v.model_version,
                    "input_schema": v.input_schema or {},
                    "output_schema": v.output_schema or {},
                    "is_approved": v.is_approved,
                    "status": v.status,
                }
                for v in (agent.versions or [])
            ],
            "capabilities": [
                {
                    "capability_key": c.capability_key,
                    "supported_tasks": c.supported_tasks or [],
                    "supported_evidence_types": c.supported_evidence_types or [],
                    "expected_latency_ms": c.expected_latency_ms,
                    "cost_tier": c.cost_tier,
                    "required_data_scopes": c.required_data_scopes or [],
                }
                for c in (agent.capabilities or [])
            ],
        }

    @classmethod
    async def record_agent_health(
        cls,
        db: AsyncSession,
        agent_key: str,
        report: AgentHealthReportRequest,
        *,
        actor_label: str = "SYSTEM",
    ) -> Optional[Dict[str, Any]]:
        agent = (
            await db.execute(select(AgentDefinition).where(AgentDefinition.agent_key == agent_key))
        ).scalar_one_or_none()
        if not agent:
            return None

        agent.health_status = report.health_status
        agent.availability = bool(report.availability and report.security_status != "ISOLATED")
        if report.security_status == "ISOLATED":
            agent.status = "ISOLATED"
        agent.performance_metrics = {
            "success_rate": report.success_rate,
            "failure_rate": report.failure_rate,
            "avg_latency_ms": report.avg_latency_ms,
            "invalid_output_rate": report.invalid_output_rate,
            "reported_by": actor_label,
        }

        rec = AgentHealthRecord(
            agent_id=agent.id,
            health_status=report.health_status,
            availability=agent.availability,
            success_rate=report.success_rate,
            failure_rate=report.failure_rate,
            avg_latency_ms=report.avg_latency_ms,
            invalid_output_rate=report.invalid_output_rate,
            dependency_status=report.dependency_status,
            security_status=report.security_status,
        )
        db.add(rec)
        await db.commit()
        return {
            "agent_key": agent.agent_key,
            "health_status": agent.health_status,
            "availability": agent.availability,
            "status": agent.status,
            "performance_metrics": agent.performance_metrics,
        }

    @classmethod
    async def discover_eligible_agents(
        cls,
        db: AsyncSession,
        *,
        task_type: str,
        caller_permissions: Sequence[str],
        evidence_type: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Capability discovery (Spec Part 2C): matches task_type, checks availability
        and non-isolated status, and enforces caller permission compatibility.
        """
        rows = (
            await db.execute(
                select(AgentDefinition)
                .where(
                    AgentDefinition.status != "ISOLATED",
                    AgentDefinition.status != "DEPRECATED",
                    AgentDefinition.availability.is_(True),
                    AgentDefinition.health_status.in_(["HEALTHY", "DEGRADED"]),
                )
                .options(selectinload(AgentDefinition.capabilities))
            )
        ).scalars().all()

        granted = set(caller_permissions)
        matches: List[Dict[str, Any]] = []
        for agent in rows:
            req_perms = set(agent.required_permissions or [])
            if not req_perms.issubset(granted):
                continue
            for cap in agent.capabilities or []:
                tasks = set(cap.supported_tasks or [])
                ev_types = set(cap.supported_evidence_types or [])
                if task_type in tasks and (not evidence_type or evidence_type in ev_types):
                    matches.append({
                        "agent_key": agent.agent_key,
                        "version": agent.current_version,
                        "capability_key": cap.capability_key,
                        "expected_latency_ms": cap.expected_latency_ms,
                        "cost_tier": cap.cost_tier,
                        "health_status": agent.health_status,
                    })
                    break
        matches.sort(key=lambda x: (0 if x["health_status"] == "HEALTHY" else 1, x["expected_latency_ms"]))
        return matches

    @classmethod
    async def list_swarms(cls, db: AsyncSession) -> List[Dict[str, Any]]:
        swarms = (
            await db.execute(
                select(SwarmDefinition)
                .options(selectinload(SwarmDefinition.memberships).selectinload(SwarmMembership.agent))
                .order_by(SwarmDefinition.swarm_key)
            )
        ).scalars().all()
        out = []
        for s in swarms:
            members = sorted(s.memberships or [], key=lambda m: m.priority_order)
            out.append({
                "id": str(s.id),
                "swarm_key": s.swarm_key,
                "name": s.name,
                "category": s.category,
                "priority": s.priority,
                "current_version": s.current_version,
                "execution_mode": s.execution_mode,
                "health_status": s.health_status,
                "security_evaluation_status": s.security_evaluation_status,
                "capabilities": s.capabilities or [],
                "member_agents": [
                    {
                        "agent_key": m.agent.agent_key,
                        "role_in_swarm": m.role_in_swarm,
                        "is_required": m.is_required,
                        "health_status": m.agent.health_status,
                        "availability": m.agent.availability,
                    }
                    for m in members
                    if m.agent is not None
                ],
                "last_health_check": s.last_health_check.isoformat() if s.last_health_check else None,
            })
        return out

    @classmethod
    async def get_swarm_health(cls, db: AsyncSession, swarm_key: str) -> Optional[Dict[str, Any]]:
        swarm = (
            await db.execute(
                select(SwarmDefinition)
                .where(SwarmDefinition.swarm_key == swarm_key)
                .options(selectinload(SwarmDefinition.memberships).selectinload(SwarmMembership.agent))
            )
        ).scalar_one_or_none()
        if not swarm:
            return None

        # Derive live swarm health from required members as well (process-running != healthy)
        required_unhealthy = [
            m.agent.agent_key
            for m in (swarm.memberships or [])
            if m.is_required and m.agent and (not m.agent.availability or m.agent.health_status == "UNHEALTHY" or m.agent.status == "ISOLATED")
        ]
        effective_health = "DEGRADED" if required_unhealthy and swarm.health_status == "HEALTHY" else swarm.health_status
        return {
            "swarm_key": swarm.swarm_key,
            "execution_mode": swarm.execution_mode,
            "health_status": effective_health,
            "security_evaluation_status": swarm.security_evaluation_status,
            "required_unhealthy_members": required_unhealthy,
            "member_count": len(swarm.memberships or []),
            "last_health_check": swarm.last_health_check.isoformat() if swarm.last_health_check else None,
        }

    @classmethod
    async def get_swarm_versions(cls, db: AsyncSession, swarm_key: str) -> Optional[Dict[str, Any]]:
        swarm = (
            await db.execute(
                select(SwarmDefinition)
                .where(SwarmDefinition.swarm_key == swarm_key)
                .options(selectinload(SwarmDefinition.versions))
            )
        ).scalar_one_or_none()
        if not swarm:
            return None
        return {
            "swarm_key": swarm.swarm_key,
            "current_version": swarm.current_version,
            "versions": [
                {
                    "version": v.version,
                    "deployment_identifier": v.deployment_identifier,
                    "execution_mode": v.execution_mode,
                    "is_approved": v.is_approved,
                    "compatibility_info": v.compatibility_info or {},
                    "created_at": v.created_at.isoformat() if v.created_at else None,
                }
                for v in (swarm.versions or [])
            ],
        }

    @classmethod
    async def update_swarm_mode(
        cls,
        db: AsyncSession,
        swarm_key: str,
        req: SwarmModeUpdateRequest,
        *,
        actor: User,
    ) -> Optional[Dict[str, Any]]:
        swarm = (
            await db.execute(select(SwarmDefinition).where(SwarmDefinition.swarm_key == swarm_key))
        ).scalar_one_or_none()
        if not swarm:
            return None

        prev_mode = swarm.execution_mode
        swarm.execution_mode = req.execution_mode
        swarm.last_health_check = datetime.now(timezone.utc)
        if req.execution_mode == "ISOLATED":
            swarm.security_evaluation_status = "ISOLATED"
        elif swarm.security_evaluation_status == "ISOLATED":
            swarm.security_evaluation_status = "APPROVED"

        db.add(SwarmHealthRecord(
            swarm_id=swarm.id,
            health_status=swarm.health_status,
            execution_mode=req.execution_mode,
            security_status="ISOLATED" if req.execution_mode == "ISOLATED" else "CLEAN",
        ))
        await record_audit_event_safe(
            db,
            actor=actor,
            action="SWARM_EXECUTION_MODE_CHANGED",
            resource_type="swarm_definition",
            resource_id=swarm_key,
            metadata_json={"from_mode": prev_mode, "to_mode": req.execution_mode, "reason": req.reason},
        )
        await db.commit()
        return {
            "swarm_key": swarm.swarm_key,
            "previous_mode": prev_mode,
            "execution_mode": swarm.execution_mode,
            "security_evaluation_status": swarm.security_evaluation_status,
        }
