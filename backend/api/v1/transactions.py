import asyncio
import json
import uuid
import logging
import csv
import io
from datetime import datetime, timezone
from typing import List, Optional, Dict, Any

from fastapi import (
    APIRouter, Depends, HTTPException, status, Query, Request, BackgroundTasks,
    WebSocket, WebSocketDisconnect, UploadFile, File
)
from fastapi.responses import StreamingResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc, func, or_
from sqlalchemy.orm import selectinload

from infrastructure.db.session import get_db
from core.config import settings
from core.case_access import can_user_access_case, record_audit_event_safe
from api.deps import (
    get_current_user,
    get_current_user_optional,
    get_current_user_ws,
    OFFICIAL_INSTITUTIONAL_ROLES,
)
from domain.models.user import User
from domain.models.case import Case, CaseStatus, CasePriority
from domain.models.transaction import (
    Transaction,
    TransactionFeature,
    TransactionScore,
    TransactionDecision,
    DeviceProfile,
    BeneficiaryProfile,
    TransactionFeedback,
    TransactionStatus,
    FrictionAction,
    RiskBand,
    FeedbackDecision
)
from transaction.schemas import (
    TransactionCreate,
    TransactionRead,
    RiskScoreResponse,
    ExplanationResponse,
    ReviewRequest,
    RiskFeedItem
)
from domain.agents.transaction_agent import TransactionAgent
from infrastructure.graph.neo4j_client import IntelligenceGraph
from transaction.stream_manager import stream_manager

logger = logging.getLogger(__name__)

router = APIRouter()


def _is_valid_uuid(val: str) -> bool:
    try:
        uuid.UUID(str(val))
        return True
    except (ValueError, AttributeError):
        return False

BANKING_DESK_ROLES = {"admin", "banker", "bank_employee"}


def _require_banking_or_admin_user(user: User) -> User:
    """Enforce bank switch / admin authorization for bulk financial operations."""
    if not user or user.role not in BANKING_DESK_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Bank officer or platform admin authorization required for bank switch telemetry.",
        )
    return user


def _require_institutional_user(user: User) -> User:
    """Enforce institutional role (admin, police, cyber_cell, banker, bank_employee)."""
    if not user or user.role not in OFFICIAL_INSTITUTIONAL_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Institutional authorization required to access financial risk intelligence.",
        )
    return user


async def _find_linked_cases_for_txn(db: AsyncSession, txn: Transaction) -> List[Case]:
    """Resolves Case records linked to a transaction via escalation metadata or narrative reference."""
    linked_cases: List[Case] = []
    seen_ids = set()

    esc_case_num = (txn.raw_metadata or {}).get("escalated_case_number") if isinstance(txn.raw_metadata, dict) else None
    if esc_case_num:
        res = await db.execute(select(Case).where(Case.case_number == esc_case_num))
        c = res.scalar_one_or_none()
        if c:
            linked_cases.append(c)
            seen_ids.add(c.id)

    if txn.transaction_id:
        res2 = await db.execute(
            select(Case).where(Case.scam_text.contains(txn.transaction_id, autoescape=True)).limit(10)
        )
        for c in res2.scalars().all():
            if c.id not in seen_ids:
                linked_cases.append(c)
                seen_ids.add(c.id)

    return linked_cases


async def _verify_transaction_access(
    db: AsyncSession,
    txn: Transaction,
    user: User,
    *,
    allow_citizen_owner: bool = False,
) -> None:
    """
    Scoped authorization for single-transaction investigation/review/escalation:
    - `admin`, `banker`, `bank_employee`: authorized (bank fraud desk / oversight).
    - `police`, `cyber_cell`: authorized ONLY when transaction links to a Case the officer
      is permitted to access (assigned or unassigned intake; never another officer's case or unlinked bank data).
    - `citizen`: allowed read-only access strictly to own account transactions when `allow_citizen_owner=True`.
    """
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.")

    if user.role in BANKING_DESK_ROLES:
        return

    if user.role in ("police", "cyber_cell"):
        linked_cases = await _find_linked_cases_for_txn(db, txn)
        if not linked_cases:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access Denied: Law enforcement access requires an escalated or linked cybercrime case.",
            )
        for linked_case in linked_cases:
            allowed, _ = can_user_access_case(linked_case, user, allow_unassigned_intake=True)
            if allowed:
                return
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access Denied: Linked case is assigned to another investigator.",
        )

    if allow_citizen_owner:
        is_owner = (
            str(user.id) == str(txn.account_id)
            or (getattr(user, "phone", None) and user.phone == str(txn.account_id))
            or (getattr(user, "email", None) and user.email == str(txn.account_id))
        )
        if is_owner:
            return

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Access denied: You do not have permission to access this transaction record.",
    )


async def _verify_account_network_access(db: AsyncSession, account_id: str, user: User) -> None:
    if user.role in BANKING_DESK_ROLES:
        return
    if user.role in ("police", "cyber_cell"):
        clean_acc = (account_id or "").strip()
        if clean_acc:
            res = await db.execute(
                select(Case).where(Case.scam_text.contains(clean_acc, autoescape=True)).limit(10)
            )
            for c in res.scalars().all():
                allowed, _ = can_user_access_case(c, user, allow_unassigned_intake=True)
                if allowed:
                    return
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access Denied: No authorized investigation case references this bank account.",
        )
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Institutional authorization required to query account risk networks.",
    )



async def _get_txn_by_id_or_code(db: AsyncSession, identifier: str) -> Optional[Transaction]:
    """Find transaction by UUID primary key or by transaction_id string."""
    query = (
        select(Transaction)
        .options(
            selectinload(Transaction.score),
            selectinload(Transaction.decision),
            selectinload(Transaction.features),
            selectinload(Transaction.feedbacks)
        )
    )
    if _is_valid_uuid(identifier):
        query = query.where(
            or_(Transaction.id == uuid.UUID(identifier), Transaction.transaction_id == identifier)
        )
    else:
        query = query.where(Transaction.transaction_id == identifier)

    result = await db.execute(query)
    return result.scalar_one_or_none()


