from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.firebase_auth import get_current_user, resolve_local_user_id
from app.api.estimates import get_estimate
from app.core.database import get_connection

router = APIRouter(prefix="/mechanic-requests", tags=["Mechanic Requests"])


def check_user(user_id: int, required_role: str):
    with get_connection() as conn:
        user = conn.execute(
            """
            SELECT users.id, profiles.role
            FROM users
            JOIN profiles ON users.id = profiles.user_id
            WHERE users.id = %s AND users.is_active = TRUE
            """,
            (user_id,)
        ).fetchone()

    if not user or user["role"] != required_role:
        raise HTTPException(
            status_code=403,
            detail=f"Active {required_role} account required"
        )


class CreateRequest(BaseModel):
    owner_id: int | None = None
    mechanic_id: int
    vehicle_id: int | None = None
    category: str = Field(default="general", min_length=1)
    estimate_id: int | None = None
    vehicle_name: str = Field(min_length=2, max_length=100)
    problem_description: str = Field(min_length=5, max_length=1000)


class DecisionRequest(BaseModel):
    mechanic_id: int | None = None
    decision: Literal["accepted", "declined"]


class StatusRequest(BaseModel):
    mechanic_id: int | None = None
    status: Literal["in_progress", "completed"]


@router.get("/mechanics")
def list_mechanics(user=Depends(get_current_user)):
    resolve_local_user_id(user)
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT users.id, profiles.full_name, profiles.phone
            FROM users
            JOIN profiles ON users.id = profiles.user_id
            WHERE profiles.role = 'mechanic'
              AND users.is_active = TRUE
            ORDER BY profiles.full_name ASC, users.id ASC
            """
        ).fetchall()
    return [dict(row) for row in rows]


@router.post("/", status_code=201)
def create_request(data: CreateRequest, user=Depends(get_current_user)):
    owner_id = resolve_local_user_id(user)
    if data.owner_id is not None and data.owner_id != owner_id:
        raise HTTPException(
            status_code=403,
            detail="Cannot create a request on behalf of another owner"
        )

    check_user(owner_id, "ev_owner")
    check_user(data.mechanic_id, "mechanic")

    with get_connection() as conn:
        # Estimate gate: only run when estimate_id is provided
        if data.estimate_id is not None:
            est = get_estimate(data.estimate_id, user)
            if est["estimate_id"] != data.estimate_id:
                raise HTTPException(status_code=404, detail="Estimate not found.")
            if est["status"] != "approved":
                raise HTTPException(status_code=400, detail=f"Estimate must be approved before linking. Current status: '{est['status']}'.")
            # check provider_id matches mechanic
            cursor = conn.execute(
                "SELECT provider_id FROM estimates WHERE id = %s", (data.estimate_id,)
            )
            row = cursor.fetchone()
            prov_id = row["provider_id"] if isinstance(row, dict) else row[0]
            if prov_id != data.mechanic_id:
                raise HTTPException(status_code=403, detail="Estimate provider_id must match mechanic_id.")

        cursor = conn.execute(
            """
            INSERT INTO mechanic_requests
            (owner_id, mechanic_id, vehicle_id, category, estimate_id, vehicle_name,
             problem_description, status)
            VALUES (%s, %s, %s, %s, %s, %s, %s, 'pending')
            RETURNING id
            """,
            (
                owner_id,
                data.mechanic_id,
                data.vehicle_id,
                data.category,
                data.estimate_id,
                data.vehicle_name.strip(),
                data.problem_description.strip()
            )
        )
        request_id = cursor.fetchone()["id"]
        conn.commit()

        # Link job_id back to estimate if provided
        if data.estimate_id is not None:
            conn.execute(
                "UPDATE estimates SET job_id = %s WHERE id = %s",
                (request_id, data.estimate_id)
            )
            conn.commit()

    return {
        "message": "Mechanic request created",
        "request_id": request_id,
        "status": "pending",
        "estimate_id": data.estimate_id
    }


@router.get("/mechanic/{mechanic_id}")
def get_mechanic_requests(mechanic_id: int, user=Depends(get_current_user)):
    current_user_id = resolve_local_user_id(user)
    if mechanic_id != current_user_id:
        raise HTTPException(
            status_code=403,
            detail="Cannot view another mechanic's requests"
        )

    check_user(current_user_id, "mechanic")

    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT r.*, p.full_name AS owner_name
            FROM mechanic_requests r
            JOIN profiles p ON r.owner_id = p.user_id
            WHERE r.mechanic_id = %s
            ORDER BY r.created_at DESC
            """,
            (current_user_id,)
        ).fetchall()

    return [dict(row) for row in rows]


