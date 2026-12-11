from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from infrastructure.db.session import get_db
from infrastructure.graph.neo4j_client import IntelligenceGraph
from api.deps import get_current_user
from core.case_access import is_financial_case, record_audit_event_safe
from domain.models.case import Case
from domain.models.user import User
import logging

logger = logging.getLogger(__name__)

router = APIRouter()


async def get_current_official(user: User = Depends(get_current_user)):
    if user.role not in ["admin", "police", "cyber_cell", "banker", "bank_employee"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Official access required")
    return user


async def _resolve_allowed_graph_cases(
    db: AsyncSession,
    user: User,
    requested_case_number: str | None,
) -> list[str] | None:
    """
    Returns None for unrestricted admin oversight (unless `requested_case_number`
    was requested), or an allowlist of accessible case_numbers / IDs for scoped roles.
    """
    if user.role == "admin":
        if not requested_case_number:
            return None
        res = await db.execute(select(Case).where(Case.case_number == requested_case_number))
        case = res.scalar_one_or_none()
        if not case:
            raise HTTPException(status_code=404, detail="Case not found")
        return [case.case_number, str(case.id)]

    if requested_case_number:
        res = await db.execute(select(Case).where(Case.case_number == requested_case_number))
        case = res.scalar_one_or_none()
        if not case:
            raise HTTPException(status_code=404, detail="Case not found")
        from core.case_access import can_user_access_case
        allowed, reason = can_user_access_case(case, user, allow_unassigned_intake=True)
        if not allowed:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=reason)
        return [case.case_number, str(case.id)]

    res = await db.execute(select(Case).order_by(Case.created_at.desc()).limit(500))
    all_cases = res.scalars().all()
    from core.case_access import can_user_access_case
    allowed_ids: list[str] = []
    for c in all_cases:
        if user.role in ("banker", "bank_employee"):
            if is_financial_case(c):
                allowed_ids.extend([c.case_number, str(c.id)])
        else:
            ok, _ = can_user_access_case(c, user, allow_unassigned_intake=True)
            if ok:
                allowed_ids.extend([c.case_number, str(c.id)])
    return allowed_ids


@router.get("/network")
async def get_network(
    case_number: str | None = Query(None, description="Optional case_number filter"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_official),
):
    """
    Returns the CTI graph nodes and links, scoped to the caller's authorized cases.
    """
    allowed_case_refs = await _resolve_allowed_graph_cases(db, user, case_number)
    await record_audit_event_safe(
        db,
        actor=user,
        action="CTI_GRAPH_ACCESSED",
        resource_type="graph",
        resource_id=case_number or ("global" if allowed_case_refs is None else "scoped"),
        metadata_json={"role": user.role, "scoped_case_count": len(allowed_case_refs) if allowed_case_refs is not None else None},
        commit=True,
    )

    if allowed_case_refs is not None and len(allowed_case_refs) == 0:
        return {"nodes": [], "links": []}

    graph = IntelligenceGraph()
    try:
        if allowed_case_refs is None:
            query = """
            MATCH (n)-[r]->(m)
            RETURN 
                elementId(n) AS n_id, labels(n) AS n_labels, properties(n) AS n_props,
                elementId(m) AS m_id, labels(m) AS m_labels, properties(m) AS m_props,
                elementId(r) AS r_id, type(r) AS r_type
            LIMIT 500
            """
            params = {}
        else:
            query = """
            MATCH (n)-[r]->(m)
            WHERE (n:Case AND (n.id IN $allowed_cases OR n.case_number IN $allowed_cases))
               OR (m:Case AND (m.id IN $allowed_cases OR m.case_number IN $allowed_cases))
            RETURN 
                elementId(n) AS n_id, labels(n) AS n_labels, properties(n) AS n_props,
                elementId(m) AS m_id, labels(m) AS m_labels, properties(m) AS m_props,
                elementId(r) AS r_id, type(r) AS r_type
            LIMIT 500
            """
            params = {"allowed_cases": allowed_case_refs}
        nodes = {}
        links = []
        
        async with graph.driver.session() as session:
            result = await session.run(query, **params)
            records = await result.data()
            
            for record in records:
                n_id = record['n_id']
                if n_id not in nodes:
                    n_label = record['n_labels'][0] if record['n_labels'] else "Unknown"
                    n_props = record.get('n_props') or {}
                    n_value = n_props.get('id') or n_props.get('value') or "Unknown"
                    nodes[n_id] = {
                        "id": n_id,
                        "label": n_label,
                        "value": n_value
                    }
                
                m_id = record['m_id']
                if m_id not in nodes:
                    m_label = record['m_labels'][0] if record['m_labels'] else "Unknown"
                    m_props = record.get('m_props') or {}
                    m_value = m_props.get('id') or m_props.get('value') or "Unknown"
                    nodes[m_id] = {
                        "id": m_id,
                        "label": m_label,
                        "value": m_value
                    }
                    
                links.append({
                    "source": n_id,
                    "target": m_id,
                    "type": record['r_type']
                })
                
        return {
            "nodes": list(nodes.values()),
            "links": links
        }
    except Exception as e:
        logger.error(f"Error fetching network: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to fetch Intelligence Graph: {str(e)}")
    finally:
        await graph.close()
