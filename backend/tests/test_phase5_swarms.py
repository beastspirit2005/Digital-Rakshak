"""
Phase 5 Verification Suite — Cross-Case Intelligence & Swarms 02, 03, 06
========================================================================
Tests:
1. SWARM_06_CROSS_CASE: KnowledgeBase semantic similarity (with self-exclusion &
   threshold guard), CampaignAgent `case_similarity`, and ClusterAnalysisAgent
   `relationship_discovery` / `campaign_clustering` via Neo4j `IntelligenceGraph`.
2. SWARM_02_PHISHING: Phishing & social-engineering specialization (`social_engineering_detection`,
   MITRE/coercion detection, dynamic phishing objective planning).
3. SWARM_03_MULE_NETWORK: `account_relationship_analysis` via `get_transaction_fraud_ring` +
   `network_behaviour_analysis` (`AML-T101` / `AML-T102`).
4. False-attribution safeguards (`ANALYTICAL_LEAD_ONLY`, never elevated to `VERIFIED_EVIDENCE`,
   corroboration vs unverified separation) and `IntelligenceAgent` DR-IO entity normalization.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from domain.agents.intelligence_agent import IntelligenceAgent
from infrastructure.db.knowledge import KnowledgeBase
from raic.drio.case_understanding import CaseUnderstandingEngine
from raic.drio.correlation_engine import EvidenceCorrelationEngine
from raic.drio.orchestrator import DRIOOrchestrator
from raic.drio.planning_engine import InvestigationPlanningEngine
from raic.drio.schemas import StructuredCaseContext
from raic.factory import RAICFactory
from shared.contexts.investigation import AgentContext, EvidenceContext, RuntimeContext
from shared.contracts.registry import AgentFindingContract


# ── 1. SWARM 06: Semantic Similarity & Self-Exclusion Safeguard ───────────────

@pytest.mark.asyncio
async def test_swarm06_knowledge_similarity_and_self_exclusion_safeguard():
    kb = KnowledgeBase()
    # Deterministic vectors simulating pgvector/SentenceTransformer embeddings without heavy load
    async def _mock_embed(text: str):
        t = text.lower()
        if "trai" in t or "digital arrest" in t:
            return [0.9, 0.3, 0.1, 0.0]
        if "lottery" in t:
            return [0.0, 0.1, 0.9, 0.4]
        return [0.1, 0.9, 0.0, 0.2]

    kb.get_embedding = _mock_embed  # type: ignore[method-assign]

    candidates = [
        {"case_id": "CASE-SELF", "scam_text": "TRAI digital arrest threat extortion demand"},
        {"case_id": "CASE-SIMILAR-01", "scam_text": "Fake TRAI call warning digital arrest by CBI"},
        {"case_id": "CASE-UNRELATED-99", "scam_text": "Won fake international lottery prize"},
    ]

    matches = await kb.match_similar_incidents(
        "Caller claimed TRAI digital arrest warrant unless money sent.",
        candidates,
        exclude_case_id="CASE-SELF",
        threshold=0.70,
    )
    assert len(matches) == 1
    assert matches[0]["case_id"] == "CASE-SIMILAR-01"
    assert matches[0]["lead_type"] == "ANALYTICAL_LEAD_ONLY"
    assert matches[0]["requires_corroboration"] is True


@pytest.mark.asyncio
async def test_swarm06_cluster_and_campaign_agents_label_leads_never_proof():
    registry, _, _ = RAICFactory.build(ai_mode="local")
    cluster_agent = registry.get("cluster_agent")
    campaign_agent = registry.get("campaign_agent")

    fake_graph = AsyncMock()
    # Graph returns both self-case ID (must be filtered!) and a related cross-case ID
    fake_graph.get_related_cases = AsyncMock(
        side_effect=lambda label, val: ["CASE-CUR", "CASE-EXT-77"] if "9876543210" in val else []
    )
    fake_graph.get_transaction_fraud_ring = AsyncMock(return_value={})

    with patch("infrastructure.graph.neo4j_client.IntelligenceGraph", return_value=fake_graph):
        res_cluster = await cluster_agent.execute(
            AgentContext(
                investigation_id="CASE-CUR",
                correlation_id="CORR-S6",
                evidence_target=EvidenceContext(
                    evidence_id="ev-s6",
                    content_type="text/plain",
                    raw_data="Scammer called from +91 9876543210.",
                    metadata={
                        "task_type": "relationship_discovery",
                        "extracted_entities": {"phones": ["9876543210"], "upi_ids": [], "urls": [], "ifsc_codes": []},
                    },
                ),
                runtime=RuntimeContext(),
            )
        )

    assert res_cluster.status == "SUCCESS"
    assert res_cluster.metadata["lead_type"] == "ANALYTICAL_LEAD_ONLY"
    assert res_cluster.metadata["requires_corroboration"] is True
    # Self-case filtered out cleanly!
    assert res_cluster.metadata["related_case_ids"] == ["CASE-EXT-77"]
    assert "not proof of criminal involvement" in res_cluster.metadata["attribution_safeguard"].lower()

    res_camp = await campaign_agent.execute(
        AgentContext(
            investigation_id="CASE-CUR",
            correlation_id="CORR-S6",
            evidence_target=EvidenceContext(
                evidence_id="ev-s6",
                content_type="text/plain",
                raw_data="Caller claimed digital arrest by CBI over Skype demanding Rs 50000.",
                metadata={
                    "task_type": "case_similarity",
                    "candidate_incidents": [
                        {"case_id": "CASE-CUR", "narrative": "Caller claimed digital arrest by CBI over Skype demanding Rs 50000."},
                        {"case_id": "CASE-PEER-2", "narrative": "Caller claimed digital arrest by CBI over Skype demanding Rs 50000."},
                    ],
                },
            ),
            runtime=RuntimeContext(),
        )
    )
    assert res_camp.status == "SUCCESS"
    assert res_camp.metadata["lead_type"] == "ANALYTICAL_LEAD_ONLY"
    sim_ids = [lead["case_id"] for lead in res_camp.metadata["similarity_leads"]]
    assert "CASE-PEER-2" in sim_ids and "CASE-CUR" not in sim_ids


# ── 2. SWARM 02: Phishing & Social Engineering Tactics ────────────────────────

@pytest.mark.asyncio
async def test_swarm02_social_engineering_detection_offline_and_planned():
    registry, _, _ = RAICFactory.build(ai_mode="local")
    behaviour_agent = registry.get("behaviour_agent")

    phish_narrative = (
        "Urgent SBI KYC blocked within 2 hours! Install support.apk via AnyDesk and "
        "enter OTP at https://sbi-kyc-help.xyz/login immediately."
    )
    res_beh = await behaviour_agent.execute(
        AgentContext(
            investigation_id="CASE-PH2",
            correlation_id="CORR-PH2",
            evidence_target=EvidenceContext(
                evidence_id="ev-ph2",
                content_type="text/plain",
                raw_data=phish_narrative,
                metadata={"task_type": "social_engineering_detection"},
            ),
            runtime=RuntimeContext(),
        )
    )
    assert res_beh.status == "SUCCESS"
    tactics = " ".join(res_beh.evidence_links)
    assert "T1566" in tactics  # Impersonation
    assert "T1484" in tactics  # Urgency
    assert "T1111" in tactics  # OTP Harvesting
    assert "T1219" in tactics  # Remote Access

    ctx = CaseUnderstandingEngine().build_context(
        case=SimpleNamespace(id=uuid.uuid4(), case_number="DR-PH-5", scam_text=phish_narrative, scam_type_code="PHISHING")
    )
    task_types = {o.task_type for o in InvestigationPlanningEngine().plan(ctx)}
    assert {"phishing_url_analysis", "social_engineering_detection", "ioc_matching", "case_similarity"}.issubset(task_types)


# ── 3. SWARM 03: Mule Network Graph & Network Behaviour ───────────────────────

@pytest.mark.asyncio
async def test_swarm03_mule_network_fraud_ring_and_layering_cues():
    registry, _, _ = RAICFactory.build(ai_mode="local")
    cluster_agent = registry.get("cluster_agent")
    behaviour_agent = registry.get("behaviour_agent")

    fake_graph = AsyncMock()
    fake_graph.get_related_cases = AsyncMock(return_value=[])
    fake_graph.get_transaction_fraud_ring = AsyncMock(
        return_value={
            "graph_risk_score": 0.80,
            "ring_detected": True,
            "shared_device_accounts": 3,
            "beneficiary_fan_in": 6,
            "device_cluster": ["acc1", "acc2", "acc3"],
            "fan_in_accounts": ["v1", "v2", "v3", "v4", "v5", "v6"],
        }
    )

    with patch("infrastructure.graph.neo4j_client.IntelligenceGraph", return_value=fake_graph):
        res_mule = await cluster_agent.execute(
            AgentContext(
                investigation_id="CASE-MULE-1",
                correlation_id="CORR-M1",
                evidence_target=EvidenceContext(
                    evidence_id="ev-m1",
                    content_type="text/plain",
                    raw_data="Funds split across multiple mule accounts to syndicate@okaxis and proxy@ybl.",
                    metadata={
                        "task_type": "account_relationship_analysis",
                        "transaction": {"account_id": "v1", "beneficiary_id": "syndicate@okaxis", "device_id": "dev-99"},
                        "extracted_entities": {"upi_ids": ["syndicate@okaxis", "proxy@ybl"], "ifsc_codes": []},
                    },
                ),
                runtime=RuntimeContext(),
            )
        )

    assert res_mule.status == "SUCCESS"
    assert res_mule.metadata["ring_details"]["ring_detected"] is True
    assert res_mule.metadata["lead_type"] == "ANALYTICAL_LEAD_ONLY"
    assert res_mule.metadata["requires_corroboration"] is True

    res_net = await behaviour_agent.execute(
        AgentContext(
            investigation_id="CASE-MULE-1",
            correlation_id="CORR-M1",
            evidence_target=EvidenceContext(
                evidence_id="ev-m1",
                content_type="text/plain",
                raw_data="Recruited via Telegram channel to rent account for commission and split transfer layered USDT funds.",
                metadata={"task_type": "network_behaviour_analysis"},
            ),
            runtime=RuntimeContext(),
        )
    )
    assert res_net.status == "SUCCESS"
    assert "MULE_LAYERING" in res_net.metadata["network_tactics"]
    assert "MULE_RECRUITMENT" in res_net.metadata["network_tactics"]


# ── 4. False-Attribution Safeguards & IntelligenceAgent Entity Normalization ──

@pytest.mark.asyncio
async def test_correlation_safeguards_and_intelligence_agent_entity_keys():
    correlator = EvidenceCorrelationEngine()
    ctx = StructuredCaseContext(
        case_id=str(uuid.uuid4()),
        case_number="DR-SAFE-5",
        fraud_category="MULE_NETWORK",
        narrative="Multiple accounts observed.",
    )
    contracts = [
        # Uncorroborated lead (zero evidence_references and zero related_case_ids) -> must land in UNVERIFIED_INTELLIGENCE
        AgentFindingContract(
            task_id="t-uncorr",
            agent_id="cluster_agent",
            agent_version="1.0.0",
            finding_classification="ANALYTICAL_INFERENCE",
            findings=["Unverified single-edge graph lead"],
            evidence_references=[],
            confidence_score=0.55,
            metadata={"lead_type": "ANALYTICAL_LEAD_ONLY"},
        ),
        # Corroborated cross-case lead -> analytical_inferences ONLY (never verified_findings) + safeguard limitation!
        AgentFindingContract(
            task_id="t-corr",
            agent_id="cluster_agent",
            agent_version="1.0.0",
            finding_classification="ANALYTICAL_INFERENCE",
            findings=["Shared phone lead with CASE-EXT-9"],
            evidence_references=["CASE-EXT-9"],
            confidence_score=0.78,
            metadata={"lead_type": "ANALYTICAL_LEAD_ONLY", "related_case_ids": ["CASE-EXT-9"]},
        ),
    ]
    verified, analytical, unverified, _, _ = correlator.correlate_and_classify(context=ctx, contracts=contracts)
    assert len(verified) == 0
    assert len(unverified) == 1 and "Unverified single-edge graph lead" in unverified[0].statement
    assert len(analytical) == 1
    assert any("not standalone proof" in lim.lower() for lim in analytical[0].limitations)

    # Verify IntelligenceAgent persists lowercase DR-IO entities cleanly
    mock_graph = AsyncMock()
    mock_repo = AsyncMock()
    with patch("infrastructure.graph.neo4j_client.IntelligenceGraph", return_value=mock_graph), \
         patch("infrastructure.repositories.entity_repository.EntityRepository", return_value=mock_repo):
        await IntelligenceAgent().execute(
            {
                "case_number": "DR-IDX-5",
                "decision": {"decision": "SCAM"},
                "entities": {
                    "phones": ["9876543210"],
                    "urls": ["https://bad.xyz"],
                    "upi_ids": ["mule@okaxis"],
                    "ifsc_codes": ["SBIN0001234"],
                },
            },
            "DR-IDX-5",
        )
    assert mock_graph.add_case_entity_link.await_count == 4
    assert mock_repo.store_entity.await_count == 4
