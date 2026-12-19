from contextlib import closing
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from app.api.firebase_auth import get_current_user, resolve_local_user_id
from app.core.local_database import get_connection

router = APIRouter(tags=["EV Garage & Service Issues"])

ImageKey = Literal["byd-atto-3", "mg-zs-ev", "deepal-s07", "byd-seal"]
IssueCategory = Literal[
    "battery",
    "brakes",
    "tires",
    "charging",
    "wiring",
    "cooling",
    "software",
    "general",
]
IssueStatusUpdate = Literal["open", "resolved", "cancelled"]


class VehicleCreate(BaseModel):
    model_name: str = Field(min_length=2, max_length=100)
    year: int | None = Field(default=None, ge=2010, le=2035)
    plate_number: str | None = Field(default=None, max_length=32)
    battery_soh: int = Field(default=96, ge=1, le=100)
    range_km: int = Field(default=410, ge=1, le=2000)
    location: str = Field(default="Lahore", min_length=2, max_length=100)
    image_key: ImageKey = "byd-atto-3"
    color_hex: str = Field(default="#00c389", pattern=r"^#[0-9a-fA-F]{6}$")


class IssueCreate(BaseModel):
    vehicle_id: int | None = None
    title: str = Field(min_length=3, max_length=120)
    category: IssueCategory = "general"
    description: str = Field(min_length=5, max_length=1000)
    offer_pkr: int | None = Field(default=None, ge=0, le=5000000)
    location: str = Field(default="Lahore", min_length=2, max_length=100)


class IssueStatusRequest(BaseModel):
    status: IssueStatusUpdate


def _serialize_vehicle(row) -> dict:
    soh = int(row["battery_soh"])
    return {
        "id": row["id"],
        "model_name": row["model_name"],
        "year": row["year"],
        "plate_number": row["plate_number"],
        "battery_soh": soh,
        "range_km": int(row["range_km"]),
        "location": row["location"],
        "image_key": row["image_key"],
        "color_hex": row["color_hex"],
        "health_label": "EXCELLENT" if soh >= 93 else "VERY GOOD" if soh >= 85 else "GOOD",
        "created_at": row["created_at"],
    }


def _serialize_issue(row) -> dict:
    return {
        "id": row["id"],
        "vehicle_id": row["vehicle_id"],
        "vehicle_name": row["vehicle_name"],
        "title": row["title"],
        "category": row["category"],
        "description": row["description"],
        "offer_pkr": row["offer_pkr"],
        "location": row["location"],
        "status": row["status"],
        "created_at": row["created_at"],
    }


@router.get("/vehicles")
def list_vehicles(user=Depends(get_current_user)):
    user_id = resolve_local_user_id(user)
    with closing(get_connection()) as connection:
        rows = connection.execute(
            """
            SELECT id, model_name, year, plate_number, battery_soh,
                   range_km, location, image_key, color_hex, created_at
            FROM ev_vehicles
            WHERE user_id = ?
            ORDER BY id ASC
            """,
            (user_id,),
        ).fetchall()
    return [_serialize_vehicle(row) for row in rows]