def _map_switch_action_code(decision: str) -> Dict[str, str]:
    """
    Maps Digital Rakshak's adaptive friction decision into standard ISO 8583 / NPCI
    authorization response action codes for Core Banking Systems & UPI switches.
    """
    if decision == FrictionAction.APPROVE.value:
        return {
            "action_code": "00",
            "action_status": "APPROVED",
            "action_message": "Transaction authorized successfully."
        }
    elif decision == FrictionAction.APPROVE_AND_MONITOR.value:
        return {
            "action_code": "00",
            "action_status": "APPROVED_MONITORED",
            "action_message": "Authorized with background passive audit logging."
        }
    elif decision == FrictionAction.STEP_UP_VERIFICATION.value:
        return {
            "action_code": "75",
            "action_status": "STEP_UP_REQUIRED",
            "action_message": "Stepped-up authentication required (Biometrics / OTP Challenge)."
        }
    elif decision == FrictionAction.TEMPORARY_HOLD.value:
        return {
            "action_code": "05",
            "action_status": "TEMPORARY_HOLD",
            "action_message": "Do not honor. Suspicious transaction velocity; 15-minute escrow hold placed."
        }
    else:  # HOLD_AND_INVESTIGATE
        return {
            "action_code": "43",
            "action_status": "DECLINED_FRAUD_HOLD",
            "action_message": "Quarantined. Critical fraud signature or coordinated Attack DNA match."
        }


