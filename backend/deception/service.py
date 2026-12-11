"""
DR-DAE Orchestration Service & Guardian/Threat-Intel Integration
================================================================
Coordinates DeceptionGateway decisions, decoy resource provisioning, isolated
environment resets, canary misuse detection, DeceptionIncident persistence,
and validated ThreatIndicator correlation.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.case_access import record_audit_event_safe
from deception.analysis_swarm import DeceptionAnalysisSwarm
from deception.collector import InteractionCollector
from deception.isolation import (
    CANARY_TOKEN_PREFIX,
    DeceptionIsolationViolation,
    assert_isolated_boundary_policy,
    build_synthetic_canary_document,
    build_synthetic_case_records,
    generate_canary_token,
)
from domain.models.deception import (
    DeceptionEnvironment,
    DeceptionIncident,
    DeceptionInteraction,
    DeceptionResource,
    ThreatIndicator,
)
from domain.models.registry import PlatformOutboxEvent


class DeceptionService:
    """High-level coordinator for DR-DAE environments, decoys, incidents, and indicators."""

    DEFAULT_ENV_KEY = "DECOY-PRIM-01"

    @classmethod
    async def ensure_default_environment(cls, db: AsyncSession) -> DeceptionEnvironment:
        env = (
            await db.execute(
                select(DeceptionEnvironment).where(DeceptionEnvironment.env_key == cls.DEFAULT_ENV_KEY)
            )
        ).scalar_one_or_none()
        if env is not None:
            assert_isolated_boundary_policy(
                boundary_mode=env.boundary_mode,
                outbound_policy=env.outbound_network_policy,
            )
            return env

        seed = secrets.token_hex(16)
        env = DeceptionEnvironment(
            id=uuid.uuid4(),
            env_key=cls.DEFAULT_ENV_KEY,
            name="Primary Isolated Honeynet Boundary",
            status="ACTIVE",
            boundary_mode="ISOLATED_SYNTHETIC",
            outbound_network_policy="DENY_BY_DEFAULT",
            synthetic_seed=seed,
            max_requests_per_minute=30,
            last_reset_at=datetime.now(timezone.utc),
            config_metadata={"synthetic_only": True, "egress_allowed": False},
        )
        db.add(env)
        await db.flush()

        # Provision 3 controlled decoy resources using pure synthetic payloads
        _, auth_hash, auth_prefix = generate_canary_token()
        _, case_hash, case_prefix = generate_canary_token()
        doc_payload = build_synthetic_canary_document(seed)

        db.add(DeceptionResource(
            id=uuid.uuid4(),
            environment_id=env.id,
            resource_key="decoy-auth-gateway",
            resource_type="DECOY_AUTH_SERVICE",
            route_or_identifier="/v1/decoy/auth/login",
            canary_token_hash=auth_hash,
            canary_token_prefix=auth_prefix,
            synthetic_payload={"realm": "sandbox-portal.invalid", "auth_scheme": "synthetic-canary"},
            is_active=True,
        ))
        db.add(DeceptionResource(
            id=uuid.uuid4(),
            environment_id=env.id,
            resource_key="decoy-synthetic-cases-api",
            resource_type="SYNTHETIC_CASE_RECORD",
            route_or_identifier="/v1/decoy/api/cases",
            canary_token_hash=case_hash,
            canary_token_prefix=case_prefix,
            synthetic_payload={"records": build_synthetic_case_records(seed)},
            is_active=True,
        ))
        db.add(DeceptionResource(
            id=uuid.uuid4(),
            environment_id=env.id,
            resource_key="decoy-canary-manifest",
            resource_type="CANARY_DOCUMENT",
            route_or_identifier="/v1/decoy/api/evidence/export",
            canary_token_hash=doc_payload["canary_token_hash"],
            canary_token_prefix=doc_payload["canary_token_prefix"],
            synthetic_payload={
                "document_title": doc_payload["document_title"],
                "synthetic_reference_id": doc_payload["synthetic_reference_id"],
                "warning_marker": doc_payload["warning_marker"],
            },
            is_active=True,
        ))
        await db.flush()
        return env

    @classmethod
    async def create_canary_resource(
        cls,
        db: AsyncSession,
        *,
        env_key: str,
        resource_key: str,
        resource_type: str,
        route_or_identifier: str,
        actor: Any = None,
    ) -> Dict[str, Any]:
        env = (
            await db.execute(select(DeceptionEnvironment).where(DeceptionEnvironment.env_key == env_key))
        ).scalar_one_or_none()
        if env is None:
            env = await cls.ensure_default_environment(db)

        assert_isolated_boundary_policy(
            boundary_mode=env.boundary_mode,
            outbound_policy=env.outbound_network_policy,
        )
        raw_token, digest, prefix = generate_canary_token()
        resource = DeceptionResource(
            id=uuid.uuid4(),
            environment_id=env.id,
            resource_key=resource_key,
            resource_type=resource_type,
            route_or_identifier=route_or_identifier,
            canary_token_hash=digest,
            canary_token_prefix=prefix,
            synthetic_payload={
                "synthetic_tag": env.synthetic_seed[:8],
                "non_production": True,
                "records": build_synthetic_case_records(env.synthetic_seed),
            },
            is_active=True,
        )
        db.add(resource)
        await db.flush()

        await record_audit_event_safe(
            db,
            actor=actor,
            action="DRDAE_CANARY_RESOURCE_CREATED",
            resource_type="DECEPTION_RESOURCE",
            resource_id=resource.id,
            metadata_json={"env_key": env.env_key, "resource_key": resource_key, "type": resource_type},
            commit=False,
        )
        await db.commit()

        return {
            "resource_id": str(resource.id),
            "resource_key": resource.resource_key,
            "resource_type": resource.resource_type,
            "canary_token": raw_token,  # Returned once on creation; stored hashed only
            "canary_token_prefix": prefix,
        }

    @classmethod
    async def reset_environment(
        cls,
        db: AsyncSession,
        *,
        env_key: str,
        actor: Any = None,
    ) -> DeceptionEnvironment:
        env = (
            await db.execute(select(DeceptionEnvironment).where(DeceptionEnvironment.env_key == env_key))
        ).scalar_one_or_none()
        if env is None:
            raise ValueError(f"Deception environment '{env_key}' not found.")

        new_seed = secrets.token_hex(16)
        env.synthetic_seed = new_seed
        env.status = "ACTIVE"
        env.boundary_mode = "ISOLATED_SYNTHETIC"
        env.outbound_network_policy = "DENY_BY_DEFAULT"
        env.last_reset_at = datetime.now(timezone.utc)

        # Rotate existing canary hashes and regenerate synthetic payloads cleanly
        resources = (
            await db.execute(select(DeceptionResource).where(DeceptionResource.environment_id == env.id))
        ).scalars().all()
        for res in resources:
            _, digest, prefix = generate_canary_token()
            res.canary_token_hash = digest
            res.canary_token_prefix = prefix
            res.synthetic_payload = {
                "synthetic_tag": new_seed[:8],
                "records": build_synthetic_case_records(new_seed),
            }

        await record_audit_event_safe(
            db,
            actor=actor,
            action="DRDAE_ENVIRONMENT_RESET",
            resource_type="DECEPTION_ENVIRONMENT",
            resource_id=env.id,
            metadata_json={"env_key": env.env_key, "rotated_resources": len(resources)},
            commit=False,
        )
        await db.commit()
        return env

    @classmethod
    async def detect_canary_match(
        cls,
        db: AsyncSession,
        *,
        candidate_tokens: Sequence[str],
    ) -> Optional[DeceptionResource]:
        """Detects if any candidate string matches an active canary token digest."""
        hashes = [
            hashlib.sha256(str(tok).strip().encode("utf-8")).hexdigest()
            for tok in candidate_tokens
            if tok and str(tok).strip().startswith(CANARY_TOKEN_PREFIX)
        ]
        if not hashes:
            return None
        return (
            await db.execute(
                select(DeceptionResource).where(
                    DeceptionResource.canary_token_hash.in_(hashes),
                    DeceptionResource.is_active == True,
                )
            )
        ).scalar_one_or_none()

    @classmethod
    async def process_decoy_interaction(
        cls,
        db: AsyncSession,
        *,
        route_path: str,
        http_method: str,
        attempted_resource: str,
        raw_payload: bytes,
        client_ip: Optional[str] = None,
        user_agent: Optional[str] = None,
        session_identifier: Optional[str] = None,
        candidate_tokens: Sequence[str] = (),
        request_metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Full DR-DAE Gateway -> Collector -> Analysis Swarm -> Incident/IOC defensive pipeline.
        Strictly guarantees zero access to real DB cases/evidence/users and zero retaliation.
        """
        env = await cls.ensure_default_environment(db)
        assert_isolated_boundary_policy(
            boundary_mode=env.boundary_mode,
            outbound_policy=env.outbound_network_policy,
        )

        # Match specific decoy resource or canary token hit
        matched_canary = await cls.detect_canary_match(db, candidate_tokens=candidate_tokens)
        resource = matched_canary
        if resource is None:
            resource = (
                await db.execute(
                    select(DeceptionResource).where(
                        DeceptionResource.environment_id == env.id,
                        DeceptionResource.route_or_identifier == route_path,
                    )
                )
            ).scalar_one_or_none()

        sess_id = session_identifier or f"decoy-sess-{hashlib.sha256((client_ip or 'anon').encode()).hexdigest()[:12]}"
        rate_ok, req_cnt = await InteractionCollector.check_and_increment_rate_limit(
            env_key=env.env_key,
            session_id=sess_id,
            limit_per_minute=int(env.max_requests_per_minute or 30),
        )

        interaction = await InteractionCollector.record_interaction(
            db,
            environment=env,
            resource=resource,
            session_identifier=sess_id,
            http_method=http_method,
            endpoint_path=route_path,
            attempted_resource=attempted_resource,
            raw_payload=raw_payload,
            client_ip=client_ip,
            user_agent=user_agent,
            request_metadata=request_metadata,
            canary_triggered=matched_canary is not None,
        )

        # Retrieve session interaction sequence for behavioral correlation
        history = (
            await db.execute(
                select(DeceptionInteraction)
                .where(
                    DeceptionInteraction.environment_id == env.id,
                    DeceptionInteraction.session_identifier == sess_id,
                )
                .order_by(desc(DeceptionInteraction.observed_at))
                .limit(20)
            )
        ).scalars().all()

        raw_text = (raw_payload or b"")[:4096].decode("utf-8", errors="ignore")
        analysis = DeceptionAnalysisSwarm().analyze(
            interaction=interaction,
            session_history=history,
            raw_payload_text=raw_text,
            rate_exceeded=not rate_ok,
        )

        # Create or correlate DeceptionIncident when multi-step, exploit, auth brute force, or canary triggered
        incident: Optional[DeceptionIncident] = None
        should_open_incident = (
            interaction.canary_triggered
            or analysis.severity in ("MEDIUM", "HIGH", "CRITICAL")
            or not rate_ok
        )
        if should_open_incident:
            incident = (
                await db.execute(
                    select(DeceptionIncident).where(
                        DeceptionIncident.attacker_session_id == sess_id,
                        DeceptionIncident.status.in_(["DETECTED", "ANALYZED"]),
                    )
                )
            ).scalar_one_or_none()

            if incident is None:
                incident = DeceptionIncident(
                    id=uuid.uuid4(),
                    incident_code=f"DAE-{uuid.uuid4().hex[:8].upper()}",
                    environment_id=env.id,
                    primary_interaction_id=interaction.id,
                    threat_category=analysis.threat_category,
                    severity=analysis.severity,
                    status="ANALYZED",
                    attacker_session_id=sess_id,
                    behavior_tags=analysis.behavior_tags,
                    defensive_actions_taken=analysis.defensive_actions,
                    analysis_summary=analysis.summary,
                    confidence_score=analysis.confidence_score,
                    guardian_notified=analysis.notify_guardian,
                )
                db.add(incident)
                await db.flush()
            else:
                incident.severity = analysis.severity if analysis.severity in ("HIGH", "CRITICAL") else incident.severity
                incident.threat_category = analysis.threat_category
                incident.behavior_tags = list(dict.fromkeys(list(incident.behavior_tags or []) + analysis.behavior_tags))
                incident.defensive_actions_taken = list(
                    dict.fromkeys(list(incident.defensive_actions_taken or []) + analysis.defensive_actions)
                )
                incident.analysis_summary = analysis.summary
                incident.confidence_score = max(float(incident.confidence_score or 0.0), analysis.confidence_score)
                incident.guardian_notified = bool(incident.guardian_notified or analysis.notify_guardian)

            for ind in analysis.extracted_indicators:
                existing_ind = (
                    await db.execute(
                        select(ThreatIndicator).where(
                            ThreatIndicator.indicator_type == ind["type"],
                            ThreatIndicator.indicator_value == ind["value"],
                        )
                    )
                ).scalar_one_or_none()
                if existing_ind is not None:
                    existing_ind.hit_count = int(existing_ind.hit_count or 0) + 1
                    existing_ind.last_seen_at = datetime.now(timezone.utc)
                    existing_ind.confidence_score = max(float(existing_ind.confidence_score or 0.0), float(ind["confidence"]))
                else:
                    db.add(ThreatIndicator(
                        id=uuid.uuid4(),
                        incident_id=incident.id,
                        indicator_type=ind["type"],
                        indicator_value=ind["value"],
                        classification="CONFIRMED_HOSTILE_DECOY_HIT" if interaction.canary_triggered else "UNVERIFIED_TELEMETRY",
                        confidence_score=float(ind["confidence"]),
                        is_active_block="BLOCK_SOURCE_INDICATOR" in analysis.defensive_actions,
                        metadata_json={"source_env": env.env_key, "session_id": sess_id},
                    ))

            # Durable transactional outbox event for Threat Intel / Guardian consumption
            db.add(PlatformOutboxEvent(
                id=uuid.uuid4(),
                stream_name="dr:deception:events",
                event_type="deception.incident.detected",
                aggregate_type="DECEPTION_INCIDENT",
                aggregate_id=incident.id,
                payload={
                    "incident_code": incident.incident_code,
                    "threat_category": incident.threat_category,
                    "severity": incident.severity,
                    "env_key": env.env_key,
                    "canary_triggered": interaction.canary_triggered,
                },
                status="PENDING",
            ))

        await db.commit()

        return {
            "interaction_id": str(interaction.id),
            "event_hash": interaction.event_hash,
            "session_identifier": sess_id,
            "sequence_number": interaction.sequence_number,
            "rate_limited": not rate_ok,
            "request_count_1m": req_cnt,
            "canary_triggered": interaction.canary_triggered,
            "incident_id": str(incident.id) if incident else None,
            "incident_code": incident.incident_code if incident else None,
            "severity": analysis.severity,
            "defensive_actions": analysis.defensive_actions,
            "synthetic_payload": resource.synthetic_payload if resource else {"records": build_synthetic_case_records(env.synthetic_seed)},
        }
