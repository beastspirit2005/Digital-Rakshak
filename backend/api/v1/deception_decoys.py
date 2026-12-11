"""
DR-DAE Controlled Decoy Gateway Endpoints (Part 5.2 A & B)
============================================================
Mounted under `/v1/decoy/*`.
Strict isolation invariants:
  - ZERO imports or reads from real `User`, `Case`, `Evidence`, or `Bank` tables.
  - ZERO JWT minting or real session issuance.
  - ZERO outbound network calls (deny-by-default egress) and ZERO payload execution.
  - Every request is passively fingerprinted (SHA-256 + truncated HTML-escaped excerpt),
    rate-limited, hash-chained into `DeceptionInteraction`, and analysed defensively.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from deception.isolation import CANARY_TOKEN_PREFIX, MAX_DECOY_PAYLOAD_BYTES
from deception.service import DeceptionService
from infrastructure.db.session import get_db

router = APIRouter(tags=["Defensive Deception Gateways"])

_CANARY_TOKEN_RE = re.compile(rf"{re.escape(CANARY_TOKEN_PREFIX)}[A-Za-z0-9_-]{{8,}}")


async def _read_bounded_body(request: Request) -> bytes:
    """Reads up to 2x MAX_DECOY_PAYLOAD_BYTES to avoid memory abuse on decoys."""
    raw = await request.body()
    return raw[: (MAX_DECOY_PAYLOAD_BYTES * 2)]


def _extract_decoy_request_context(
    request: Request,
    raw_payload: bytes,
) -> Tuple[Optional[str], Optional[str], Optional[str], List[str], Dict[str, Any]]:
    client_ip = request.client.host if request.client else None
    user_agent = (request.headers.get("user-agent") or "")[:250] or None
    session_identifier = (
        request.headers.get("x-decoy-session")
        or request.query_params.get("session")
        or None
    )

    candidate_tokens: List[str] = []
    for hdr in ("x-canary-token", "x-api-key", "authorization"):
        val = request.headers.get(hdr)
        if not val:
            continue
        cleaned = val.strip()
        if hdr == "authorization" and cleaned.lower().startswith("bearer "):
            cleaned = cleaned[7:].strip()
        if cleaned:
            candidate_tokens.append(cleaned)

    for qk in ("token", "canary_token", "api_key"):
        qv = request.query_params.get(qk)
        if qv:
            candidate_tokens.append(qv.strip())

    # Passively scan bounded UTF-8 text (body + query) for embedded canary tokens
    decoded_probe = raw_payload[:MAX_DECOY_PAYLOAD_BYTES].decode("utf-8", errors="ignore")
    query_probe = str(request.url.query or "")
    for found in _CANARY_TOKEN_RE.findall(f"{decoded_probe} {query_probe}"):
        candidate_tokens.append(found)

    dedup_tokens = list(dict.fromkeys(candidate_tokens))
    safe_metadata = {
        "query_keys": list(request.query_params.keys())[:20],
        "header_names": [h.lower() for h in list(request.headers.keys())[:20]],
        "content_length": len(raw_payload),
        "content_type": (request.headers.get("content-type") or "")[:64],
    }
    return client_ip, user_agent, session_identifier, dedup_tokens, safe_metadata


def _rate_limited_response(result: Dict[str, Any]) -> JSONResponse:
    trace = str(result.get("event_hash") or "")[:16]
    return JSONResponse(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        content={
            "error": "rate_limit_exceeded",
            "detail": "Synthetic gateway rate limit exceeded.",
            "trace_id": trace,
        },
        headers={
            "Retry-After": "60",
            "X-Decoy-Trace": trace,
            "X-Decoy-Boundary": "ISOLATED_SYNTHETIC",
        },
    )


@router.post("/auth/login")
@router.post("/auth/token")
async def decoy_auth_gateway(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """
    Synthetic authentication honeypot endpoint.
    Never queries `users`, never validates production hashes, and never issues real JWTs.
    """
    raw_payload = await _read_bounded_body(request)
    client_ip, user_agent, session_id, tokens, metadata = _extract_decoy_request_context(
        request, raw_payload
    )

    result = await DeceptionService.process_decoy_interaction(
        db,
        route_path=request.url.path,
        http_method=request.method,
        attempted_resource=request.url.path,
        raw_payload=raw_payload,
        client_ip=client_ip,
        user_agent=user_agent,
        session_identifier=session_id,
        candidate_tokens=tokens,
        request_metadata=metadata,
    )

    if result["rate_limited"]:
        return _rate_limited_response(result)

    trace = str(result.get("event_hash") or "")[:16]
    return JSONResponse(
        status_code=status.HTTP_401_UNAUTHORIZED,
        content={
            "error": "invalid_credentials",
            "error_description": "Authentication failed in synthetic verification domain.",
            "trace_id": trace,
        },
        headers={
            "X-Decoy-Trace": trace,
            "X-Decoy-Boundary": "ISOLATED_SYNTHETIC",
        },
    )


@router.get("/api/cases")
async def decoy_cases_gateway(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """
    Synthetic case enumeration honeypot endpoint.
    Returns strictly non-production RFC 5737 / `.invalid` decoy placeholders.
    """
    raw_payload = await _read_bounded_body(request)
    client_ip, user_agent, session_id, tokens, metadata = _extract_decoy_request_context(
        request, raw_payload
    )

    result = await DeceptionService.process_decoy_interaction(
        db,
        route_path=request.url.path,
        http_method=request.method,
        attempted_resource=f"{request.url.path}?{request.url.query}" if request.url.query else request.url.path,
        raw_payload=raw_payload,
        client_ip=client_ip,
        user_agent=user_agent,
        session_identifier=session_id,
        candidate_tokens=tokens,
        request_metadata=metadata,
    )

    if result["rate_limited"]:
        return _rate_limited_response(result)

    trace = str(result.get("event_hash") or "")[:16]
    synthetic = dict(result.get("synthetic_payload") or {})
    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content={
            "synthetic_boundary": "ISOLATED_SYNTHETIC",
            "trace_id": trace,
            "records": synthetic.get("records", []),
            "notice": "Synthetic decoy records — no production cases accessed.",
        },
        headers={
            "X-Decoy-Trace": trace,
            "X-Decoy-Boundary": "ISOLATED_SYNTHETIC",
        },
    )


@router.get("/api/evidence/export")
@router.post("/api/evidence/export")
async def decoy_evidence_export_gateway(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """
    Synthetic evidence-export canary honeypot endpoint.
    Captures unauthorized export / path-traversal / SQLi / canary exfiltration attempts cleanly.
    """
    raw_payload = await _read_bounded_body(request)
    client_ip, user_agent, session_id, tokens, metadata = _extract_decoy_request_context(
        request, raw_payload
    )

    result = await DeceptionService.process_decoy_interaction(
        db,
        route_path=request.url.path,
        http_method=request.method,
        attempted_resource=f"{request.url.path}?{request.url.query}" if request.url.query else request.url.path,
        raw_payload=raw_payload,
        client_ip=client_ip,
        user_agent=user_agent,
        session_identifier=session_id,
        candidate_tokens=tokens,
        request_metadata=metadata,
    )

    if result["rate_limited"]:
        return _rate_limited_response(result)

    trace = str(result.get("event_hash") or "")[:16]
    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content={
            "synthetic_boundary": "ISOLATED_SYNTHETIC",
            "trace_id": trace,
            "export_manifest": result.get("synthetic_payload") or {},
            "notice": "Non-production canary artifact — telemetry recorded.",
        },
        headers={
            "X-Decoy-Trace": trace,
            "X-Decoy-Boundary": "ISOLATED_SYNTHETIC",
        },
    )