# ----------------------------------------------------------------------
# 1. Ingestion & Real-Time Decisioning
# ----------------------------------------------------------------------
@router.post("/", response_model=Dict[str, Any], status_code=status.HTTP_201_CREATED)
async def ingest_transaction(
    payload: TransactionCreate,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user)
):
    """
    Ingests an incoming transaction, evaluates risk deterministically across
    features, graph patterns, and attack DNA, applies adaptive friction,
    persists records in PostgreSQL, and updates Neo4j.
    """
    _require_banking_or_admin_user(user)
    txn_id_str = payload.transaction_id or f"TXN-{uuid.uuid4().hex[:10].upper()}"
    now = payload.timestamp or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)

    # 1. Load historical transactions for this account (last 50)
    history_query = (
        select(Transaction)
        .where(Transaction.account_id == payload.account_id)
        .order_by(desc(Transaction.timestamp))
        .limit(50)
    )
    history_res = await db.execute(history_query)
    past_txns = history_res.scalars().all()
    account_history = [
        {
            "amount": float(t.amount),
            "timestamp": t.timestamp,
            "beneficiary_id": t.beneficiary_id,
            "device_id": t.device_id,
            "latitude": t.latitude,
            "longitude": t.longitude,
            "channel": t.channel
        }
        for t in past_txns
    ]

    # 2. Fetch DeviceProfile if device_id provided
    device_profile_dict = None
    device_profile = None
    if payload.device_id:
        dev_res = await db.execute(select(DeviceProfile).where(DeviceProfile.device_id == payload.device_id))
        device_profile = dev_res.scalar_one_or_none()
        if device_profile:
            device_profile_dict = {
                "device_id": device_profile.device_id,
                "risk_score": device_profile.risk_score,
                "is_emulator": device_profile.is_emulator,
                "associated_accounts": device_profile.associated_accounts or [],
                "first_seen": device_profile.first_seen,
                "total_transactions": device_profile.total_transactions
            }

    # Merge client threat telemetry if provided in raw_metadata
    if payload.raw_metadata and "device_profile" in payload.raw_metadata:
        if device_profile_dict:
            device_profile_dict.update(payload.raw_metadata["device_profile"])
        else:
            device_profile_dict = dict(payload.raw_metadata["device_profile"])

    # 3. Fetch BeneficiaryProfile
    ben_res = await db.execute(
        select(BeneficiaryProfile).where(BeneficiaryProfile.beneficiary_id == payload.beneficiary_id)
    )
    beneficiary_profile = ben_res.scalar_one_or_none()
    beneficiary_profile_dict = None
    if beneficiary_profile:
        beneficiary_profile_dict = {
            "beneficiary_id": beneficiary_profile.beneficiary_id,
            "risk_score": beneficiary_profile.risk_score,
            "is_flagged": beneficiary_profile.is_flagged,
            "first_received_at": beneficiary_profile.first_received_at,
            "total_transactions": beneficiary_profile.total_transactions,
            "total_received_amount": beneficiary_profile.total_received_amount
        }

    # Merge client beneficiary intelligence if provided in raw_metadata
    if payload.raw_metadata and "beneficiary_profile" in payload.raw_metadata:
        if beneficiary_profile_dict:
            beneficiary_profile_dict.update(payload.raw_metadata["beneficiary_profile"])
        else:
            beneficiary_profile_dict = dict(payload.raw_metadata["beneficiary_profile"])

    # 4. Asynchronously evaluate Neo4j graph fraud rings
    graph_risk = 0.0
    graph_details = None
    try:
        graph = IntelligenceGraph()
        graph_details = await graph.get_transaction_fraud_ring(
            account_id=payload.account_id,
            device_id=payload.device_id,
            beneficiary_id=payload.beneficiary_id
        )
        graph_risk = graph_details.get("graph_risk_score", 0.0)
    except Exception as e:
        logger.warning(f"Neo4j graph evaluation skipped: {e}")

    if payload.raw_metadata and "graph_risk" in payload.raw_metadata:
        graph_risk = float(payload.raw_metadata["graph_risk"])

    # 5. Run TransactionAgent pipeline
    current_txn_dict = {
        "transaction_id": txn_id_str,
        "account_id": payload.account_id,
        "beneficiary_id": payload.beneficiary_id,
        "device_id": payload.device_id,
        "amount": payload.amount,
        "channel": payload.channel,
        "latitude": payload.latitude,
        "longitude": payload.longitude,
        "timestamp": now,
        "city": payload.city,
        "state": payload.state
    }

    agent = TransactionAgent()
    analysis = await agent.analyze_transaction(
        current_txn=current_txn_dict,
        account_history=account_history,
        device_profile=device_profile_dict,
        beneficiary_profile=beneficiary_profile_dict,
        graph_risk_override=graph_risk
    )

    # 6. Map decision to transaction status
    decision_val = analysis["decision"]
    if decision_val == FrictionAction.APPROVE.value:
        txn_status = TransactionStatus.APPROVED.value
    elif decision_val == FrictionAction.APPROVE_AND_MONITOR.value:
        txn_status = TransactionStatus.APPROVED_AND_MONITORED.value
    elif decision_val == FrictionAction.STEP_UP_VERIFICATION.value:
        txn_status = TransactionStatus.STEP_UP_REQUIRED.value
    else:
        txn_status = TransactionStatus.HELD.value

    # 7. Persist Transaction
    new_txn = Transaction(
        transaction_id=txn_id_str,
        account_id=payload.account_id,
        beneficiary_id=payload.beneficiary_id,
        device_id=payload.device_id,
        amount=payload.amount,
        currency=payload.currency,
        transaction_type=payload.transaction_type,
        timestamp=now,
        latitude=payload.latitude,
        longitude=payload.longitude,
        city=payload.city,
        state=payload.state,
        channel=payload.channel,
        status=txn_status,
        raw_metadata={
            "attack_dna": analysis.get("attack_dna"),
            "graph_risk": graph_details,
            "custom_metadata": payload.raw_metadata or {}
        }
    )
    db.add(new_txn)
    await db.flush()

    # 8. Persist Features
    for fname, fval in analysis["features"].items():
        feat = TransactionFeature(
            transaction_id=new_txn.id,
            feature_name=fname,
            feature_value=float(fval),
            computed_at=now
        )
        db.add(feat)

    # 9. Persist Score
    score_rec = TransactionScore(
        transaction_id=new_txn.id,
        risk_score=analysis["risk_score"],
        confidence=analysis["confidence"],
        risk_band=analysis["risk_band"],
        sub_scores=analysis["sub_scores"],
        model_version="v1.0"
    )
    db.add(score_rec)

    # 10. Persist Decision
    decision_rec = TransactionDecision(
        transaction_id=new_txn.id,
        decision=decision_val,
        policy_version="v1.0",
        reason_codes=analysis["reason_codes"],
        explanation_text=analysis["explanation"]
    )
    db.add(decision_rec)

    # 11. Upsert DeviceProfile
    if payload.device_id:
        if device_profile:
            device_profile.last_seen = now
            device_profile.total_transactions += 1
            assoc = set(device_profile.associated_accounts or [])
            assoc.add(payload.account_id)
            device_profile.associated_accounts = list(assoc)
        else:
            new_dev = DeviceProfile(
                device_id=payload.device_id,
                first_seen=now,
                last_seen=now,
                total_transactions=1,
                associated_accounts=[payload.account_id],
                risk_score=0.0
            )
            db.add(new_dev)

    # 12. Upsert BeneficiaryProfile
    if beneficiary_profile:
        beneficiary_profile.last_received_at = now
        beneficiary_profile.total_transactions += 1
        beneficiary_profile.total_received_amount += payload.amount
    else:
        new_ben = BeneficiaryProfile(
            beneficiary_id=payload.beneficiary_id,
            first_received_at=now,
            last_received_at=now,
            total_received_amount=payload.amount,
            total_transactions=1,
            is_flagged=False,
            risk_score=0.0
        )
        db.add(new_ben)

    await db.commit()

    # 13. Asynchronously record into Neo4j graph in background
    async def _bg_graph_record():
        try:
            g = IntelligenceGraph()
            await g.record_transaction_graph(
                account_id=payload.account_id,
                transaction_id=txn_id_str,
                amount=payload.amount,
                beneficiary_id=payload.beneficiary_id,
                device_id=payload.device_id,
                channel=payload.channel,
                timestamp=now
            )
        except Exception as err:
            logger.warning(f"Background Neo4j graph recording failed: {err}")

    background_tasks.add_task(_bg_graph_record)

    # 14. Broadcast real-time transaction event to connected bankers (WebSocket & SSE)
    action_meta = _map_switch_action_code(decision_val)
    stream_payload = {
        "id": str(new_txn.id),
        "transaction_id": txn_id_str,
        "account_id": payload.account_id,
        "beneficiary_id": payload.beneficiary_id,
        "device_id": payload.device_id,
        "amount": float(payload.amount),
        "currency": payload.currency,
        "transaction_type": payload.transaction_type,
        "timestamp": now.isoformat(),
        "status": txn_status,
        "decision": decision_val,
        "action_code": action_meta["action_code"],
        "action_status": action_meta["action_status"],
        "action_message": action_meta["action_message"],
        "risk_score": analysis["risk_score"],
        "risk_band": analysis["risk_band"],
        "confidence": analysis["confidence"],
        "top_reason_code": analysis["reason_codes"][0] if analysis["reason_codes"] else None,
        "reason_codes": analysis["reason_codes"],
        "attack_dna": analysis["attack_dna"]
    }
    background_tasks.add_task(stream_manager.broadcast, "TRANSACTION_INGESTED", stream_payload)

    return {
        "id": str(new_txn.id),
        "transaction_id": txn_id_str,
        "status": txn_status,
        "decision": decision_val,
        "action_code": action_meta["action_code"],
        "action_status": action_meta["action_status"],
        "action_message": action_meta["action_message"],
        "risk_score": analysis["risk_score"],
        "risk_band": analysis["risk_band"],
        "confidence": analysis["confidence"],
        "reason_codes": analysis["reason_codes"],
        "explanation": analysis["explanation"],
        "attack_dna": analysis["attack_dna"],
        "signals": analysis["signals"],
        "sub_scores": analysis["sub_scores"]
    }


# ----------------------------------------------------------------------
# 1B. Bank & Payment Switch In-Line Hook & Bulk Statement Ingestion
# ----------------------------------------------------------------------
@router.post("/switch/authorize", response_model=Dict[str, Any], status_code=status.HTTP_200_OK)
async def switch_authorize(
    payload: TransactionCreate,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user)
):
    """
    Dedicated synchronous In-Line Hook for Bank & Payment Switches (NPCI/UPI/CBS).
    Returns real-time ISO 8583 / NPCI authorization response action codes within microsecond budget.
    Action Codes:
      - '00': APPROVED (Proceed with debit)
      - '75': STEP_UP_REQUIRED (Prompt for 2FA / Biometric Challenge)
      - '05': TEMPORARY_HOLD (Do Not Honor, velocity / rapid hopping throttle)
      - '43': DECLINED_FRAUD_HOLD (Immediate Quarantine, stolen account / attack DNA)
    """
    return await ingest_transaction(payload, background_tasks, db, user)


