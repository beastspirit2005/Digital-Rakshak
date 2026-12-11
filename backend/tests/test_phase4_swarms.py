"""
Phase 4 Verification & Evaluation Suite — Swarms 01, 04, and 05
=================================================================
Validates the first three production-oriented swarms (reusing canonical agents
through Registry + DR-IO with zero duplicate agent implementations):
- SWARM 01 — UPI & Financial Fraud (`transaction_agent`, `timeline_agent`, `evidence_agent`)
- SWARM 04 — Digital Evidence Forensics (`evidence_agent`, file magic bytes, SHA-256 tamper check, custody)
- SWARM 05 — Threat Intelligence (`threat_agent`, `campaign_agent`, passive URL/brand/IOC analysis)
- Multi-Swarm Parallel DR-IO Evaluation against golden cybercrime test cases.
"""

from __future__ import annotations

import hashlib
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from raic.drio.orchestrator import DRIOOrchestrator
from raic.drio.planning_engine import InvestigationPlanningEngine
from raic.drio.case_understanding import CaseUnderstandingEngine
from raic.drio.agent_selection import _build_in_memory_snapshot
from raic.factory import RAICFactory
from rie.engines.threat_intelligence_engine import analyze_urls_and_iocs
from shared.contexts.investigation import AgentContext, EvidenceContext, RuntimeContext


# ── 1. SWARM 01: UPI & Financial Fraud Benchmarks ─────────────────────────────

@pytest.mark.asyncio
async def test_swarm01_bank_psp_flow_timeline_and_pattern_benchmarks():
    registry, _, _ = RAICFactory.build(ai_mode="local")
    txn_agent = registry.get("transaction_agent")
    timeline_agent = registry.get("timeline_agent")

    narrative = (
        "At 10:15 AM on 12/11/2026 caller posed as SBI staff. "
        "Victim debited Rs 28500 from account SBIN0001234 via UPI UTR: 412345678901 "
        "to suspect VPA refunddesk@okicici."
    )
    txn_json = (
        '{"transaction_id": "412345678901", "amount": 28500.0, '
        '"account_id": "victim@oksbi", "beneficiary_id": "refunddesk@okicici", "channel": "UPI"}'
    )

    # 1a. Bank & PSP check distinguishes confirmed IFSC vs candidate VPA PSP handle
    ctx_psp = AgentContext(
        investigation_id="case-s1-psp",
        correlation_id="corr-s1",
        evidence_target=EvidenceContext(
            evidence_id="ev-s1",
            content_type="text/plain",
            raw_data=narrative,
            metadata={"task_type": "bank_psp_check", "narrative": narrative},
        ),
        runtime=RuntimeContext(),
    )
    res_psp = await txn_agent.execute(ctx_psp)
    assert res_psp.status == "SUCCESS"
    assert res_psp.metadata["remitter_bank"]["bank_code"] == "SBIN"
    assert res_psp.metadata["remitter_bank"]["resolution_type"] == "CONFIRMED_ACCOUNT_BANK"
    assert res_psp.metadata["beneficiary_bank"]["bank_code"] == "ICIC"
    assert res_psp.metadata["beneficiary_bank"]["resolution_type"] == "CANDIDATE_PSP_ROUTING"
    assert res_psp.metadata["beneficiary_bank"]["nodal_email"] == "anti.fraud@icicibank.com"

    # 1b. Transaction flow trace reconstructs 3 hops
    ctx_flow = AgentContext(
        investigation_id="case-s1-flow",
        correlation_id="corr-s1",
        evidence_target=EvidenceContext(
            evidence_id="ev-s1",
            content_type="application/json",
            raw_data=txn_json,
            metadata={"task_type": "transaction_flow_analysis", "narrative": narrative},
        ),
        runtime=RuntimeContext(),
    )
    res_flow = await txn_agent.execute(ctx_flow)
    assert res_flow.status == "SUCCESS"
    hops = res_flow.metadata["flow_hops"]
    assert len(hops) == 3
    assert hops[1]["reference"] == "412345678901"
    assert hops[2]["institution"] == "ICICI Bank Ltd."
    assert any("anti.fraud@icicibank.com" in f for f in res_flow.findings)

    # 1c. Transaction pattern analysis works cleanly on JSON payload
    ctx_pat = AgentContext(
        investigation_id="case-s1-pat",
        correlation_id="corr-s1",
        evidence_target=EvidenceContext(
            evidence_id="ev-s1",
            content_type="application/json",
            raw_data=txn_json,
            metadata={"task_type": "transaction_pattern_analysis", "narrative": narrative},
        ),
        runtime=RuntimeContext(),
    )
    res_pat = await txn_agent.execute(ctx_pat)
    assert res_pat.status == "SUCCESS"
    assert res_pat.confidence > 0.0
    assert "decision" in res_pat.metadata

    # 1d. Timeline extraction works offline even if AI router raises
    with patch("domain.agents.router.AIRouter.execute", AsyncMock(side_effect=RuntimeError("Offline LLM"))):
        ctx_time = AgentContext(
            investigation_id="case-s1-time",
            correlation_id="corr-s1",
            evidence_target=EvidenceContext(
                evidence_id="ev-s1",
                content_type="text/plain",
                raw_data=narrative,
                metadata={"task_type": "temporal_analysis"},
            ),
            runtime=RuntimeContext(),
        )
        res_time = await timeline_agent.execute(ctx_time)
    assert res_time.status == "SUCCESS"
    assert "12/11/2026" in res_time.metadata["temporal_markers"]
    assert any("10:15" in m for m in res_time.metadata["temporal_markers"])


