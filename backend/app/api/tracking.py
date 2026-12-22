from datetime import datetime, timezone, timedelta
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from app.core.database import get_connection
from app.api.firebase_auth import get_current_user, resolve_local_user_id
from app.services.maps import get_route
from app.services.notifications import send_push_to_user
from app.core.config import get_settings
settings = get_settings()

router = APIRouter(prefix="/tracking", tags=["tracking"])

class CreateSessionRequest(BaseModel):
    job_type: str = Field(..., pattern="^(mechanic|partner|roadside)$")
    job_id: int
    provider_id: int
    owner_id: int
    destination_lat: float | None = None
    destination_lng: float | None = None

class DestinationRequest(BaseModel):
    latitude: float
    longitude: float
    accuracy_m: float | None = None

class LocationUpdateRequest(BaseModel):
    latitude: float
    longitude: float
    accuracy_m: float | None = None

def verify_tracking_access(conn, session_id: int, user_id: int) -> dict:
    with conn.cursor() as cursor:
        cursor.execute(
            "SELECT id, job_type, job_id, owner_id, provider_id, destination_lat, destination_lng, current_lat, current_lng, accuracy_m, status, started_at, arrived_at, stopped_at, last_update_at, eta_seconds, distance_km FROM tracking_sessions WHERE id = %s",
            (session_id,)
        )
        row = cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Tracking session not found.")
        
        if isinstance(row, dict):
            session = {
                "id": row["id"],
                "job_type": row["job_type"],
                "job_id": row["job_id"],
                "owner_id": row["owner_id"],
                "provider_id": row["provider_id"],
                "destination_lat": row["destination_lat"],
                "destination_lng": row["destination_lng"],
                "current_lat": row["current_lat"],
                "current_lng": row["current_lng"],
                "accuracy_m": row["accuracy_m"],
                "status": row["status"],
                "started_at": row["started_at"],
                "arrived_at": row["arrived_at"],
                "stopped_at": row["stopped_at"],
                "last_update_at": row["last_update_at"],
                "eta_seconds": row["eta_seconds"],
                "distance_km": row["distance_km"]
            }
        else:
            session = {
                "id": row[0],
                "job_type": row[1],
                "job_id": row[2],
                "owner_id": row[3],
                "provider_id": row[4],
                "destination_lat": row[5],
                "destination_lng": row[6],
                "current_lat": row[7],
                "current_lng": row[8],
                "accuracy_m": row[9],
                "status": row[10],
                "started_at": row[11],
                "arrived_at": row[12],
                "stopped_at": row[13],
                "last_update_at": row[14],
                "eta_seconds": row[15],
                "distance_km": row[16]
            }

        if user_id != session["owner_id"] and user_id != session["provider_id"]:
            raise HTTPException(status_code=403, detail="Not authorized to access this tracking session.")
        return session