@router.get("/sample-csv")
async def download_sample_csv():
    """
    Returns a downloadable CSV template with representative transactions
    for bulk statement analysis and stress-testing fraud detection.
    """
    csv_content = (
        "account_id,beneficiary_id,amount,channel,transaction_type,city,state,device_id\n"
        "ACC-9823412,payee_merchant@upi,250.00,UPI,TRANSFER,Bengaluru,Karnataka,DEV-ANDR-8821\n"
        "ACC-9823412,crypto_mule@ybl,195000.00,UPI,TRANSFER,Mewat,Haryana,DEV-EMU-ROOT-991\n"
        "ACC-1102948,utility_bill@okaxis,1450.00,NETBANKING,PAYMENT,Mumbai,Maharashtra,DEV-IOS-2210\n"
        "ACC-5510293,suspicious_ring@ibl,48000.00,IMPS,TRANSFER,Jamtara,Jharkhand,DEV-SPOOF-3102\n"
        "ACC-7718290,trusted_family@okicici,5000.00,UPI,TRANSFER,Delhi,Delhi,DEV-ANDR-1092\n"
    )
    return Response(
        content=csv_content,
        media_type="text/csv",
        headers={
            "Content-Disposition": "attachment; filename=rakshak_sample_transactions.csv"
        }
    )


@router.post("/upload-csv", response_model=Dict[str, Any])
async def upload_transactions_csv(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user)
):
    """
    Bulk statement ingestion: parses CSV of transaction records,
    evaluates each transaction synchronously or in batch, persists records,
    and returns aggregated prevention metrics.
    """
    _require_banking_or_admin_user(user)
    if not file.filename.endswith(".csv"):
        raise HTTPException(status_code=400, detail="Only CSV files (.csv) are supported")

    # 2 MB size cap — prevents 100-row DoS (each row triggers Groq + Neo4j + DB writes)
    MAX_BYTES = 2 * 1024 * 1024
    content_bytes = await file.read(MAX_BYTES + 1)
    if len(content_bytes) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="CSV file too large. Maximum allowed size is 2 MB.")

    try:
        text = content_bytes.decode("utf-8")
    except UnicodeDecodeError:
        text = content_bytes.decode("latin-1")

    reader = csv.DictReader(io.StringIO(text))
    
    total_processed = 0
    total_amount = 0.0
    approved_count = 0
    flagged_count = 0
    quarantined_count = 0
    prevented_loss_amount = 0.0
    processed_items = []

    # Process up to 100 transactions per CSV upload for performance
    for idx, row in enumerate(reader):
        if idx >= 100:
            break
            
        account_id = row.get("account_id") or f"ACC-AUTO-{idx+1}"
        beneficiary_id = row.get("beneficiary_id") or f"BEN-AUTO-{idx+1}"
        try:
            amount = float(row.get("amount", 0.0))
        except (ValueError, TypeError):
            amount = 100.0
        
        channel = row.get("channel") or "UPI"
        tx_type = row.get("transaction_type") or "TRANSFER"
        city = row.get("city") or "Bengaluru"
        state_val = row.get("state") or "Karnataka"
        device_id = row.get("device_id") or None
        
        tx_payload = TransactionCreate(
            account_id=account_id,
            beneficiary_id=beneficiary_id,
            amount=amount,
            channel=channel,
            transaction_type=tx_type,
            city=city,
            state=state_val,
            device_id=device_id
        )
        
        try:
            res = await ingest_transaction(tx_payload, background_tasks, db, user)
            total_processed += 1
            total_amount += amount
            
            dec = res.get("decision", "APPROVE")
            if dec in [FrictionAction.APPROVE.value, FrictionAction.APPROVE_AND_MONITOR.value]:
                approved_count += 1
            elif dec == FrictionAction.STEP_UP_VERIFICATION.value:
                flagged_count += 1
            else:
                quarantined_count += 1
                prevented_loss_amount += amount

            if len(processed_items) < 25:
                processed_items.append({
                    "transaction_id": res.get("transaction_id"),
                    "account_id": account_id,
                    "beneficiary_id": beneficiary_id,
                    "amount": amount,
                    "channel": channel,
                    "decision": dec,
                    "action_code": res.get("action_code"),
                    "action_status": res.get("action_status"),
                    "risk_score": res.get("risk_score"),
                    "risk_band": res.get("risk_band")
                })
        except Exception as e:
            logger.warning(f"Error processing CSV row {idx}: {e}")
            continue

    return {
        "status": "success",
        "filename": file.filename,
        "total_processed": total_processed,
        "total_amount_evaluated": round(total_amount, 2),
        "approved_count": approved_count,
        "flagged_count": flagged_count,
        "quarantined_count": quarantined_count,
        "prevented_loss_amount": round(prevented_loss_amount, 2),
        "processed_sample": processed_items
    }