# ── 2. SWARM 04: Digital Evidence Forensics Benchmarks ────────────────────────

@pytest.mark.asyncio
async def test_swarm04_forensics_hash_tamper_mime_spoof_and_pdf_checks(tmp_path):
    registry, _, _ = RAICFactory.build(ai_mode="local")
    evidence_agent = registry.get("evidence_agent")

    # 2a. Valid PNG payload + matching SHA-256 -> verified
    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
    png_sha = hashlib.sha256(png_bytes).hexdigest()
    valid_png = tmp_path / "receipt.png"
    valid_png.write_bytes(png_bytes)

    ctx_ok = AgentContext(
        investigation_id="case-s4-ok",
        correlation_id="corr-s4",
        evidence_target=EvidenceContext(
            evidence_id="ev-png-ok",
            content_type="image/png",
            raw_data=str(valid_png),
            metadata={"file_path": str(valid_png), "sha256": png_sha, "task_type": "evidence_verification"},
        ),
        runtime=RuntimeContext(),
    )
    res_ok = await evidence_agent.execute(ctx_ok)
    assert res_ok.status == "SUCCESS"
    assert res_ok.metadata["sha256_verified"] is True
    assert res_ok.metadata["file_forensics"]["detected_mime"] == "image/png"

    # 2b. Tampered PNG (hash mismatch) -> INCONCLUSIVE & sha256_verified False
    ctx_tamper = AgentContext(
        investigation_id="case-s4-tamper",
        correlation_id="corr-s4",
        evidence_target=EvidenceContext(
            evidence_id="ev-png-bad",
            content_type="image/png",
            raw_data=str(valid_png),
            metadata={"file_path": str(valid_png), "sha256": "0" * 64, "task_type": "hash_verification"},
        ),
        runtime=RuntimeContext(),
    )
    res_tamper = await evidence_agent.execute(ctx_tamper)
    assert res_tamper.status == "INCONCLUSIVE"
    assert res_tamper.metadata["sha256_verified"] is False
    assert res_tamper.metadata["file_forensics"]["tamper_detected"] is True

    # 2c. Spoofed HTML script disguised as image/png -> MIME spoofing flagged!
    html_payload = b"<!DOCTYPE html><html><script>alert(1)</script></html>"
    spoof_sha = hashlib.sha256(html_payload).hexdigest()
    spoof_file = tmp_path / "fake_screenshot.png"
    spoof_file.write_bytes(html_payload)

    ctx_spoof = AgentContext(
        investigation_id="case-s4-spoof",
        correlation_id="corr-s4",
        evidence_target=EvidenceContext(
            evidence_id="ev-spoof",
            content_type="image/png",
            raw_data=str(spoof_file),
            metadata={"file_path": str(spoof_file), "sha256": spoof_sha},
        ),
        runtime=RuntimeContext(),
    )
    res_spoof = await evidence_agent.execute(ctx_spoof)
    assert res_spoof.status == "INCONCLUSIVE"
    assert res_spoof.metadata["file_forensics"]["mime_spoofed"] is True
    assert res_spoof.metadata["sha256_verified"] is False

    # 2d. Passive PDF active-content marker inspection (/JavaScript, /OpenAction)
    pdf_bytes = b"%PDF-1.7\n1 0 obj << /OpenAction /JavaScript >> endobj\n"
    pdf_sha = hashlib.sha256(pdf_bytes).hexdigest()
    pdf_file = tmp_path / "notice.pdf"
    pdf_file.write_bytes(pdf_bytes)

    ctx_pdf = AgentContext(
        investigation_id="case-s4-pdf",
        correlation_id="corr-s4",
        evidence_target=EvidenceContext(
            evidence_id="ev-pdf",
            content_type="application/pdf",
            raw_data=str(pdf_file),
            metadata={
                "file_path": str(pdf_file),
                "sha256": pdf_sha,
                "task_type": "chain_of_custody_validation",
                "user_id": "officer-1",
            },
        ),
        runtime=RuntimeContext(),
    )
    res_pdf = await evidence_agent.execute(ctx_pdf)
    assert res_pdf.status == "SUCCESS"
    markers = res_pdf.metadata["file_forensics"]["pdf_active_markers"]
    assert "/JavaScript" in markers and "/OpenAction" in markers


