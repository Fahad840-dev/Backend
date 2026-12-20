
import sqlite3
from contextlib import closing
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core.local_database import get_connection

router = APIRouter(
    prefix="/mechanic-requests",
    tags=["Mechanic Requests"]
)

VALID_STATUSES = {
    "accepted",
    "declined",
    "in_progress",
    "completed"
}


def check_user(user_id: int, required_role: str):
    with closing(get_connection()) as conn:
        user = conn.execute(
            """
            SELECT users.id, profiles.role
            FROM users
            JOIN profiles ON users.id = profiles.user_id
            WHERE users.id = ? AND users.is_active = 1
            """,
            (user_id,)
        ).fetchone()

    if not user or user["role"] != required_role:
        raise HTTPException(
            status_code=403,
            detail=f"Active {required_role} account required"
        )


class CreateRequest(BaseModel):
    owner_id: int
    mechanic_id: int
    vehicle_name: str = Field(min_length=2, max_length=100)
    problem_description: str = Field(min_length=5, max_length=1000)


class DecisionRequest(BaseModel):
    mechanic_id: int
    decision: str


class StatusRequest(BaseModel):
    mechanic_id: int
    status: str


@router.post("/", status_code=201)
def create_request(data: CreateRequest):

    check_user(data.owner_id, "ev_owner")
    check_user(data.mechanic_id, "mechanic")

    with closing(get_connection()) as conn:
        cursor = conn.execute(
            """
            INSERT INTO mechanic_requests
            (owner_id, mechanic_id, vehicle_name,
             problem_description, status)
            VALUES (?, ?, ?, ?, 'pending')
            """,
            (
                data.owner_id,
                data.mechanic_id,
                data.vehicle_name,
                data.problem_description
            )
        )
        conn.commit()

        return {
            "message": "Mechanic request created",
            "request_id": cursor.lastrowid,
            "status": "pending"
        }


@router.get("/mechanic/{mechanic_id}")
def get_mechanic_requests(mechanic_id: int):

    check_user(mechanic_id, "mechanic")

    with closing(get_connection()) as conn:
        rows = conn.execute(
            """
            SELECT r.*, p.full_name AS owner_name
            FROM mechanic_requests r
            JOIN profiles p ON r.owner_id = p.user_id
            WHERE r.mechanic_id = ?
            ORDER BY r.created_at DESC
            """,
            (mechanic_id,)
        ).fetchall()

    return [dict(row) for row in rows]


@router.get("/owner/{owner_id}")
def get_owner_requests(owner_id: int):

    check_user(owner_id, "ev_owner")

    with closing(get_connection()) as conn:
        rows = conn.execute(
            """
            SELECT r.*, p.full_name AS mechanic_name
            FROM mechanic_requests r
            JOIN profiles p ON r.mechanic_id = p.user_id
            WHERE r.owner_id = ?
            ORDER BY r.created_at DESC
            """,
            (owner_id,)
        ).fetchall()

    return [dict(row) for row in rows]


@router.patch("/{request_id}/decision")
def decide_request(request_id: int, data: DecisionRequest):

    if data.decision not in ("accepted", "declined"):
        raise HTTPException(400, "Invalid decision")

    check_user(data.mechanic_id, "mechanic")

    with closing(get_connection()) as conn:
        cursor = conn.execute(
            """
            UPDATE mechanic_requests
            SET status = ?
            WHERE id = ? AND mechanic_id = ?
              AND status = 'pending'
            """,
            (data.decision, request_id, data.mechanic_id)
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
def update_status(request_id: int, data: StatusRequest):

    if data.status not in ("in_progress", "completed"):
        raise HTTPException(400, "Invalid service status")

    check_user(data.mechanic_id, "mechanic")

    with closing(get_connection()) as conn:
        cursor = conn.execute(
            """
            UPDATE mechanic_requests
            SET status = ?
            WHERE id = ? AND mechanic_id = ?
              AND status IN ('accepted', 'in_progress')
            """,
            (data.status, request_id, data.mechanic_id)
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