# ----------------------------------------------------------------------
# 2. Re-analyze / LLM Enrichment On Demand
# ----------------------------------------------------------------------
@router.post("/{id}/analyze", response_model=Dict[str, Any])
async def analyze_transaction_on_demand(
    id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user)
):
    """
    On-demand deep analysis and LLM explanation enrichment for an existing transaction.
    Invokes local Ollama (or Groq) to generate an investigator brief.
    """
    _require_institutional_user(user)
    txn = await _get_txn_by_id_or_code(db, id)
    if not txn:
        raise HTTPException(status_code=404, detail=f"Transaction {id} not found")
    await _verify_transaction_access(db, txn, user, allow_citizen_owner=False)
    await record_audit_event_safe(
        db, actor=user, action="TRANSACTION_AI_ENRICHED", resource_type="transaction", resource_id=txn.transaction_id
    )

    reason_codes = txn.decision.reason_codes if txn.decision else []
    base_explanation = txn.decision.explanation_text if txn.decision else "Standard transaction processing."
    
    # Prevent previously stored API error strings from poisoning the prompt or being re-summarized
    if base_explanation and any(e in base_explanation.lower() for e in ["api error", "404 not found", "automated analysis failed"]):
        base_explanation = "Transaction passed initial telemetry and deterministic security checks."

    current_txn_dict = {
        "amount": float(txn.amount),
        "channel": txn.channel,
        "transaction_id": txn.transaction_id
    }

    enriched_narrative = None
    try:
        agent = TransactionAgent()
        enriched_narrative = await agent.enrich_explanation(
            current_txn=current_txn_dict,
            reason_codes=reason_codes,
            base_explanation=base_explanation
        )

        if enriched_narrative and txn.decision:
            txn.decision.explanation_text = enriched_narrative
            await db.commit()
    except Exception as err:
        logger.warning(f"On-demand narrative enrichment fallback applied: {err}")
        enriched_narrative = base_explanation

    from core.config import settings
    resolved_model = "qwen3.8-27b (Groq Cloud)" if settings.DEFAULT_AI_MODE == "groq" and not settings.FORCE_LOCAL_INFERENCE else "llama3:8b (Local Ollama)"

    return {
        "id": str(txn.id),
        "transaction_id": txn.transaction_id,
        "status": txn.status,
        "decision": txn.decision.decision if txn.decision else "UNKNOWN",
        "risk_score": txn.score.risk_score if txn.score else 0.0,
        "risk_band": txn.score.risk_band if txn.score else "LOW",
        "confidence": txn.score.confidence if txn.score else 0.5,
        "reason_codes": reason_codes,
        "explanation": enriched_narrative or base_explanation,
        "sub_scores": txn.score.sub_scores if txn.score else {},
        "raw_metadata": txn.raw_metadata or {},
        "model_used": resolved_model
    }


# ----------------------------------------------------------------------
# 3. Detailed Risk Breakdown
# ----------------------------------------------------------------------
@router.get("/{id}/risk", response_model=RiskScoreResponse)
async def get_transaction_risk(
    id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user)
):
    """Returns granular risk score, band, confidence, and sub-score metrics."""
    _require_institutional_user(user)
    txn = await _get_txn_by_id_or_code(db, id)
    if not txn or not txn.score:
        raise HTTPException(status_code=404, detail=f"Risk score for transaction {id} not found")
    await _verify_transaction_access(db, txn, user, allow_citizen_owner=False)

    return RiskScoreResponse(
        transaction_id=txn.transaction_id,
        risk_score=float(txn.score.risk_score),
        confidence=float(txn.score.confidence),
        risk_band=txn.score.risk_band,
        sub_scores=txn.score.sub_scores or {},
        model_version=txn.score.model_version
    )


# ----------------------------------------------------------------------
# 4. Explainability Endpoint
# ----------------------------------------------------------------------
@router.get("/{id}/explanation", response_model=ExplanationResponse)
async def get_transaction_explanation(
    id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user)
):
    """Returns deterministic reason codes, narrative brief, Attack DNA and graph signals."""
    _require_institutional_user(user)
    txn = await _get_txn_by_id_or_code(db, id)
    if not txn or not txn.decision:
        raise HTTPException(status_code=404, detail=f"Explanation for transaction {id} not found")
    await _verify_transaction_access(db, txn, user, allow_citizen_owner=False)

    attack_dna = (txn.raw_metadata or {}).get("attack_dna")
    graph_risk = (txn.raw_metadata or {}).get("graph_risk")

    return ExplanationResponse(
        transaction_id=txn.transaction_id,
        risk_score=float(txn.score.risk_score) if txn.score else 0.0,
        confidence=float(txn.score.confidence) if txn.score else 0.5,
        decision=txn.decision.decision,
        reason_codes=txn.decision.reason_codes or [],
        explanation_text=txn.decision.explanation_text or "No detailed explanation recorded.",
        sub_scores=txn.score.sub_scores if txn.score else {},
        attack_dna_match=attack_dna,
        graph_risk=graph_risk
    )


# ----------------------------------------------------------------------
# 5. Human Feedback & Decision Review
# ----------------------------------------------------------------------
@router.post("/{id}/review", response_model=Dict[str, Any])
async def review_transaction(
    id: str,
    payload: ReviewRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user)
):
    """
    Records banker / fraud analyst human review (CONFIRMED_FRAUD, FALSE_POSITIVE,
    LEGITIMATE_ANOMALY). Updates transaction status and propagates feedback to
    beneficiary and device profiles for online learning.
    """
    if user.role not in ["banker", "bank_employee", "admin", "police", "cyber_cell"]:
        raise HTTPException(status_code=403, detail="Unauthorized. Institutional role required to review transactions.")

    txn = await _get_txn_by_id_or_code(db, id)
    if not txn:
        raise HTTPException(status_code=404, detail=f"Transaction {id} not found")
    await _verify_transaction_access(db, txn, user, allow_citizen_owner=False)
    await record_audit_event_safe(
        db, actor=user, action="TRANSACTION_REVIEWED", resource_type="transaction", resource_id=txn.transaction_id
    )

    decision_input = payload.human_decision.strip().upper()
    if decision_input not in [d.value for d in FeedbackDecision]:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid decision '{decision_input}'. Allowed: {[d.value for d in FeedbackDecision]}"
        )

    investigator = payload.investigator_id or user.email or str(user.id)
    ai_risk = float(txn.score.risk_score) if txn.score else 0.5
    ai_decision = txn.decision.decision if txn.decision else "APPROVE"

    feedback = TransactionFeedback(
        transaction_id=txn.id,
        investigator_id=investigator,
        ai_risk_score=ai_risk,
        ai_decision=ai_decision,
        human_decision=decision_input,
        notes=payload.notes,
        created_at=datetime.now(timezone.utc)
    )
    db.add(feedback)

    # Propagate outcome to transaction status and entity profiles
    if decision_input == FeedbackDecision.CONFIRMED_FRAUD.value:
        txn.status = TransactionStatus.REJECTED.value
        # Flag beneficiary
        ben_res = await db.execute(select(BeneficiaryProfile).where(BeneficiaryProfile.beneficiary_id == txn.beneficiary_id))
        ben = ben_res.scalar_one_or_none()
        if ben:
            ben.is_flagged = True
            ben.risk_score = 0.95
        # Escalate device risk
        if txn.device_id:
            dev_res = await db.execute(select(DeviceProfile).where(DeviceProfile.device_id == txn.device_id))
            dev = dev_res.scalar_one_or_none()
            if dev:
                dev.risk_score = max(dev.risk_score, 0.90)

    elif decision_input == FeedbackDecision.FALSE_POSITIVE.value:
        txn.status = TransactionStatus.APPROVED.value
        # Ease beneficiary flag if it was false positive
        ben_res = await db.execute(select(BeneficiaryProfile).where(BeneficiaryProfile.beneficiary_id == txn.beneficiary_id))
        ben = ben_res.scalar_one_or_none()
        if ben and not ben.is_flagged:
            ben.risk_score = max(0.0, ben.risk_score - 0.20)

    elif decision_input == FeedbackDecision.LEGITIMATE_ANOMALY.value:
        txn.status = TransactionStatus.APPROVED.value

    await db.commit()

    # Broadcast review event to all connected monitors
    await stream_manager.broadcast("TRANSACTION_REVIEWED", {
        "transaction_id": txn.transaction_id,
        "human_decision": decision_input,
        "new_status": txn.status,
        "investigator_id": investigator,
        "recorded_at": feedback.created_at.isoformat()
    })

    return {
        "status": "success",
        "transaction_id": txn.transaction_id,
        "human_decision": decision_input,
        "new_status": txn.status,
        "investigator_id": investigator,
        "recorded_at": feedback.created_at.isoformat()
    }


