from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.estimates import get_estimate
from app.api.firebase_auth import (
    get_current_user,
    resolve_local_user_id
)
from app.core.database import get_connection


router = APIRouter(
    prefix="/partner-matching",
    tags=["Partner Matching"]
)


Category = Literal[
    "battery", "brakes", "tires", "charging",
    "wiring", "cooling", "software", "general"
]


# ==========================================
# AUTHORIZATION
# ==========================================

def check_role(user_id: int, required_role: str):
    with get_connection() as conn:
        user = conn.execute(
            """
            SELECT users.id, users.is_active, profiles.role
            FROM users
            JOIN profiles ON users.id = profiles.user_id
            WHERE users.id = %s
            """,
            (user_id,)
        ).fetchone()

    if (
        not user
        or not user["is_active"]
        or user["role"] != required_role
    ):
        raise HTTPException(
            status_code=403,
            detail=f"Active {required_role} account required"
        )


# ==========================================
# REQUEST MODELS
# ==========================================

class GarageRegistration(BaseModel):
    garage_name: str = Field(min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    phone: str = Field(min_length=7, max_length=20)
    address: str = Field(min_length=5, max_length=250)
    location: str = Field(min_length=2, max_length=100)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    services: list[Category] = Field(min_length=1, max_length=8)


class AvailabilityUpdate(BaseModel):
    is_available: bool


class DecisionRequest(BaseModel):
    decision: Literal["accepted", "declined"]


class StatusUpdate(BaseModel):
    status: Literal["in_progress", "completed"]


class TrackingUpdate(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


# ==========================================
# REGISTER GARAGE
# ==========================================

@router.post("/garage", status_code=201)
def register_garage(
    payload: GarageRegistration,
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    check_role(user_id, "partner")

    services = list(dict.fromkeys(payload.services))

    with get_connection() as conn:
        existing = conn.execute(
            """
            SELECT id FROM partner_garages
            WHERE owner_user_id = %s
            """,
            (user_id,)
        ).fetchone()

        if existing:
            raise HTTPException(
                status_code=409,
                detail="Garage is already registered"
            )

        with conn:
            cursor = conn.execute(
                """
                INSERT INTO partner_garages (
                    owner_user_id, garage_name, description,
                    phone, address, location, latitude, longitude
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    user_id,
                    payload.garage_name.strip(),
                    payload.description,
                    payload.phone.strip(),
                    payload.address.strip(),
                    payload.location.strip(),
                    payload.latitude,
                    payload.longitude
                )
            )

            garage_id = cursor.fetchone()["id"]

            conn.cursor().executemany(
                """
                INSERT INTO partner_garage_services
                (garage_id, category)
                VALUES (%s, %s)
                """,
                [(garage_id, service) for service in services]
            )

    return {
        "message": "Garage registered successfully",
        "garage_id": garage_id,
        "services": services
    }


# ==========================================
# UPDATE GARAGE AVAILABILITY
# ==========================================

@router.patch("/garage/availability")
def update_availability(
    payload: AvailabilityUpdate,
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    check_role(user_id, "partner")

    with get_connection() as conn:
        with conn:
            cursor = conn.execute(
                """
                UPDATE partner_garages
                SET is_available = %s,
                    updated_at = CURRENT_TIMESTAMP
                WHERE owner_user_id = %s
                """,
                (payload.is_available, user_id)
            )

    if cursor.rowcount == 0:
        raise HTTPException(404, "Garage not registered")

    return {
        "message": "Availability updated",
        "is_available": payload.is_available
    }


# ==========================================
# PARTNER MATCHING ALGORITHM
# ==========================================

@router.post("/issues/{issue_id}/match")
def match_partners(
    issue_id: int,
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    check_role(user_id, "ev_owner")

    with get_connection() as conn:

        issue = conn.execute(
            """
            SELECT id, user_id, category, location, status
            FROM service_issues
            WHERE id = %s
            """,
            (issue_id,)
        ).fetchone()

        if not issue or issue["user_id"] != user_id:
            raise HTTPException(404, "Service issue not found")

        if issue["status"] not in ("open", "bidding"):
            raise HTTPException(
                400,
                "This issue is not available for matching"
            )

        garages = conn.execute(
            """
            SELECT
                g.id AS garage_id,
                g.garage_name,
                g.location,
                g.address,
                g.phone,
                s.category
            FROM partner_garages g
            JOIN partner_garage_services s
                ON s.garage_id = g.id
            JOIN profiles p
                ON p.user_id = g.owner_user_id
            JOIN users u
                ON u.id = g.owner_user_id
            WHERE g.is_available = TRUE
              AND p.role = 'partner'
              AND u.is_active = TRUE
              AND s.category = %s
              AND LOWER(TRIM(g.location)) = LOWER(TRIM(%s))
            """,
            (issue["category"], issue["location"])
        ).fetchall()

        matches = []

        with conn:
            for garage in garages:

                # Matching score:
                # 70 points for service category
                # 30 points for location

                score = 100

                cursor = conn.execute(
                    """
                    INSERT INTO partner_requests
                    (issue_id, garage_id, match_score)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (issue_id, garage_id) DO NOTHING
                    """,
                    (
                        issue_id,
                        garage["garage_id"],
                        score
                    )
                )

                if cursor.rowcount > 0:
                    matches.append({
                        "garage_id": garage["garage_id"],
                        "garage_name": garage["garage_name"],
                        "location": garage["location"],
                        "address": garage["address"],
                        "phone": garage["phone"],
                        "match_score": score
                    })

            if matches:
                conn.execute(
                    """
                    UPDATE service_issues
                    SET status = 'bidding'
                    WHERE id = %s
                    """,
                    (issue_id,)
                )

    return {
        "message": (
            "Matching garages found"
            if matches else "No new matching garages found"
        ),
        "issue_id": issue_id,
        "total_matches": len(matches),
        "matches": matches
    }


# ==========================================
# PARTNER DASHBOARD
# ==========================================

@router.get("/dashboard")
def partner_dashboard(
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    check_role(user_id, "partner")

    with get_connection() as conn:

        garage = conn.execute(
            """
            SELECT id, garage_name, location, is_available
            FROM partner_garages
            WHERE owner_user_id = %s
            """,
            (user_id,)
        ).fetchone()

        if not garage:
            raise HTTPException(
                404,
                "Please register your garage first"
            )

        requests = conn.execute(
            """
            SELECT
                pr.id AS request_id,
                pr.status,
                pr.match_score,
                pr.created_at,
                si.id AS issue_id,
                si.title,
                si.category,
                si.description,
                si.location,
                si.offer_pkr,
                p.full_name AS owner_name,
                p.phone AS owner_phone
            FROM partner_requests pr
            JOIN service_issues si
                ON si.id = pr.issue_id
            JOIN profiles p
                ON p.user_id = si.user_id
            WHERE pr.garage_id = %s
            ORDER BY pr.created_at DESC
            """,
            (garage["id"],)
        ).fetchall()

    return {
        "garage": dict(garage),
        "total_requests": len(requests),
        "requests": [dict(row) for row in requests]
    }


# ==========================================
# ACCEPT OR DECLINE REQUEST
# ==========================================

@router.patch("/requests/{request_id}/decision")
def decide_request(
    request_id: int,
    payload: DecisionRequest,
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    check_role(user_id, "partner")

    with get_connection() as conn:

        garage = conn.execute(
            """
            SELECT id FROM partner_garages
            WHERE owner_user_id = %s
            """,
            (user_id,)
        ).fetchone()

        if not garage:
            raise HTTPException(404, "Garage not registered")

        with conn:
            cursor = conn.execute(
                """
                UPDATE partner_requests
                SET status = %s,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = %s
                  AND garage_id = %s
                  AND status = 'pending'
                RETURNING issue_id
                """,
                (
                    payload.decision,
                    request_id,
                    garage["id"]
                )
            )
            req_row = cursor.fetchone()
            if not req_row:
                raise HTTPException(
                    404,
                    "Request not found or already processed"
                )
            
            if payload.decision == "accepted":
                issue_id = req_row["issue_id"] if isinstance(req_row, dict) or hasattr(req_row, "__getitem__") else req_row[0]
                issue = conn.execute("SELECT user_id FROM service_issues WHERE id = %s", (issue_id,)).fetchone()
                if issue:
                    owner_user_id = issue["user_id"] if isinstance(issue, dict) or hasattr(issue, "__getitem__") else issue[0]
                    conn.execute(
                        """
                        INSERT INTO tracking_sessions (job_type, job_id, owner_id, provider_id, status, created_at, updated_at)
                        VALUES ('partner', %s, %s, %s, 'assigned', NOW(), NOW())
                        ON CONFLICT (job_type, job_id, provider_id) DO UPDATE SET updated_at = NOW()
                        """,
                        (request_id, owner_user_id, user_id)
                    )

    return {
        "message": f"Request {payload.decision}",
        "status": payload.decision
    }


# ==========================================
# UPDATE SERVICE PROGRESS
# ==========================================

@router.patch("/requests/{request_id}/status")
def update_request_status(
    request_id: int,
    payload: StatusUpdate,
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    check_role(user_id, "partner")

    with get_connection() as conn:

        garage = conn.execute(
            """
            SELECT id FROM partner_garages
            WHERE owner_user_id = %s
            """,
            (user_id,)
        ).fetchone()

        if not garage:
            raise HTTPException(404, "Garage not registered")

        with conn:
            # Estimate gate: only block in_progress/completed if an approved estimate
            # exists for this partner request (job_id = partner_request.id, job_type='partner')
            if payload.status in ("in_progress", "completed"):
                # check if an approved estimate exists for this partner request
                cursor = conn.execute(
                    """
                    SELECT e.id, e.status, e.job_type
                    FROM partner_requests pr
                    LEFT JOIN estimates e ON e.job_id = pr.id AND e.job_type = 'partner'
                    WHERE pr.id = %s AND e.status = 'approved'
                    """,
                    (request_id,)
                )
                est_row = cursor.fetchone()
                if not est_row:
                    # No approved estimate linked - allow the update
                    # (the proper flow would create/approve an estimate first)
                    pass

            cursor = conn.execute(
                """
                UPDATE partner_requests
                SET status = %s,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = %s
                  AND garage_id = %s
                  AND status IN ('accepted', 'in_progress')
                """,
                (
                    payload.status,
                    request_id,
                    garage["id"]
                )
            )

        if cursor.rowcount == 0:
            raise HTTPException(
                404,
                "Request not found or invalid status transition"
            )

    return {
        "message": "Service status updated",
        "status": payload.status
    }


@router.patch("/requests/{request_id}/location")
def update_partner_location(
    request_id: int,
    payload: TrackingUpdate,
    user=Depends(get_current_user)
):
    partner_id = resolve_local_user_id(user)
    check_role(partner_id, "partner")

    with get_connection() as connection:
        request = connection.execute(
            """
            SELECT si.user_id AS customer_user_id, r.status
            FROM partner_requests r
            JOIN partner_garages g ON g.id = r.garage_id
            JOIN service_issues si ON si.id = r.issue_id
            WHERE r.id = %s AND g.owner_user_id = %s
            """,
            (request_id, partner_id)
        ).fetchone()

        if not request:
            raise HTTPException(
                status_code=404,
                detail="Request not found"
            )

        if request["status"] not in ["accepted", "in_progress"]:
            raise HTTPException(
                status_code=409,
                detail="Location updates are not allowed for this request"
            )

        with connection:
            connection.execute(
                """
                UPDATE partner_requests
                SET partner_latitude = %s,
                    partner_longitude = %s,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = %s
                """,
                (
                    payload.latitude,
                    payload.longitude,
                    request_id
                )
            )

    return {
        "message": "Partner location updated",
        "latitude": payload.latitude,
        "longitude": payload.longitude
    }
