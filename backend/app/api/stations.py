from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from app.core.database import get_connection
from app.api.firebase_auth import get_current_user, resolve_local_user_id
from app.core.roles import require_role

router = APIRouter(prefix="/stations", tags=["stations"])

class StationCreate(BaseModel):
    name: str = Field(..., min_length=2)
    address: str = Field(..., min_length=5)
    city: str = Field(..., min_length=2)
    latitude: float
    longitude: float
    connector_types: list[str] = Field(default_factory=list)
    compatible_models: str | None = None
    operating_hours: str | None = None
    notes: str | None = None

class StationUpdate(BaseModel):
    name: str | None = None
    address: str | None = None
    city: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    connector_types: list[str] | None = None
    compatible_models: str | None = None
    operating_hours: str | None = None
    status: str | None = Field(None, pattern="^(available|busy|maintenance|closed)$")
    notes: str | None = None

@router.get("")
def list_stations(
    city: str | None = None,
    user=Depends(get_current_user)
):
    with get_connection() as conn:
        with conn.cursor() as cursor:
            if city:
                cursor.execute(
                    "SELECT id, operator_user_id, name, address, city, latitude, longitude, connector_types, compatible_models, operating_hours, status, notes FROM charging_stations WHERE city ILIKE %s ORDER BY id DESC",
                    (f"%{city}%",)
                )
            else:
                cursor.execute(
                    "SELECT id, operator_user_id, name, address, city, latitude, longitude, connector_types, compatible_models, operating_hours, status, notes FROM charging_stations ORDER BY id DESC"
                )
            rows = cursor.fetchall()
            return [
                {
                    "id": r["id"] if isinstance(r, dict) else r[0],
                    "operator_user_id": r["operator_user_id"] if isinstance(r, dict) else r[1],
                    "name": r["name"] if isinstance(r, dict) else r[2],
                    "address": r["address"] if isinstance(r, dict) else r[3],
                    "city": r["city"] if isinstance(r, dict) else r[4],
                    "latitude": r["latitude"] if isinstance(r, dict) else r[5],
                    "longitude": r["longitude"] if isinstance(r, dict) else r[6],
                    "connector_types": r["connector_types"] if isinstance(r, dict) else r[7],
                    "compatible_models": r["compatible_models"] if isinstance(r, dict) else r[8],
                    "operating_hours": r["operating_hours"] if isinstance(r, dict) else r[9],
                    "status": r["status"] if isinstance(r, dict) else r[10],
                    "notes": r["notes"] if isinstance(r, dict) else r[11]
                }
                for r in rows
            ]

@router.get("/mine")
def list_my_stations(
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    with get_connection() as conn:
        require_role(conn, user_id, ["station_operator"])
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT id, operator_user_id, name, address, city, latitude, longitude, connector_types, compatible_models, operating_hours, status, notes FROM charging_stations WHERE operator_user_id = %s ORDER BY id DESC",
                (user_id,)
            )
            rows = cursor.fetchall()
            return [
                {
                    "id": r["id"] if isinstance(r, dict) else r[0],
                    "operator_user_id": r["operator_user_id"] if isinstance(r, dict) else r[1],
                    "name": r["name"] if isinstance(r, dict) else r[2],
                    "address": r["address"] if isinstance(r, dict) else r[3],
                    "city": r["city"] if isinstance(r, dict) else r[4],
                    "latitude": r["latitude"] if isinstance(r, dict) else r[5],
                    "longitude": r["longitude"] if isinstance(r, dict) else r[6],
                    "connector_types": r["connector_types"] if isinstance(r, dict) else r[7],
                    "compatible_models": r["compatible_models"] if isinstance(r, dict) else r[8],
                    "operating_hours": r["operating_hours"] if isinstance(r, dict) else r[9],
                    "status": r["status"] if isinstance(r, dict) else r[10],
                    "notes": r["notes"] if isinstance(r, dict) else r[11]
                }
                for r in rows
            ]

@router.post("")
def create_station(
    payload: StationCreate,
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    import json
    with get_connection() as conn:
        require_role(conn, user_id, ["station_operator"])
        with conn.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO charging_stations (operator_user_id, name, address, city, latitude, longitude, connector_types, compatible_models, operating_hours, notes, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, NOW(), NOW())
                RETURNING id
                """,
                (
                    user_id, payload.name, payload.address, payload.city, payload.latitude, payload.longitude,
                    json.dumps(payload.connector_types), payload.compatible_models, payload.operating_hours, payload.notes
                )
            )
            res = cursor.fetchone()
            station_id = res["id"] if isinstance(res, dict) else res[0]
        conn.commit()
    return {"status": "success", "station_id": station_id}

@router.patch("/{id}")
def update_station(
    id: int,
    payload: StationUpdate,
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    import json
    with get_connection() as conn:
        require_role(conn, user_id, ["station_operator"])
        with conn.cursor() as cursor:
            cursor.execute("SELECT operator_user_id FROM charging_stations WHERE id = %s", (id,))
            row = cursor.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Station not found.")
            op_id = row["operator_user_id"] if isinstance(row, dict) else row[0]
            if op_id != user_id:
                raise HTTPException(status_code=403, detail="Not authorized to edit this station.")

            updates = []
            vals = []
            if payload.name is not None:
                updates.append("name = %s")
                vals.append(payload.name)
            if payload.address is not None:
                updates.append("address = %s")
                vals.append(payload.address)
            if payload.city is not None:
                updates.append("city = %s")
                vals.append(payload.city)
            if payload.latitude is not None:
                updates.append("latitude = %s")
                vals.append(payload.latitude)
            if payload.longitude is not None:
                updates.append("longitude = %s")
                vals.append(payload.longitude)
            if payload.connector_types is not None:
                updates.append("connector_types = %s::jsonb")
                vals.append(json.dumps(payload.connector_types))
            if payload.compatible_models is not None:
                updates.append("compatible_models = %s")
                vals.append(payload.compatible_models)
            if payload.operating_hours is not None:
                updates.append("operating_hours = %s")
                vals.append(payload.operating_hours)
            if payload.status is not None:
                updates.append("status = %s")
                vals.append(payload.status)
            if payload.notes is not None:
                updates.append("notes = %s")
                vals.append(payload.notes)

            if not updates:
                return {"status": "success"}

            updates.append("updated_at = NOW()")
            vals.append(id)

            cursor.execute(
                f"UPDATE charging_stations SET {', '.join(updates)} WHERE id = %s",
                tuple(vals)
            )
        conn.commit()
    return {"status": "success"}