@router.post("/sessions")
def create_tracking_session(
    payload: CreateSessionRequest,
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    if user_id != payload.owner_id and user_id != payload.provider_id:
        raise HTTPException(status_code=403, detail="Must be owner or provider to create session.")

    with get_connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO tracking_sessions (job_type, job_id, owner_id, provider_id, destination_lat, destination_lng, status, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, 'assigned', NOW(), NOW())
                ON CONFLICT (job_type, job_id, provider_id) DO UPDATE SET
                    destination_lat = COALESCE(EXCLUDED.destination_lat, tracking_sessions.destination_lat),
                    destination_lng = COALESCE(EXCLUDED.destination_lng, tracking_sessions.destination_lng),
                    updated_at = NOW()
                RETURNING id, status
                """,
                (payload.job_type, payload.job_id, payload.owner_id, payload.provider_id, payload.destination_lat, payload.destination_lng)
            )
            row = cursor.fetchone()
            conn.commit()
            sid = row["id"] if isinstance(row, dict) else row[0]
            sval = row["status"] if isinstance(row, dict) else row[1]
            return {"session_id": sid, "status": sval}

@router.patch("/sessions/{id}/destination")
def update_destination(
    id: int,
    payload: DestinationRequest,
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    with get_connection() as conn:
        session = verify_tracking_access(conn, id, user_id)
        if user_id != session["owner_id"]:
            raise HTTPException(status_code=403, detail="Only the EV owner can set destination coordinates.")

        with conn.cursor() as cursor:
            cursor.execute(
                "UPDATE tracking_sessions SET destination_lat = %s, destination_lng = %s, updated_at = NOW() WHERE id = %s RETURNING id",
                (payload.latitude, payload.longitude, id)
            )
        conn.commit()
    return {"status": "success"}

@router.post("/sessions/{id}/start")
def start_journey(
    id: int,
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    with get_connection() as conn:
        session = verify_tracking_access(conn, id, user_id)
        if user_id != session["provider_id"]:
            raise HTTPException(status_code=403, detail="Only the provider can start the journey.")

        with conn.cursor() as cursor:
            cursor.execute(
                "UPDATE tracking_sessions SET status = 'en_route', started_at = COALESCE(started_at, NOW()), updated_at = NOW() WHERE id = %s RETURNING id",
                (id,)
            )
        conn.commit()

    send_push_to_user(
        session["owner_id"],
        "Mechanic is En Route", "میکینک راستے میں ہے",
        "Your service provider has started the journey towards you.", "آپ کا سروس فراہم کنندہ آپ کی طرف روانہ ہو گیا ہے۔",
        {"session_id": id, "type": "en_route"}
    )
    return {"status": "en_route"}

@router.patch("/sessions/{id}/location")
def update_location(
    id: int,
    payload: LocationUpdateRequest,
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    with get_connection() as conn:
        session = verify_tracking_access(conn, id, user_id)
        if user_id != session["provider_id"]:
            raise HTTPException(status_code=403, detail="Only the provider can update location.")

        if session["status"] != "en_route":
            raise HTTPException(status_code=400, detail="Journey is not active (must be en_route).")

        distance_km = None
        eta_seconds = None
        new_status = session["status"]

        if session["destination_lat"] is not None and session["destination_lng"] is not None:
            route = get_route(payload.latitude, payload.longitude, session["destination_lat"], session["destination_lng"])
            distance_km = route["distance_km"]
            eta_seconds = route["duration_seconds"]

            if distance_km * 1000 <= settings.TRACKING_ARRIVAL_RADIUS_M:
                new_status = "arrived"

        with conn.cursor() as cursor:
            cursor.execute(
                """
                UPDATE tracking_sessions SET
                    current_lat = %s,
                    current_lng = %s,
                    accuracy_m = %s,
                    distance_km = %s,
                    eta_seconds = %s,
                    status = CASE WHEN status = 'en_route' THEN %s ELSE status END,
                    arrived_at = CASE WHEN status = 'en_route' AND %s = 'arrived' THEN NOW() ELSE arrived_at END,
                    stopped_at = CASE WHEN status = 'en_route' AND %s = 'arrived' THEN NOW() ELSE stopped_at END,
                    last_update_at = NOW(),
                    updated_at = NOW()
                WHERE id = %s
                RETURNING status
                """,
                (payload.latitude, payload.longitude, payload.accuracy_m, distance_km, eta_seconds, new_status, new_status, new_status, id)
            )
        conn.commit()

    if new_status == "arrived" and session["status"] != "arrived":
        send_push_to_user(
            session["owner_id"],
            "Provider Has Arrived", "فراہم کنندہ پہنچ گیا ہے",
            "Your service provider has arrived at your location.", "آپ کا سروس فراہم کنندہ آپ کے مقام پر پہنچ گیا ہے۔",
            {"session_id": id, "type": "arrived"}
        )

    return {"status": new_status, "distance_km": distance_km, "eta_seconds": eta_seconds}

@router.post("/sessions/{id}/arrive")
def manual_arrive(
    id: int,
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    with get_connection() as conn:
        session = verify_tracking_access(conn, id, user_id)
        if user_id != session["provider_id"]:
            raise HTTPException(status_code=403, detail="Only the provider can mark arrival.")

        with conn.cursor() as cursor:
            cursor.execute(
                "UPDATE tracking_sessions SET status = 'arrived', arrived_at = COALESCE(arrived_at, NOW()), stopped_at = COALESCE(stopped_at, NOW()), updated_at = NOW() WHERE id = %s RETURNING id",
                (id,)
            )
        conn.commit()

    send_push_to_user(
        session["owner_id"],
        "Provider Has Arrived", "فراہم کنندہ پہنچ گیا ہے",
        "Your service provider has arrived at your location.", "آپ کا سروس فراہم کنندہ آپ کے مقام پر پہنچ گیا ہے۔",
        {"session_id": id, "type": "arrived"}
    )
    return {"status": "arrived"}

@router.post("/sessions/{id}/stop")
def stop_session(
    id: int,
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    with get_connection() as conn:
        verify_tracking_access(conn, id, user_id)
        with conn.cursor() as cursor:
            cursor.execute(
                "UPDATE tracking_sessions SET status = 'completed', stopped_at = COALESCE(stopped_at, NOW()), updated_at = NOW() WHERE id = %s RETURNING id",
                (id,)
            )
        conn.commit()
    return {"status": "completed"}

@router.get("/sessions/{id}")
def get_session(
    id: int,
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    with get_connection() as conn:
        session = verify_tracking_access(conn, id, user_id)
        now = datetime.now(timezone.utc)
        is_stale = False
        if session["last_update_at"]:
            delta = (now - session["last_update_at"]).total_seconds()
            if delta > settings.TRACKING_STALE_SECONDS:
                is_stale = True

        return {
            **session,
            "is_stale": is_stale
        }

@router.get("/sessions/by-job/{job_type}/{job_id}")
def get_session_by_job(
    job_type: str,
    job_id: int,
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    with get_connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT id, owner_id, provider_id FROM tracking_sessions WHERE job_type = %s AND job_id = %s ORDER BY id DESC LIMIT 1",
                (job_type, job_id)
            )
            row = cursor.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="No tracking session found for this job.")
            
            if isinstance(row, dict):
                session_id, owner_id, provider_id = row["id"], row["owner_id"], row["provider_id"]
            else:
                session_id, owner_id, provider_id = row[0], row[1], row[2]

            if user_id != owner_id and user_id != provider_id:
                raise HTTPException(status_code=403, detail="Not authorized.")
    
    return get_session(session_id, user)