@router.post("/vehicles", status_code=201)
def create_vehicle(payload: VehicleCreate, user=Depends(get_current_user)):
    user_id = resolve_local_user_id(user)
    plate = payload.plate_number.strip() if payload.plate_number else None
    with closing(get_connection()) as connection:
        with connection:
            cursor = connection.execute(
                """
                INSERT INTO ev_vehicles (
                    user_id, model_name, year, plate_number,
                    battery_soh, range_km, location, image_key, color_hex
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    payload.model_name.strip(),
                    payload.year,
                    plate or None,
                    payload.battery_soh,
                    payload.range_km,
                    payload.location.strip(),
                    payload.image_key,
                    payload.color_hex,
                ),
            )
            vehicle_id = cursor.lastrowid
        row = connection.execute(
            """
            SELECT id, model_name, year, plate_number, battery_soh,
                   range_km, location, image_key, color_hex, created_at
            FROM ev_vehicles
            WHERE id = ? AND user_id = ?
            """,
            (vehicle_id, user_id),
        ).fetchone()
    return _serialize_vehicle(row)


@router.delete("/vehicles/{vehicle_id}", status_code=204)
def delete_vehicle(vehicle_id: int, user=Depends(get_current_user)):
    user_id = resolve_local_user_id(user)
    with closing(get_connection()) as connection:
        with connection:
            cursor = connection.execute(
                "DELETE FROM ev_vehicles WHERE id = ? AND user_id = ?",
                (vehicle_id, user_id),
            )
    if cursor.rowcount == 0:
        raise HTTPException(status_code=404, detail="Vehicle not found")
    return Response(status_code=204)


@router.get("/issues")
def list_issues(user=Depends(get_current_user)):
    user_id = resolve_local_user_id(user)
    with closing(get_connection()) as connection:
        rows = connection.execute(
            """
            SELECT service_issues.id,
                   service_issues.vehicle_id,
                   ev_vehicles.model_name AS vehicle_name,
                   service_issues.title,
                   service_issues.category,
                   service_issues.description,
                   service_issues.offer_pkr,
                   service_issues.location,
                   service_issues.status,
                   service_issues.created_at
            FROM service_issues
            LEFT JOIN ev_vehicles
                ON service_issues.vehicle_id = ev_vehicles.id
            WHERE service_issues.user_id = ?
            ORDER BY service_issues.id DESC
            """,
            (user_id,),
        ).fetchall()
    return [_serialize_issue(row) for row in rows]


@router.post("/issues", status_code=201)
def create_issue(payload: IssueCreate, user=Depends(get_current_user)):
    user_id = resolve_local_user_id(user)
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
                INSERT INTO service_issues (
                    user_id, vehicle_id, title, category,
                    description, offer_pkr, location, status
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 'open')
                """,
                (
                    user_id,
                    payload.vehicle_id,
                    payload.title.strip(),
                    payload.category,
                    payload.description.strip(),
                    payload.offer_pkr,
                    payload.location.strip(),
                ),
            )
            issue_id = cursor.lastrowid

        row = connection.execute(
            """
            SELECT service_issues.id,
                   service_issues.vehicle_id,
                   ev_vehicles.model_name AS vehicle_name,
                   service_issues.title,
                   service_issues.category,
                   service_issues.description,
                   service_issues.offer_pkr,
                   service_issues.location,
                   service_issues.status,
                   service_issues.created_at
            FROM service_issues
            LEFT JOIN ev_vehicles
                ON service_issues.vehicle_id = ev_vehicles.id
            WHERE service_issues.id = ? AND service_issues.user_id = ?
            """,
            (issue_id, user_id),
        ).fetchone()
    return _serialize_issue(row)


@router.patch("/issues/{issue_id}/status")
def update_issue_status(
    issue_id: int,
    payload: IssueStatusRequest,
    user=Depends(get_current_user),
):
    user_id = resolve_local_user_id(user)
    with closing(get_connection()) as connection:
        with connection:
            cursor = connection.execute(
                """
                UPDATE service_issues
                SET status = ?
                WHERE id = ? AND user_id = ?
                """,
                (payload.status, issue_id, user_id),
            )
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Issue not found")
        row = connection.execute(
            """
            SELECT service_issues.id,
                   service_issues.vehicle_id,
                   ev_vehicles.model_name AS vehicle_name,
                   service_issues.title,
                   service_issues.category,
                   service_issues.description,
                   service_issues.offer_pkr,
                   service_issues.location,
                   service_issues.status,
                   service_issues.created_at
            FROM service_issues
            LEFT JOIN ev_vehicles
                ON service_issues.vehicle_id = ev_vehicles.id
            WHERE service_issues.id = ? AND service_issues.user_id = ?
            """,
            (issue_id, user_id),
        ).fetchone()
    return _serialize_issue(row)


@router.delete("/issues/{issue_id}", status_code=204)
def delete_issue(issue_id: int, user=Depends(get_current_user)):
    user_id = resolve_local_user_id(user)
    with closing(get_connection()) as connection:
        with connection:
            cursor = connection.execute(
                "DELETE FROM service_issues WHERE id = ? AND user_id = ?",
                (issue_id, user_id),
            )
    if cursor.rowcount == 0:
        raise HTTPException(status_code=404, detail="Issue not found")
    return Response(status_code=204)