# ── 3. SWARM 05: Threat Intelligence & Phishing URL Benchmarks ────────────────

@pytest.mark.asyncio
async def test_swarm05_passive_url_brand_impersonation_and_ioc_matching():
    phish_text = (
        "URGENT: Update SBI KYC today at https://sbi-kyc-update.xyz/login.apk "
        "or fallback http://198.51.100.24/verify and shortlink https://bit.ly/3fake "
        "or call +91 9876543210."
    )
    intel = analyze_urls_and_iocs(phish_text)
    flagged = {u["host"]: u["flags"] for u in intel["url_analysis"]["flagged_urls"]}
    assert "brand_impersonation:sbi" in flagged["sbi-kyc-update.xyz"]
    assert "suspicious_tld" in flagged["sbi-kyc-update.xyz"]
    assert "ip_hosted_url" in flagged["198.51.100.24"]
    assert "insecure_http" in flagged["198.51.100.24"]
    assert "url_shortener_obfuscation" in flagged["bit.ly"]
    assert intel["ioc_summary"]["total_iocs"] >= 4

    # Official SBI portal must NOT trigger brand impersonation
    benign = analyze_urls_and_iocs("Visit official portal https://sbi.co.in/web/personal-banking for info.")
    benign_flags = [f for u in benign["url_analysis"]["flagged_urls"] for f in u["flags"]]
    assert not any(f.startswith("brand_impersonation") for f in benign_flags)

    # Real ThreatAgent + CampaignAgent execution via RAICFactory
    registry, _, _ = RAICFactory.build(ai_mode="local")
    threat_agent = registry.get("threat_agent")
    campaign_agent = registry.get("campaign_agent")

    res_threat = await threat_agent.execute(
        AgentContext(
            investigation_id="case-s5",
            correlation_id="corr-s5",
            evidence_target=EvidenceContext(
                evidence_id="ev-s5",
                content_type="text/plain",
                raw_data=phish_text,
                metadata={"task_type": "ioc_matching"},
            ),
            runtime=RuntimeContext(),
        )
    )
    assert res_threat.status == "SUCCESS"
    assert res_threat.confidence >= 0.85
    assert res_threat.metadata["ioc_summary"]["total_iocs"] >= 4

    res_camp_sparse = await campaign_agent.execute(
        AgentContext(
            investigation_id="case-s5-sparse",
            correlation_id="corr-s5",
            evidence_target=EvidenceContext(evidence_id="e1", content_type="text/plain", raw_data="Hello world"),
            runtime=RuntimeContext(),
        )
    )
    res_camp_rich = await campaign_agent.execute(
        AgentContext(
            investigation_id="case-s5-rich",
            correlation_id="corr-s5",
            evidence_target=EvidenceContext(evidence_id="e2", content_type="text/plain", raw_data=phish_text),
            runtime=RuntimeContext(),
        )
    )
    # Deterministic signal density confidence replaces fake hardcoded 0.95
    assert res_camp_rich.confidence > res_camp_sparse.confidence


# ── 4. Multi-Swarm DR-IO Evaluation Against Real Factory & Canonical Plans ─────

