"""
Admin Proximity-Based Officer Recommendation Service
==================================================
Computes distance, jurisdiction match, active caseload, and specialization score
for active, approved investigators (`police`, `cyber_cell`) relative to a reported
case without mutating `case.assigned_to`. Administrators explicitly confirm the final
dispatch choice via `/cases/{case_number}/assign` or `/admin/cases/{case_id}/assign`.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.v1.police_proximity import haversine_km
from domain.models.case import Case, CaseStatus
from domain.models.official_directory import OfficialLocation
from domain.models.user import User


CITY_COORDINATES: Dict[str, Dict[str, float]] = {
    "mumbai": {"lat": 19.0760, "lng": 72.8777},
    "delhi": {"lat": 28.7041, "lng": 77.1025},
    "new delhi": {"lat": 28.6139, "lng": 77.2090},
    "bengaluru": {"lat": 12.9716, "lng": 77.5946},
    "bangalore": {"lat": 12.9716, "lng": 77.5946},
    "hyderabad": {"lat": 17.3850, "lng": 78.4867},
    "chennai": {"lat": 13.0827, "lng": 80.2707},
    "kolkata": {"lat": 22.5726, "lng": 88.3639},
    "pune": {"lat": 18.5204, "lng": 73.8567},
    "ahmedabad": {"lat": 23.0225, "lng": 72.5714},
    "jaipur": {"lat": 26.9124, "lng": 75.7873},
    "lucknow": {"lat": 26.8467, "lng": 80.9462},
    "chandigarh": {"lat": 30.7333, "lng": 76.7794},
    "kochi": {"lat": 9.9312, "lng": 76.2673},
    "noida": {"lat": 28.5355, "lng": 77.3910},
    "gurugram": {"lat": 28.4595, "lng": 77.0266},
    "gurgaon": {"lat": 28.4595, "lng": 77.0266},
}


def _norm_text(value: Optional[str]) -> str:
    return (value or "").strip().lower()


def _match_station_coords(
    *,
    station_name: Optional[str],
    city: Optional[str],
    state: Optional[str],
    stations: List[OfficialLocation],
) -> Optional[Tuple[float, float]]:
    st_l = _norm_text(station_name)
    city_l = _norm_text(city)
    state_l = _norm_text(state)

    if st_l:
        for s in stations:
            s_name = _norm_text(s.name)
            if st_l in s_name or s_name in st_l:
                return float(s.latitude), float(s.longitude)

    if city_l:
        for s in stations:
            if _norm_text(s.city) == city_l or _norm_text(s.district) == city_l:
                return float(s.latitude), float(s.longitude)
        if city_l in CITY_COORDINATES:
            c = CITY_COORDINATES[city_l]
            return c["lat"], c["lng"]

    if state_l:
        for s in stations:
            if _norm_text(s.state) == state_l:
                return float(s.latitude), float(s.longitude)

    return None


def _resolve_case_anchor(
    case: Case,
    stations: List[OfficialLocation],
) -> Tuple[Optional[float], Optional[float], str]:
    c_lat = getattr(case, "latitude", None)
    c_lng = getattr(case, "longitude", None)
    if c_lat is not None and c_lng is not None:
        return float(c_lat), float(c_lng), "case_gps"

    station_coords = _match_station_coords(
        station_name=None,
        city=getattr(case, "city", None),
        state=getattr(case, "state", None),
        stations=stations,
    )
    if station_coords is not None:
        return station_coords[0], station_coords[1], "jurisdiction_city_state"

    return None, None, "no_coordinates"


async def recommend_officers_for_case(
    db: AsyncSession,
    *,
    case: Case,
    limit: int = 25,
) -> Dict[str, Any]:
    """
    Ranks active, verified investigators (`police`, `cyber_cell`) by geographic proximity,
    jurisdiction match, open caseload balance, and cyber specialization for Admin selection.
    """
    station_res = await db.execute(
        select(OfficialLocation).where(OfficialLocation.is_active == True)
    )
    stations = list(station_res.scalars().all())

    case_lat, case_lng, anchor_source = _resolve_case_anchor(case, stations)
    case_city_l = _norm_text(getattr(case, "city", None))
    case_state_l = _norm_text(getattr(case, "state", None))
    scam_hint = _norm_text(getattr(case, "scam_type_code", None))

    officers_res = await db.execute(
        select(User)
        .where(
            User.role.in_(["police", "cyber_cell"]),
            User.is_active == True,
            User.is_approved == True,
        )
        .order_by(User.full_name)
    )
    officers = list(officers_res.scalars().all())

    active_statuses = [
        CaseStatus.assigned.value,
        CaseStatus.investigating.value,
        "assigned",
        "investigating",
    ]
    caseload_res = await db.execute(
        select(Case.assigned_to, func.count(Case.id))
        .where(Case.assigned_to.isnot(None), Case.status.in_(active_statuses))
        .group_by(Case.assigned_to)
    )
    caseload_map = {row[0]: int(row[1]) for row in caseload_res.all() if row[0]}

    is_digital_specialist_case = any(
        k in scam_hint for k in ("upi", "phish", "mule", "cyber", "fin", "apk", "arrest", "fraud")
    )

    candidates: List[Dict[str, Any]] = []
    for off in officers:
        clean_name = off.full_name
        if not clean_name:
            handle = off.email.split("@")[0].replace(".", " ").replace("_", " ").title()
            clean_name = f"Officer {handle}"

        off_city_l = _norm_text(getattr(off, "city", None))
        off_state_l = _norm_text(getattr(off, "state", None))
        off_station = getattr(off, "station_name", None) or "Cyber Crime Police Station"
        active_cases = caseload_map.get(off.id, 0)

        off_lat = getattr(off, "latitude", None)
        off_lng = getattr(off, "longitude", None)
        distance_source: Optional[str] = None
        if off_lat is not None and off_lng is not None:
            distance_source = "officer_gps"
        else:
            fallback_coords = _match_station_coords(
                station_name=off_station,
                city=getattr(off, "city", None),
                state=getattr(off, "state", None),
                stations=stations,
            )
            if fallback_coords is not None:
                off_lat, off_lng = fallback_coords
                distance_source = "station_directory"

        distance_km: Optional[float] = None
        if case_lat is not None and case_lng is not None and off_lat is not None and off_lng is not None:
            distance_km = haversine_km(case_lat, case_lng, float(off_lat), float(off_lng))

        same_city = bool(case_city_l and off_city_l and case_city_l == off_city_l)
        same_state = bool(case_state_l and off_state_l and case_state_l == off_state_l)

        score = 0.0
        reasons: List[str] = []

        if distance_km is not None:
            # 0 km -> +60 pts, decays over 300 km radius
            proximity_pts = max(0.0, 60.0 - min(distance_km, 300.0) * 0.2)
            score += proximity_pts
            reasons.append(f"{distance_km:.1f} km away")

        if same_city:
            score += 25.0
            reasons.append(f"Same city ({off.city or case.city})")
        elif same_state:
            score += 12.0
            reasons.append(f"Same state ({off.state or case.state})")

        # Workload balance bonus (fewer active cases -> higher score)
        workload_pts = max(0.0, 20.0 - active_cases * 3.0)
        score += workload_pts
        reasons.append(
            "0 active cases (available)" if active_cases == 0 else f"{active_cases} active case(s)"
        )

        if off.role == "cyber_cell" and is_digital_specialist_case:
            score += 5.0
            reasons.append("Cyber Cell specialist")

        if distance_km is not None and distance_km <= 50.0:
            match_tier = "NEAREST_PROXIMITY"
        elif same_city:
            match_tier = "SAME_CITY"
        elif same_state:
            match_tier = "SAME_STATE"
        elif distance_km is not None:
            match_tier = "REGIONAL_DISTANCE"
        else:
            match_tier = "WORKLOAD_FALLBACK"

        candidates.append(
            {
                "id": str(off.id),
                "name": clean_name,
                "email": off.email,
                "role": off.role,
                "station": off_station,
                "badge_number": off.badge_number or "N/A",
                "designation": off.designation or "Investigating Officer",
                "phone": off.station_phone_number,
                "city": off.city,
                "state": off.state,
                "active_cases": active_cases,
                "distance_km": distance_km,
                "distance_source": distance_source,
                "match_tier": match_tier,
                "score": round(score, 2),
                "recommendation_reason": " · ".join(reasons),
                "recommended": False,
            }
        )

    candidates.sort(
        key=lambda c: (
            -c["score"],
            c["distance_km"] if c["distance_km"] is not None else 999999.0,
            c["active_cases"],
            c["name"].lower(),
        )
    )

    if limit > 0:
        candidates = candidates[:limit]

    # Mark top 3 candidates as recommended (prioritizing proximity/jurisdiction when available)
    top_count = min(3, len(candidates))
    for i in range(top_count):
        candidates[i]["recommended"] = True

    return {
        "case_number": case.case_number,
        "case_id": str(case.id),
        "case_location": {
            "city": getattr(case, "city", None),
            "state": getattr(case, "state", None),
            "latitude": case_lat,
            "longitude": case_lng,
            "anchor_source": anchor_source,
        },
        "total_candidates": len(candidates),
        "recommendations": candidates,
    }
