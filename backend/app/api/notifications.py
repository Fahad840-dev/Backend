from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from app.core.database import get_connection
from app.api.firebase_auth import get_current_user, resolve_local_user_id

router = APIRouter(prefix="/notifications", tags=["notifications"])

class DeviceTokenRequest(BaseModel):
    token: str = Field(..., min_length=5)
    platform: str = Field("android", pattern="^(android|ios|web)$")
    locale: str = Field("en", pattern="^(en|ur)$")

class DeleteTokenRequest(BaseModel):
    token: str

@router.post("/devices")
def register_device_token(
    payload: DeviceTokenRequest,
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    with get_connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO device_tokens (user_id, token, platform, locale, updated_at)
                VALUES (%s, %s, %s, %s, NOW())
                ON CONFLICT (token) DO UPDATE SET
                    user_id = EXCLUDED.user_id,
                    platform = EXCLUDED.platform,
                    locale = EXCLUDED.locale,
                    updated_at = NOW()
                """,
                (user_id, payload.token, payload.platform, payload.locale)
            )
        conn.commit()
    return {"status": "success"}

@router.delete("/devices")
def remove_device_token(
    payload: DeleteTokenRequest,
    user=Depends(get_current_user)
):
    user_id = resolve_local_user_id(user)
    with get_connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute("DELETE FROM device_tokens WHERE token = %s AND user_id = %s", (payload.token, user_id))
        conn.commit()
    return {"status": "success"}
