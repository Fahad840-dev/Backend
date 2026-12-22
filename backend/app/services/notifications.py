import logging
import httpx
from app.core.database import get_connection
from app.core.config import get_settings
settings = get_settings()

logger = logging.getLogger(__name__)

def send_push_to_user(
    user_id: int,
    title_en: str,
    title_ur: str,
    body_en: str,
    body_ur: str,
    data: dict = None
):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT preferred_language FROM profiles WHERE id = %s", (user_id,))
            p_row = cursor.fetchone()
            lang = p_row["preferred_language"] if p_row and isinstance(p_row, dict) else (p_row[0] if p_row and p_row[0] in ("en", "ur") else "en")

            cursor.execute("SELECT token FROM device_tokens WHERE user_id = %s", (user_id,))
            tokens = [r["token"] if isinstance(r, dict) else r[0] for r in cursor.fetchall()]

    if not tokens:
        return

    title = title_ur if lang == "ur" else title_en
    body = body_ur if lang == "ur" else body_en

    messages = []
    for token in tokens:
        if not token.startswith("ExponentPushToken[") and not token.startswith("Expo["):
            continue
        messages.append({
            "to": token,
            "sound": "default",
            "title": title,
            "body": body,
            "data": data or {}
        })

    if not messages:
        return

    try:
        headers = {
            "Accept": "application/json",
            "Accept-encoding": "gzip, deflate",
            "Content-Type": "application/json",
        }
        if settings.EXPO_PUSH_ACCESS_TOKEN:
            headers["Authorization"] = f"Bearer {settings.EXPO_PUSH_ACCESS_TOKEN}"

        with httpx.Client(timeout=5.0) as client:
            res = client.post(settings.EXPO_PUSH_URL, json=messages, headers=headers)
            if res.status_code == 200:
                result = res.json()
                responses = result.get("data", [])
                invalid_tokens = []
                for i, resp in enumerate(responses):
                    if resp.get("status") == "error":
                        details = resp.get("details", {})
                        if details.get("error") in ("DeviceNotRegistered", "InvalidExpoPushToken"):
                            invalid_tokens.append(tokens[i])
                if invalid_tokens:
                    with get_connection() as connection:
                        with connection.cursor() as cursor:
                            cursor.execute("DELETE FROM device_tokens WHERE token = ANY(%s)", (invalid_tokens,))
                        connection.commit()
    except Exception as e:
        logger.error(f"Failed to send push notification: {e}")
