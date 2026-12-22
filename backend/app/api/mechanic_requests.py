from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.firebase_auth import get_current_user, resolve_local_user_id
from app.core.database import get_connection

router = APIRouter(
    prefix="/mechanic-requests",
    tags=["Mechanic Requests"]
)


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
        cursor = conn.execute(
            """
            INSERT INTO mechanic_requests
            (owner_id, mechanic_id, vehicle_name,
             problem_description, status)
            VALUES (%s, %s, %s, %s, 'pending')
            RETURNING id
            """,
            (
                owner_id,
                data.mechanic_id,
                data.vehicle_name.strip(),
                data.problem_description.strip()
            )
        )
        request_id = cursor.fetchone()["id"]
        conn.commit()

        return {
            "message": "Mechanic request created",
            "request_id": request_id,
            "status": "pending"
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
            """,
            (data.decision, request_id, mechanic_id)
        )
        conn.commit()

        if cursor.rowcount == 0:
            raise HTTPException(
                404,
                "Request not found or already processed"
            )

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