# ----------------------------------------------------------------------
# 5B. 1-Click Police Case Register Escalation
# ----------------------------------------------------------------------
@router.post("/{id}/escalate-to-case", response_model=Dict[str, Any])
async def escalate_transaction_to_case(
    id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user)
):
    """
    1-Click Banker-to-Law-Enforcement Escalation:
    Directly converts a suspicious/quarantined banking transaction into an official
    Law Enforcement Case in the Police Case Register (/workbench/reports) for
    FIR registration, Section 91 CrPC notice dispatch, and immediate account freezing.
    """
    if user.role not in ["banker", "bank_employee", "admin", "police", "cyber_cell"]:
        raise HTTPException(status_code=403, detail="Unauthorized. Institutional role required to escalate transactions.")

    txn = await _get_txn_by_id_or_code(db, id)
    if not txn:
        raise HTTPException(status_code=404, detail=f"Transaction {id} not found")
    await _verify_transaction_access(db, txn, user, allow_citizen_owner=False)

    # Check if this transaction has already been escalated
    existing_case = None
    if txn.raw_metadata and txn.raw_metadata.get("escalated_case_number"):
        existing_case_res = await db.execute(
            select(Case).where(Case.case_number == txn.raw_metadata["escalated_case_number"])
        )
        existing_case = existing_case_res.scalar_one_or_none()

    if not existing_case:
        existing_case_res = await db.execute(
            select(Case).where(Case.scam_text.contains(txn.transaction_id, autoescape=True))
        )
        existing_case = existing_case_res.scalar_one_or_none()

    if existing_case:
        return {
            "status": "already_escalated",
            "message": f"This transaction is already associated with Case {existing_case.case_number}.",
            "case_id": str(existing_case.id),
            "case_number": existing_case.case_number,
            "priority": existing_case.priority.value if hasattr(existing_case.priority, 'value') else str(existing_case.priority),
            "created_at": existing_case.created_at.isoformat() if existing_case.created_at else None
        }

    risk_score_val = float(txn.score.risk_score) if txn.score else 0.85
    case_priority = CasePriority.critical if risk_score_val >= 0.75 else CasePriority.high
    case_num = f"CASE-TXN-{datetime.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"

    scam_desc = (
        f"Bank Switch Escalation: Flagged Transaction {txn.transaction_id}. "
        f"Remitter Account {txn.account_id} transferred INR {float(txn.amount):,.2f} to Beneficiary {txn.beneficiary_id} "
        f"via {txn.channel}. "
        f"Decision: {txn.decision.decision if txn.decision else 'HELD'}. "
        f"Risk Score: {risk_score_val:.2f}. "
        f"Reason: {txn.decision.explanation_text if txn.decision else 'Automated AI switch fraud quarantine'}."
    )

    # Extract structured entities for the case Attack DNA graph
    txn_entities = {
        "PHONE": [],
        "IFSC": [],
        "UPI": [str(txn.beneficiary_id)] if txn.beneficiary_id and "@" in str(txn.beneficiary_id) else [],
        "URLS": [],
        "ACCOUNT": [str(x) for x in [txn.account_id, txn.beneficiary_id] if x and "@" not in str(x)],
        "UTR": [str(txn.transaction_id)] if txn.transaction_id else []
    }

    new_case = Case(
        case_number=case_num,
        submitted_by=user.id if user else None,
        scam_text=scam_desc,
        scam_type_code=f"FIN-TXN-{txn.channel.upper()}" if txn.channel else "FIN-PAY-UPI",
        city=txn.city or "New Delhi",
        state=txn.state or "Delhi",
        latitude=float(txn.latitude) if txn.latitude else None,
        longitude=float(txn.longitude) if txn.longitude else None,
        threat_confidence_score=risk_score_val,
        status=CaseStatus.escalated,
        priority=case_priority,
        estimated_amount=float(txn.amount),
        estimated_loss_inr=float(txn.amount),
        ai_decision={
            "source": "BANK_TRANSACTION_ENGINE",
            "transaction_id": txn.transaction_id,
            "decision": txn.decision.decision if txn.decision else "HELD",
            "risk_score": risk_score_val,
            "confidence": float(txn.score.confidence) if txn.score else 0.9,
            "reason_codes": txn.decision.reason_codes if txn.decision else [],
            "explanation": txn.decision.explanation_text if txn.decision else "Escalated by Bank Fraud Desk.",
            "escalated_at": datetime.now(timezone.utc).isoformat(),
            "entities": txn_entities
        },
        attack_dna=(txn.raw_metadata or {}).get("attack_dna")
    )
    db.add(new_case)

    # Also update transaction metadata to link the case
    if txn.raw_metadata is None:
        txn.raw_metadata = {}
    txn.raw_metadata["escalated_case_number"] = case_num
    txn.raw_metadata["escalated_at"] = datetime.now(timezone.utc).isoformat()

    await db.commit()
    await db.refresh(new_case)

    return {
        "status": "success",
        "message": f"Successfully escalated to Police Case Register as {case_num}.",
        "case_id": str(new_case.id),
        "case_number": new_case.case_number,
        "transaction_id": txn.transaction_id,
        "priority": new_case.priority.value if hasattr(new_case.priority, 'value') else str(new_case.priority),
        "created_at": new_case.created_at.isoformat() if new_case.created_at else None
    }


