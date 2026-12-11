"""
Module B — DR-IO Investigation Planning Engine
==============================================
Decomposes a StructuredCaseContext into concrete, dependency-ordered
InvestigationObjectives without hardcoding one monolithic agent sequence.
"""

from __future__ import annotations

from typing import List, Optional

from raic.drio.schemas import InvestigationObjective, StructuredCaseContext


class InvestigationPlanningEngine:
    """
    Translates case context into modular investigative objectives aligned with
    canonical AgentCapability task types.
    """

    def plan(
        self,
        context: StructuredCaseContext,
        *,
        proposed_objectives: Optional[List[InvestigationObjective]] = None,
    ) -> List[InvestigationObjective]:
        """
        Generates dynamic investigation objectives from case context.
        If `proposed_objectives` (e.g. from an external/LLM recommender) are
        provided, merges them safely while still requiring downstream
        AgentSelectionEngine + PlanPolicyValidator approval.
        """
        if proposed_objectives:
            return list(proposed_objectives)

        objectives: List[InvestigationObjective] = []
        primary_ids: List[str] = []

        # 1. Core threat & social engineering objectives
        if context.fraud_category == "PHISHING" or context.extracted_entities.get("urls"):
            objectives.append(
                InvestigationObjective(
                    objective_id="obj_phishing_url",
                    title="Phishing & Suspicious URL Classification",
                    task_type="phishing_url_analysis",
                    preferred_swarm_key="SWARM_02_PHISHING",
                    priority=1,
                    rationale="URLs or phishing indicators detected in complaint.",
                )
            )
            primary_ids.append("obj_phishing_url")
            objectives.append(
                InvestigationObjective(
                    objective_id="obj_social_eng",
                    title="Social Engineering & Impersonation Tactics",
                    task_type="social_engineering_detection",
                    preferred_swarm_key="SWARM_02_PHISHING",
                    priority=1,
                    rationale="Detect coercion, brand/authority impersonation, and credential harvesting cues.",
                )
            )
            primary_ids.append("obj_social_eng")
        else:
            objectives.append(
                InvestigationObjective(
                    objective_id="obj_threat_classify",
                    title="Primary Cyber Threat Classification",
                    task_type="threat_classification",
                    preferred_swarm_key="SWARM_05_THREAT_INTEL",
                    priority=1,
                    rationale="Determine baseline cybercrime threat taxonomy.",
                )
            )
            primary_ids.append("obj_threat_classify")
            objectives.append(
                InvestigationObjective(
                    objective_id="obj_behaviour",
                    title="Fraud Behaviour & Social Engineering Analysis",
                    task_type="fraud_behaviour_analysis",
                    preferred_swarm_key="SWARM_01_UPI_FRAUD"
                    if context.fraud_category == "UPI_FRAUD"
                    else "SWARM_02_PHISHING",
                    priority=1,
                    rationale="Identify coercion, urgency, and psychological manipulation cues.",
                )
            )
            primary_ids.append("obj_behaviour")

        # 2. Financial / UPI / Mule transaction analysis when financial signals exist
        has_financial_signals = (
            context.fraud_category in ("UPI_FRAUD", "MULE_NETWORK")
            or bool(context.synthesized_transaction)
            or bool(context.extracted_entities.get("upi_ids"))
            or bool(context.extracted_entities.get("utr_refs"))
            or (context.estimated_loss_inr is not None and context.estimated_loss_inr > 0)
        )
        if has_financial_signals:
            objectives.append(
                InvestigationObjective(
                    objective_id="obj_txn_pattern",
                    title="Transaction Pattern & Financial Risk Analysis",
                    task_type="transaction_pattern_analysis",
                    preferred_swarm_key="SWARM_01_UPI_FRAUD",
                    priority=1,
                    rationale="Analyze financial fraud signals, amount anomaly, and attack DNA.",
                )
            )
            primary_ids.append("obj_txn_pattern")

            objectives.append(
                InvestigationObjective(
                    objective_id="obj_bank_psp",
                    title="Bank & PSP Institution Resolution",
                    task_type="bank_psp_check",
                    preferred_swarm_key="SWARM_01_UPI_FRAUD",
                    priority=1,
                    rationale="Resolve remitter/beneficiary banks and candidate PSP handles.",
                )
            )

            objectives.append(
                InvestigationObjective(
                    objective_id="obj_txn_flow",
                    title="Payment Rail & Transaction Flow Trace",
                    task_type="transaction_flow_analysis",
                    preferred_swarm_key="SWARM_01_UPI_FRAUD",
                    priority=2,
                    depends_on_objectives=["obj_bank_psp"],
                    rationale="Trace fund movement hops across payment rails and escalation contacts.",
                )
            )

            objectives.append(
                InvestigationObjective(
                    objective_id="obj_timeline",
                    title="Financial Incident Timeline Reconstruction",
                    task_type="temporal_analysis",
                    preferred_swarm_key="SWARM_01_UPI_FRAUD",
                    priority=2,
                    rationale="Reconstruct sequence of events across complaint narrative.",
                )
            )

            if context.available_evidence:
                objectives.append(
                    InvestigationObjective(
                        objective_id="obj_fin_ev_corr",
                        title="Financial Evidence & Identifier Correlation",
                        task_type="financial_evidence_correlation",
                        preferred_swarm_key="SWARM_01_UPI_FRAUD",
                        priority=2,
                        rationale="Correlate financial transaction indicators against uploaded evidence artifacts.",
                    )
                )

        # 3. Digital evidence verification when artifacts or text exist
        if context.available_evidence or context.narrative:
            objectives.append(
                InvestigationObjective(
                    objective_id="obj_evidence_verify",
                    title="Digital Evidence Authenticity & Hash Verification",
                    task_type="evidence_verification",
                    preferred_swarm_key="SWARM_04_EVIDENCE_FORENSICS",
                    priority=1,
                    rationale="Verify attached evidence hashes, formats, and custody chain.",
                )
            )
            primary_ids.append("obj_evidence_verify")

        if any(ev.file_path or ev.sha256 for ev in context.available_evidence):
            objectives.append(
                InvestigationObjective(
                    objective_id="obj_custody_check",
                    title="Evidence Chain-of-Custody Validation",
                    task_type="chain_of_custody_validation",
                    preferred_swarm_key="SWARM_04_EVIDENCE_FORENSICS",
                    priority=2,
                    depends_on_objectives=["obj_evidence_verify"],
                    rationale="Validate provenance, uploader identity, and hash chain custody metadata.",
                )
            )

        # 4. Modality-specific forensics (only if actual image / audio file exists)
        if any(ev.evidence_type == "IMAGE" and ev.file_path for ev in context.available_evidence):
            objectives.append(
                InvestigationObjective(
                    objective_id="obj_vision_ocr",
                    title="Visual Evidence OCR & Spoofing Analysis",
                    task_type="image_analysis",
                    required_evidence_type="image/*",
                    preferred_swarm_key="SWARM_04_EVIDENCE_FORENSICS",
                    priority=2,
                    rationale="Extract OCR and impersonation indicators from attached image.",
                )
            )

        if any(ev.evidence_type == "AUDIO" and ev.file_path for ev in context.available_evidence):
            objectives.append(
                InvestigationObjective(
                    objective_id="obj_voice_transcript",
                    title="Audio Evidence Transcription & Voice Cue Analysis",
                    task_type="audio_evidence_transcription",
                    required_evidence_type="audio/*",
                    preferred_swarm_key="SWARM_04_EVIDENCE_FORENSICS",
                    priority=2,
                    rationale="Transcribe submitted voice/call recording evidence.",
                )
            )

        # 5. Spatial telemetry (only when latitude/longitude provided)
        if (
            context.location_metadata.get("latitude") is not None
            and context.location_metadata.get("longitude") is not None
        ):
            objectives.append(
                InvestigationObjective(
                    objective_id="obj_geospatial",
                    title="Geospatial Hotspot & Spatial Risk Telemetry",
                    task_type="geospatial_analysis",
                    preferred_swarm_key="SWARM_03_MULE_NETWORK",
                    priority=3,
                    rationale="Evaluate spatial hotspot correlation near reported coordinates.",
                )
            )

        # 6. Threat Intel IOC extraction, downstream correlation, regulatory enrichment, and trust validation
        if (
            context.extracted_entities.get("urls")
            or context.extracted_entities.get("upi_ids")
            or context.extracted_entities.get("phones")
        ):
            objectives.append(
                InvestigationObjective(
                    objective_id="obj_ioc_match",
                    title="Indicator of Compromise (IOC) Extraction & Matching",
                    task_type="ioc_matching",
                    preferred_swarm_key="SWARM_05_THREAT_INTEL",
                    priority=2,
                    rationale="Evaluate URLs, domains, VPAs, and phone numbers against threat intel indicators.",
                )
            )
        has_multi_account_signals = (
            context.fraud_category == "MULE_NETWORK"
            or len(context.extracted_entities.get("upi_ids") or []) >= 2
            or len(context.extracted_entities.get("ifsc_codes") or []) >= 2
        )
        if has_multi_account_signals:
            objectives.append(
                InvestigationObjective(
                    objective_id="obj_mule_accounts",
                    title="Mule Account & Graph Relationship Analysis",
                    task_type="account_relationship_analysis",
                    preferred_swarm_key="SWARM_03_MULE_NETWORK",
                    priority=2,
                    depends_on_objectives=primary_ids[:1],
                    rationale="Analyze multi-account mule links as investigative leads.",
                )
            )
            objectives.append(
                InvestigationObjective(
                    objective_id="obj_network_behaviour",
                    title="Mule Layering & Network Behaviour Analysis",
                    task_type="network_behaviour_analysis",
                    preferred_swarm_key="SWARM_03_MULE_NETWORK",
                    priority=2,
                    rationale="Evaluate rapid fund-split and rented-account behaviour indicators.",
                )
            )

        if context.fraud_category in ("MULE_NETWORK", "PHISHING", "UPI_FRAUD") and (
            context.extracted_entities.get("upi_ids")
            or context.extracted_entities.get("phones")
            or context.extracted_entities.get("urls")
        ):
            objectives.append(
                InvestigationObjective(
                    objective_id="obj_case_similarity",
                    title="Cross-Case Semantic Similarity & Campaign Match",
                    task_type="case_similarity",
                    preferred_swarm_key="SWARM_06_CROSS_CASE",
                    priority=3,
                    depends_on_objectives=primary_ids[:1],
                    rationale="Identify semantically similar campaigns while gating attribution behind corroboration.",
                )
            )

        objectives.append(
            InvestigationObjective(
                objective_id="obj_knowledge_enrich",
                title="Regulatory & Statutory Knowledge Enrichment",
                task_type="regulatory_enrichment",
                preferred_swarm_key="SWARM_05_THREAT_INTEL",
                priority=3,
                rationale="Retrieve relevant BNS/IT Act/RBI advisory references.",
            )
        )

        objectives.append(
            InvestigationObjective(
                objective_id="obj_trust_validate",
                title="Source Reliability & Trust Validation",
                task_type="intelligence_validation",
                preferred_swarm_key="SWARM_04_EVIDENCE_FORENSICS",
                priority=4,
                depends_on_objectives=list(primary_ids[:2]),
                rationale="Perform Zero-Trust Intake Validation (ZTIVF) on source metadata.",
            )
        )

        return objectives
