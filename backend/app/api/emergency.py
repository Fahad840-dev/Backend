from contextlib import closing
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from app.api.firebase_auth import get_current_user, resolve_local_user_id
from app.core.local_database import get_connection

router = APIRouter(prefix="/emergency", tags=["Emergency Assistance & GPS"])

EmergencyType = Literal[
    "breakdown",
    "dead_battery",
    "flat_tire",
    "accident",
    "charging_fault",
    "other",
]
EmergencyStatusUpdate = Literal["active", "resolved", "cancelled"]


class EmergencyCreate(BaseModel):
    vehicle_id: int | None = None
    emergency_type: EmergencyType = "breakdown"
    notes: str | None = Field(default=None, max_length=600)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    accuracy_meters: float | None = Field(default=None, ge=0, le=100000)
    contact_phone: str | None = Field(default=None, max_length=25)


class EmergencyLocationUpdate(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    accuracy_meters: float | None = Field(default=None, ge=0, le=100000)


class EmergencyStatusRequest(BaseModel):
    status: EmergencyStatusUpdate


def _serialize_emergency(row) -> dict:
    lat = round(float(row["latitude"]), 6)
    lng = round(float(row["longitude"]), 6)
    return {
        "id": row["id"],
        "vehicle_id": row["vehicle_id"],
        "vehicle_name": row["vehicle_name"],
        "emergency_type": row["emergency_type"],
        "notes": row["notes"],
        "latitude": lat,
        "longitude": lng,
        "accuracy_meters": (
            round(float(row["accuracy_meters"]), 1)
            if row["accuracy_meters"] is not None
            else None
        ),
        "maps_url": f"https://www.google.com/maps?q={lat},{lng}",
        "contact_phone": row["contact_phone"],
        "status": row["status"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _fetch_emergency(connection, request_id: int, user_id: int):
    return connection.execute(
        """
        SELECT emergency_requests.id,
               emergency_requests.vehicle_id,
               ev_vehicles.model_name AS vehicle_name,
               emergency_requests.emergency_type,
               emergency_requests.notes,
               emergency_requests.latitude,
               emergency_requests.longitude,
               emergency_requests.accuracy_meters,
               emergency_requests.contact_phone,
               emergency_requests.status,
               emergency_requests.created_at,
               emergency_requests.updated_at
        FROM emergency_requests
        LEFT JOIN ev_vehicles
            ON emergency_requests.vehicle_id = ev_vehicles.id
        WHERE emergency_requests.id = ?
          AND emergency_requests.user_id = ?
        """,
        (request_id, user_id),
    ).fetchone()


@router.get("")
def list_emergency_requests(user=Depends(get_current_user)):
    user_id = resolve_local_user_id(user)
    with closing(get_connection()) as connection:
        rows = connection.execute(
            """
            SELECT emergency_requests.id,
                   emergency_requests.vehicle_id,
                   ev_vehicles.model_name AS vehicle_name,
                   emergency_requests.emergency_type,
                   emergency_requests.notes,
                   emergency_requests.latitude,
                   emergency_requests.longitude,
                   emergency_requests.accuracy_meters,
                   emergency_requests.contact_phone,
                   emergency_requests.status,
                   emergency_requests.created_at,
                   emergency_requests.updated_at
            FROM emergency_requests
            LEFT JOIN ev_vehicles
                ON emergency_requests.vehicle_id = ev_vehicles.id
            WHERE emergency_requests.user_id = ?
            ORDER BY emergency_requests.id DESC
            """,
            (user_id,),
        ).fetchall()
    return [_serialize_emergency(row) for row in rows]


@router.post("", status_code=201)
def create_emergency_request(
    payload: EmergencyCreate,
    user=Depends(get_current_user),
):
    user_id = resolve_local_user_id(user)
    notes = payload.notes.strip() if payload.notes else None
    phone = payload.contact_phone.strip() if payload.contact_phone else None

    with closing(get_connection()) as connection:
        if payload.vehicle_id is not None:
            owned = connection.execute(
                "SELECT id FROM ev_vehicles WHERE id = ? AND user_id = ?",
                (payload.vehicle_id, user_id),
            ).fetchone()
            if not owned:
                raise HTTPException(
                    status_code=404,
                    detail="Selected vehicle was not found in your garage",
                )

        with connection:
            cursor = connection.execute(
                """
                INSERT INTO emergency_requests (
                    user_id, vehicle_id, emergency_type, notes,
                    latitude, longitude, accuracy_meters, contact_phone, status
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active')
                """,
                (
                    user_id,
                    payload.vehicle_id,
                    payload.emergency_type,
                    notes or None,
                    payload.latitude,
                    payload.longitude,
                    payload.accuracy_meters,
                    phone or None,
                ),
            )
            request_id = cursor.lastrowid

        row = _fetch_emergency(connection, request_id, user_id)
    return _serialize_emergency(row)


@router.patch("/{request_id}/location")
def update_emergency_location(
    request_id: int,
    payload: EmergencyLocationUpdate,
    user=Depends(get_current_user),
):
    user_id = resolve_local_user_id(user)
    with closing(get_connection()) as connection:
        with connection:
            cursor = connection.execute(
                """
                UPDATE emergency_requests
                SET latitude = ?,
                    longitude = ?,
                    accuracy_meters = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ? AND user_id = ? AND status IN ('active', 'dispatched')
                """,
                (
                    payload.latitude,
                    payload.longitude,
                    payload.accuracy_meters,
                    request_id,
                    user_id,
                ),
            )
        if cursor.rowcount == 0:
            raise HTTPException(
                status_code=404,
                detail="Active emergency request not found",
            )
        row = _fetch_emergency(connection, request_id, user_id)
    return _serialize_emergency(row)


@router.patch("/{request_id}/status")
def update_emergency_status(
    request_id: int,
    payload: EmergencyStatusRequest,
    user=Depends(get_current_user),
):
    user_id = resolve_local_user_id(user)
    with closing(get_connection()) as connection:
        with connection:
            cursor = connection.execute(
                """
                UPDATE emergency_requests
                SET status = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ? AND user_id = ?
                """,
                (payload.status, request_id, user_id),
            )
        if cursor.rowcount == 0:
            raise HTTPException(
                status_code=404,
                detail="Emergency request not found",
            )
        row = _fetch_emergency(connection, request_id, user_id)
    return _serialize_emergency(row)


@router.delete("/{request_id}", status_code=204)
def delete_emergency_request(
    request_id: int,
    user=Depends(get_current_user),
):
    user_id = resolve_local_user_id(user)
    with closing(get_connection()) as connection:
        with connection:
            cursor = connection.execute(
                "DELETE FROM emergency_requests WHERE id = ? AND user_id = ?",
                (request_id, user_id),
            )
    if cursor.rowcount == 0:
        raise HTTPException(
            status_code=404,
            detail="Emergency request not found",
        )
    return Response(status_code=204)