# ----------------------------------------------------------------------
# 6. Live Risk Feed for Real-Time Monitoring
# ----------------------------------------------------------------------
@router.get("/risk-feed", response_model=Dict[str, Any])
async def get_risk_feed(
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
    risk_band: Optional[str] = Query(None, description="Filter by risk band: LOW, GUARDED, ELEVATED, HIGH, CRITICAL"),
    status: Optional[str] = Query(None, description="Filter by status: PENDING, APPROVED, HELD, REJECTED"),
    account_id: Optional[str] = Query(None, description="Filter by source account"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user)
):
    """
    Paginated real-time monitoring feed for the banker transactions dashboard.
    Returns latest transactions joined with risk score and action decision.
    """
    _require_banking_or_admin_user(user)
    query = (
        select(Transaction)
        .options(
            selectinload(Transaction.score),
            selectinload(Transaction.decision)
        )
        .order_by(desc(Transaction.timestamp))
    )

    if account_id:
        query = query.where(Transaction.account_id == account_id.strip())
    if status:
        query = query.where(Transaction.status == status.strip().upper())
    if risk_band:
        query = query.join(TransactionScore).where(TransactionScore.risk_band == risk_band.strip().upper())

    # Count total
    count_query = select(func.count(Transaction.id))
    if account_id:
        count_query = count_query.where(Transaction.account_id == account_id.strip())
    if status:
        count_query = count_query.where(Transaction.status == status.strip().upper())
    if risk_band:
        count_query = count_query.join(TransactionScore).where(TransactionScore.risk_band == risk_band.strip().upper())

    total_count = (await db.execute(count_query)).scalar() or 0

    paginated_query = query.offset(offset).limit(limit)
    records = (await db.execute(paginated_query)).scalars().all()

    items: List[RiskFeedItem] = []
    for t in records:
        score_val = float(t.score.risk_score) if t.score else 0.0
        conf_val = float(t.score.confidence) if t.score else 0.5
        band_val = t.score.risk_band if t.score else RiskBand.LOW.value
        dec_val = t.decision.decision if t.decision else FrictionAction.APPROVE.value
        top_reason = t.decision.reason_codes[0] if (t.decision and t.decision.reason_codes) else None

        items.append(
            RiskFeedItem(
                id=str(t.id),
                transaction_id=t.transaction_id,
                account_id=t.account_id,
                beneficiary_id=t.beneficiary_id,
                amount=float(t.amount),
                transaction_type=t.transaction_type,
                timestamp=t.timestamp,
                risk_score=score_val,
                confidence=conf_val,
                risk_band=band_val,
                decision=dec_val,
                top_reason_code=top_reason
            )
        )

    return {
        "total": total_count,
        "limit": limit,
        "offset": offset,
        "items": [item.model_dump() for item in items]
    }


# ----------------------------------------------------------------------
# 7. Attack Campaign Waves Aggregator
# ----------------------------------------------------------------------
@router.get("/campaigns", response_model=Dict[str, Any])
async def get_attack_campaigns(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user)
):
    """
    Aggregates recent transactions by coordinated Attack DNA signatures
    to identify emerging fraud waves across the banking network.
    """
    _require_banking_or_admin_user(user)
    # Fetch recent high-risk transactions
    query = (
        select(Transaction)
        .options(
            selectinload(Transaction.score),
            selectinload(Transaction.decision)
        )
        .order_by(desc(Transaction.timestamp))
        .limit(200)
    )
    result = await db.execute(query)
    txns = result.scalars().all()

    campaigns_map: Dict[str, Dict[str, Any]] = {}

    for t in txns:
        dna = (t.raw_metadata or {}).get("attack_dna")
        if dna and dna.get("matched"):
            dna_id = dna.get("dna_id", "UNKNOWN-DNA")
            if dna_id not in campaigns_map:
                campaigns_map[dna_id] = {
                    "dna_id": dna_id,
                    "dna_name": dna.get("dna_name", dna_id),
                    "description": dna.get("description"),
                    "severity": dna.get("severity", 0.8),
                    "transaction_count": 0,
                    "total_amount_at_risk": 0.0,
                    "unique_accounts": set(),
                    "unique_beneficiaries": set(),
                    "first_detected": t.timestamp,
                    "last_detected": t.timestamp,
                    "sample_transactions": []
                }

            camp = campaigns_map[dna_id]
            camp["transaction_count"] += 1
            camp["total_amount_at_risk"] += float(t.amount)
            camp["unique_accounts"].add(t.account_id)
            camp["unique_beneficiaries"].add(t.beneficiary_id)
            if t.timestamp < camp["first_detected"]:
                camp["first_detected"] = t.timestamp
            if t.timestamp > camp["last_detected"]:
                camp["last_detected"] = t.timestamp

            if len(camp["sample_transactions"]) < 5:
                camp["sample_transactions"].append({
                    "transaction_id": t.transaction_id,
                    "account_id": t.account_id,
                    "beneficiary_id": t.beneficiary_id,
                    "amount": float(t.amount),
                    "timestamp": t.timestamp.isoformat()
                })

    formatted_campaigns = []
    for c in campaigns_map.values():
        formatted_campaigns.append({
            "dna_id": c["dna_id"],
            "dna_name": c["dna_name"],
            "description": c["description"],
            "severity": c["severity"],
            "transaction_count": c["transaction_count"],
            "total_amount_at_risk": round(c["total_amount_at_risk"], 2),
            "unique_accounts_count": len(c["unique_accounts"]),
            "unique_beneficiaries_count": len(c["unique_beneficiaries"]),
            "first_detected": c["first_detected"].isoformat(),
            "last_detected": c["last_detected"].isoformat(),
            "sample_transactions": c["sample_transactions"]
        })

    formatted_campaigns.sort(key=lambda x: x["total_amount_at_risk"], reverse=True)

    return {
        "campaign_count": len(formatted_campaigns),
        "campaigns": formatted_campaigns
    }