@router.get("/owner/{owner_id}")
def get_owner_requests(owner_id: int, user=Depends(get_current_user)):
    current_user_id = resolve_local_user_id(user)
    if owner_id != current_user_id:
        raise HTTPException(
            status_code=403,
            detail="Cannot view another owner's requests"
        )

    check_user(current_user_id, "ev_owner")

    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT r.*, p.full_name AS mechanic_name
            FROM mechanic_requests r
            JOIN profiles p ON r.mechanic_id = p.user_id
            WHERE r.owner_id = %s
            ORDER BY r.created_at DESC
            """,
            (current_user_id,)
        ).fetchall()

    return [dict(row) for row in rows]


@router.patch("/{request_id}/decision")
def decide_request(
    request_id: int,
    data: DecisionRequest,
    user=Depends(get_current_user)
):
    mechanic_id = resolve_local_user_id(user)
    if data.mechanic_id is not None and data.mechanic_id != mechanic_id:
        raise HTTPException(
            status_code=403,
            detail="Cannot act on behalf of another mechanic"
        )

    check_user(mechanic_id, "mechanic")

    with get_connection() as conn:
        cursor = conn.execute(
            """
            UPDATE mechanic_requests
            SET status = %s,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = %s AND mechanic_id = %s
              AND status = 'pending'
            RETURNING owner_id
            """,
            (data.decision, request_id, mechanic_id)
        )
        row = cursor.fetchone()
        if not row:
            raise HTTPException(
                404,
                "Request not found or already processed"
            )
        owner_id = row["owner_id"] if isinstance(row, dict) or hasattr(row, "__getitem__") else row[0]

        if data.decision == "accepted":
            conn.execute(
                """
                INSERT INTO tracking_sessions (job_type, job_id, owner_id, provider_id, status, created_at, updated_at)
                VALUES ('mechanic', %s, %s, %s, 'assigned', NOW(), NOW())
                ON CONFLICT (job_type, job_id, provider_id) DO UPDATE SET updated_at = NOW()
                """,
                (request_id, owner_id, mechanic_id)
            )
        conn.commit()

    return {
        "message": f"Request {data.decision}",
        "status": data.decision
    }


@router.patch("/{request_id}/status")
def update_status(
    request_id: int,
    data: StatusRequest,
    user=Depends(get_current_user)
):
    mechanic_id = resolve_local_user_id(user)
    if data.mechanic_id is not None and data.mechanic_id != mechanic_id:
        raise HTTPException(
            status_code=403,
            detail="Cannot update status on behalf of another mechanic"
        )

    check_user(mechanic_id, "mechanic")

    with get_connection() as conn:
        # Estimate gate: only require approved estimate when one is linked to this request
        if data.status == "completed":
            cursor_est = conn.execute(
                "SELECT estimate_id FROM mechanic_requests WHERE id = %s", (request_id,)
            )
            row_est = cursor_est.fetchone()
            if row_est and row_est["estimate_id"] is not None:
                # verify estimate is approved
                est = get_estimate(row_est["estimate_id"], user)
                if est["status"] != "approved":
                    raise HTTPException(
                        status_code=400,
                        detail=f"Cannot complete: estimate status is '{est['status']}', must be 'approved'."
                    )
            # No estimate linked or estimate_id is None - allow completion for backward compatibility
        
        cursor = conn.execute(
            """
            UPDATE mechanic_requests
            SET status = %s,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = %s AND mechanic_id = %s
              AND status IN ('accepted', 'in_progress')
            """,
            (data.status, request_id, mechanic_id)
        )
        conn.commit()

        if cursor.rowcount == 0:
            raise HTTPException(
                404,
                "Request not found or invalid status transition"
            )

    return {
        "message": "Service status updated",
        "status": data.status
    }