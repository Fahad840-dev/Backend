from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from app.core.database import get_connection
from app.api.firebase_auth import get_current_user, resolve_local_user_id
from app.core.roles import require_role

router = APIRouter(prefix="/roadside", tags=["roadside"])

class StatusUpdateRequest(BaseModel):
    status: str = Field(..., pattern="^(en_route|arrived|completed)$")

@router.get("/requests")
def list_roadside_requests(
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    with get_connection() as conn:
        require_role(conn, user_id, ["roadside_partner", "admin"])
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, user_id, emergency_type, latitude, longitude, notes, status, assigned_partner_id, assigned_at, is_urgent, created_at
                FROM emergency_requests
                WHERE status IN ('active', 'dispatched')
                ORDER BY is_urgent DESC, created_at DESC
                """
            )
            rows = cursor.fetchall()
            results = []
            for r in rows:
                if isinstance(r, dict):
                    req_id = r["id"]
                    emergency_type = r["emergency_type"]
                    lat = r["latitude"]
                    lng = r["longitude"]
                    desc = r["notes"]
                    req_status = r["status"]
                    assigned_id = r["assigned_partner_id"]
                    assigned_at = r["assigned_at"]
                    is_urgent = r["is_urgent"]
                    created_at = r["created_at"]
                else:
                    req_id, emergency_type, lat, lng, desc, req_status, assigned_id, assigned_at, is_urgent, created_at = r

                is_mine = (assigned_id == user_id)
                if not is_mine and assigned_id is not None:
                    continue

                phone = None
                owner_name = "EV Owner"
                if is_mine or req_status == 'dispatched':
                    cursor.execute("SELECT phone, full_name FROM profiles WHERE id = %s", (owner_id,))
                    p = cursor.fetchone()
                    if p:
                        phone = p["phone"] if isinstance(p, dict) else p[0]
                        owner_name = p["full_name"] if isinstance(p, dict) else p[1]

                results.append({
                    "id": req_id,
                    "emergency_type": emergency_type,
                    "latitude": lat if is_mine else None,
                    "longitude": lng if is_mine else None,
                    "description": desc if is_mine else "Emergency roadside assistance needed",
                    "status": req_status,
                    "assigned_partner_id": assigned_id,
                    "is_urgent": is_urgent,
                    "owner_name": owner_name,
                    "owner_phone": phone if is_mine else None,
                    "created_at": created_at.isoformat() if created_at else None
                })
            return results

@router.post("/requests/{id}/accept")
def accept_roadside_request(
    id: int,
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    with get_connection() as conn:
        require_role(conn, user_id, ["roadside_partner"])
        with conn.cursor() as cursor:
            cursor.execute(
                """
                UPDATE emergency_requests SET
                    assigned_partner_id = COALESCE(assigned_partner_id, %s),
                    assigned_at = COALESCE(assigned_at, NOW()),
                    status = 'dispatched'
                WHERE id = %s AND (assigned_partner_id IS NULL OR assigned_partner_id = %s)
                RETURNING user_id, latitude, longitude
                """,
                (user_id, id, user_id)
            )
            row = cursor.fetchone()
            if not row:
                raise HTTPException(status_code=409, detail="Emergency request is already assigned to another partner.")
            
            owner_id = row["user_id"] if isinstance(row, dict) else row[0]
            lat = row["latitude"] if isinstance(row, dict) else row[1]
            lng = row["longitude"] if isinstance(row, dict) else row[2]

            cursor.execute(
                """
                INSERT INTO tracking_sessions (job_type, job_id, owner_id, provider_id, destination_lat, destination_lng, status, created_at, updated_at)
                VALUES ('roadside', %s, %s, %s, %s, %s, 'assigned', NOW(), NOW())
                ON CONFLICT (job_type, job_id, provider_id) DO UPDATE SET updated_at = NOW()
                RETURNING id
                """,
                (id, owner_id, user_id, lat, lng)
            )
            session_row = cursor.fetchone()
            conn.commit()
            sid = session_row["id"] if isinstance(session_row, dict) else session_row[0]

    return {"status": "success", "session_id": sid}

@router.post("/requests/{id}/decline")
def decline_roadside_request(
    id: int,
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    with get_connection() as conn:
        require_role(conn, user_id, ["roadside_partner"])
    return {"status": "success"}

@router.patch("/requests/{id}/status")
def update_roadside_status(
    id: int,
    payload: StatusUpdateRequest,
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    new_status = "resolved" if payload.status == "completed" else "dispatched"

    with get_connection() as conn:
        require_role(conn, user_id, ["roadside_partner"])
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT assigned_partner_id, user_id FROM emergency_requests WHERE id = %s",
                (id,)
            )
            row = cursor.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Request not found.")
            assigned_id = row["assigned_partner_id"] if isinstance(row, dict) else row[0]
            if assigned_id != user_id:
                raise HTTPException(status_code=403, detail="Not assigned to this request.")

            cursor.execute(
                "UPDATE emergency_requests SET status = %s WHERE id = %s",
                (new_status, id)
            )
            if payload.status == "completed":
                cursor.execute(
                    "UPDATE tracking_sessions SET status = 'completed', stopped_at = NOW() WHERE job_type = 'roadside' AND job_id = %s AND provider_id = %s",
                    (id, user_id)
                )
            conn.commit()

    return {"status": new_status}