# ----------------------------------------------------------------------
# 8. Account Risk Network Graph (Cytoscape Visualization)
# ----------------------------------------------------------------------
@router.get("/accounts/{account_id}/risk-network", response_model=Dict[str, Any])
async def get_account_risk_network(
    account_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user)
):
    _require_institutional_user(user)
    await _verify_account_network_access(db, account_id, user)
    await record_audit_event_safe(
        db, actor=user, action="ACCOUNT_RISK_NETWORK_QUERIED", resource_type="account", resource_id=account_id.strip(), commit=True
    )
    """
    Returns 2-hop graph neighborhood for an account formatted for Cytoscape.js,
    visualizing linked transactions, beneficiaries, and shared device networks.
    """
    try:
        graph = IntelligenceGraph()
        network = await graph.get_account_risk_network(account_id=account_id.strip())
        return network
    except Exception as e:
        logger.error(f"Error querying risk network for account {account_id}: {e}")
        return {"nodes": [], "edges": [], "error": str(e)}


# ----------------------------------------------------------------------
# 9a. Server-Sent Events (SSE) Stream — MUST be above /{id} catch-all
# ----------------------------------------------------------------------
@router.get("/stream")
async def sse_transaction_stream(
    request: Request,
    token: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db)
):
    auth_header = request.headers.get("Authorization")
    raw_token = token
    if not raw_token and auth_header and auth_header.startswith("Bearer "):
        raw_token = auth_header[7:].strip()
    if not raw_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication token required for live stream")
    user = await get_current_user_ws(raw_token, db)
    _require_banking_or_admin_user(user)
    """
    Server-Sent Events (SSE) HTTP endpoint for clients that cannot use WebSockets.
    Streams transaction events as 'text/event-stream'.
    NOTE: Registered here (above /{id}) to avoid being caught by the dynamic route.
    """
    queue = await stream_manager.connect_sse()

    async def event_generator():
        try:
            yield ": connected\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    message = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield message
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            await stream_manager.disconnect_sse(queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no"
        }
    )


# ----------------------------------------------------------------------
# 9b. Complete Transaction Detail (Forensic Cockpit)
# ----------------------------------------------------------------------
@router.get("/{id}", response_model=Dict[str, Any])
async def get_transaction_detail(
    id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user)
):
    """
    Returns full transaction record joined with risk score, friction decision,
    feature vector, historical feedback, and metadata for the forensic cockpit.
    """
    txn = await _get_txn_by_id_or_code(db, id)
    if not txn:
        raise HTTPException(status_code=404, detail=f"Transaction {id} not found")
    await _verify_transaction_access(db, txn, user, allow_citizen_owner=True)

    features_dict = {f.feature_name: float(f.feature_value) for f in (txn.features or [])}
    feedbacks_list = [
        {
            "id": str(fb.id),
            "investigator_id": fb.investigator_id,
            "ai_risk_score": float(fb.ai_risk_score),
            "ai_decision": fb.ai_decision,
            "human_decision": fb.human_decision,
            "notes": fb.notes,
            "created_at": fb.created_at.isoformat() if fb.created_at else None
        }
        for fb in (txn.feedbacks or [])
    ]

    return {
        "id": str(txn.id),
        "transaction_id": txn.transaction_id,
        "account_id": txn.account_id,
        "beneficiary_id": txn.beneficiary_id,
        "device_id": txn.device_id,
        "amount": float(txn.amount),
        "currency": txn.currency,
        "transaction_type": txn.transaction_type,
        "timestamp": txn.timestamp.isoformat() if txn.timestamp else None,
        "status": txn.status,
        "latitude": txn.latitude,
        "longitude": txn.longitude,
        "city": txn.city,
        "state": txn.state,
        "channel": txn.channel,
        "created_at": txn.created_at.isoformat() if txn.created_at else None,
        "risk_score": float(txn.score.risk_score) if txn.score else 0.0,
        "confidence": float(txn.score.confidence) if txn.score else 0.5,
        "risk_band": txn.score.risk_band if txn.score else "LOW",
        "sub_scores": txn.score.sub_scores if txn.score else {},
        "model_version": txn.score.model_version if txn.score else "v1.0",
        "decision": txn.decision.decision if txn.decision else "APPROVE",
        "reason_codes": txn.decision.reason_codes if txn.decision else [],
        "explanation": txn.decision.explanation_text if txn.decision else "Standard transaction processing.",
        "features": features_dict,
        "raw_metadata": txn.raw_metadata or {},
        "feedbacks": feedbacks_list,
        "model_used": "qwen3.8-27b (Groq Cloud)" if settings.DEFAULT_AI_MODE == "groq" and not settings.FORCE_LOCAL_INFERENCE else "llama3:8b (Local Ollama)"
    }


# ----------------------------------------------------------------------
# 10. Real-Time Streaming: WebSockets & Server-Sent Events (SSE)
# ----------------------------------------------------------------------
@router.websocket("/ws")
async def websocket_transaction_stream(
    websocket: WebSocket,
    token: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db)
):
    """
    Bi-directional WebSocket streaming endpoint for real-time transaction
    ingestion and human review status updates.
    """
    try:
        user = await get_current_user_ws(token, db)
        if user.role not in OFFICIAL_INSTITUTIONAL_ROLES:
            await websocket.close(code=4003)
            return
    except Exception:
        await websocket.close(code=4001)
        return
    await stream_manager.connect_ws(websocket)
    try:
        while True:
            raw_msg = await websocket.receive_text()
            try:
                msg_data = json.loads(raw_msg)
                action_type = msg_data.get("type", "").upper()
                if action_type == "PING":
                    await websocket.send_text(json.dumps({
                        "type": "PONG",
                        "timestamp": datetime.now(timezone.utc).isoformat()
                    }))
            except json.JSONDecodeError:
                if raw_msg.strip().upper() == "PING":
                    await websocket.send_text(json.dumps({"type": "PONG"}))
    except WebSocketDisconnect:
        await stream_manager.disconnect_ws(websocket)
    except Exception as e:
        logger.warning(f"WebSocket client error: {e}")
        await stream_manager.disconnect_ws(websocket)