@pytest.mark.asyncio
async def test_phase4_multi_swarm_drio_execution_with_real_canonical_agents(tmp_path):
    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
    png_sha = hashlib.sha256(png_bytes).hexdigest()
    receipt_path = tmp_path / "upi_receipt.png"
    receipt_path.write_bytes(png_bytes)

    case_id = uuid.uuid4()
    case = SimpleNamespace(
        id=case_id,
        case_number="DR-EVAL-P4-001",
        scam_text=(
            "Received fake SMS https://sbi-kyc-update.xyz/verify asking to confirm Rs 19500 "
            "transfer from SBIN0001234 via UPI UTR: 412399887766 to fraudster@okaxis."
        ),
        scam_type_code="UPI_FRAUD",
        estimated_loss_inr=19500.0,
        latitude=18.5204,
        longitude=73.8567,
        city="Pune",
        state="Maharashtra",
        submitted_by=uuid.uuid4(),
    )
    ev = SimpleNamespace(
        id=uuid.uuid4(),
        evidence_type="IMAGE",
        file_path=str(receipt_path),
        mime_type="image/png",
        file_hash_sha256=png_sha,
        content_text=None,
        storage_location="local",
        integrity_status="VERIFIED",
        extracted_metadata={},
    )

    # Verify planner emits Swarm 01 + 04 + 05 objectives dynamically without exceeding cap
    ctx = CaseUnderstandingEngine().build_context(case=case, evidence_records=[ev])
    objectives = InvestigationPlanningEngine().plan(ctx)
    task_types = {o.task_type for o in objectives}
    assert {
        "transaction_pattern_analysis",
        "bank_psp_check",
        "transaction_flow_analysis",
        "temporal_analysis",
        "evidence_verification",
        "chain_of_custody_validation",
        "financial_evidence_correlation",
        "ioc_matching",
    }.issubset(task_types)

    # Run full DRIOOrchestrator in DB-less mode using real RAICFactory agents (patching only VisionAgent heavy weights)
    registry, _, _ = RAICFactory.build(ai_mode="local")
    with patch.object(
        registry.get("vision_agent"),
        "execute",
        AsyncMock(
            return_value=__import__("shared.results.agent_result", fromlist=["AgentResult"]).AgentResult(
                status="SUCCESS", confidence=0.82, execution_time_ms=10, findings=["OCR matched UPI ID fraudster@okaxis"]
            )
        ),
    ):
        result = await DRIOOrchestrator().run_investigation(
            None,
            case=case,
            evidence_records=[ev],
            actor=SimpleNamespace(id=uuid.uuid4(), role="police"),
            registry_override=registry,
        )

    assert result.validation.approved is True
    assert result.validation.status == "APPROVED"
    assert len(result.report.verified_findings) >= 1
    assert "transaction_agent" in result.report.agents_activated
    assert "evidence_agent" in result.report.agents_activated
    assert "threat_agent" in result.report.agents_activated
    assert result.report.overall_decision in ("SCAM", "SUSPICIOUS")


@pytest.mark.asyncio
async def test_behaviour_runtime_degrades_gracefully_on_readonly_serverless_fs(monkeypatch):
    """
    Regression test for Vercel Serverless `[Errno 30] Read-only file system`:
    BehaviourRuntime / RakshakCoreClient must fall back cleanly to heuristics
    without attempting unguarded writes or raising OSError.
    """
    import errno
    from infrastructure.ai.ml_client import RakshakCoreClient
    from rie.runtimes.behaviour_runtime import RakshakBehaviourRuntime
    from raic.capabilities.behaviour_capability import BehaviourCapability

    def _fail_rofs(*args, **kwargs):
        raise OSError(errno.EROFS, "Read-only file system", "/var/task/models")

    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.setenv("RAKSHAK_OFFLINE", "0")
    monkeypatch.setattr("os.makedirs", _fail_rofs)

    client = RakshakCoreClient(model_version="1.0")
    client.model_dir = "/nonexistent-ro-dir/v1.0"
    assert client.load_model() is False

    monkeypatch.setenv("VERCEL", "1")
    cap = BehaviourCapability(RakshakBehaviourRuntime())
    cap_res = await cap.invoke({
        "text": "Urgent SBI KYC blocked! Install AnyDesk APK and verify OTP within 2 hours.",
        "task_type": "fraud_behaviour_analysis",
    })
    assert any("Impersonation" in b or "Urgency" in b for b in cap_res["behaviors"])
    assert cap_res["confidence"] >= 0.7

