from contextlib import closing
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPBearer
from firebase_admin import auth, exceptions
from google.auth.exceptions import GoogleAuthError
from pydantic import BaseModel, Field

from app.core.firebase_config import verify_firebase_token
from app.core.local_database import get_connection

router = APIRouter(prefix="/auth", tags=["Firebase Authentication"])

security = HTTPBearer(auto_error=False)


class SyncProfileRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=100)
    phone: str | None = Field(default=None, max_length=20)
    role: Literal["ev_owner", "mechanic", "service_center", "partner"] | None = None


def _normalize_role(role: str | None) -> str:
    if role in ("mechanic", "service_center"):
        return "mechanic"
    if role == "partner":
        return "partner"
    return "ev_owner"


def _default_name(firebase_user: dict, requested_name: str | None) -> str:
    if requested_name and requested_name.strip():
        return requested_name.strip()
    token_name = firebase_user.get("name")
    if isinstance(token_name, str) and token_name.strip():
        return token_name.strip()
    email = firebase_user.get("email") or ""
    if "@" in email:
        return email.split("@", 1)[0]
    return "EVCare User"


def get_current_user(credentials=Depends(security)):
    if not credentials:
        raise HTTPException(
            status_code=401,
            detail="Authentication token required",
            headers={"WWW-Authenticate": "Bearer"}
        )

    try:
        return verify_firebase_token(credentials.credentials)

    except (
        auth.InvalidIdTokenError,
        auth.ExpiredIdTokenError,
        auth.RevokedIdTokenError,
        auth.UserDisabledError,
        auth.UserNotFoundError
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired authentication token",
            headers={"WWW-Authenticate": "Bearer"}
        )

    except (exceptions.FirebaseError, GoogleAuthError):
        raise HTTPException(
            status_code=503,
            detail="Authentication service unavailable"
        )


def resolve_local_user_id(firebase_user: dict) -> int:
    uid = firebase_user["uid"]
    email = (firebase_user.get("email") or "").strip().lower()
    email_verified = bool(firebase_user.get("email_verified", False))

    if not email:
        raise HTTPException(
            status_code=400,
            detail="Verified Firebase account must include an email address",
        )

    with closing(get_connection()) as connection:
        with connection:
            existing_oauth = connection.execute(
                """
                SELECT users.id, users.is_active
                FROM oauth_accounts
                JOIN users ON oauth_accounts.user_id = users.id
                WHERE oauth_accounts.provider = 'firebase'
                  AND oauth_accounts.provider_user_id = ?
                """,
                (uid,),
            ).fetchone()

            if existing_oauth:
                if not existing_oauth["is_active"]:
                    raise HTTPException(
                        status_code=403,
                        detail="Account is disabled",
                    )
                return int(existing_oauth["id"])

            existing_user = connection.execute(
                "SELECT id, is_active FROM users WHERE email = ?",
                (email,),
            ).fetchone()

            if existing_user:
                if not existing_user["is_active"]:
                    raise HTTPException(
                        status_code=403,
                        detail="Account is disabled",
                    )
                if not email_verified:
                    raise HTTPException(
                        status_code=409,
                        detail=(
                            "Please verify your email address before linking "
                            "this account."
                        ),
                    )
                user_id = int(existing_user["id"])
                connection.execute(
                    """
                    INSERT OR IGNORE INTO oauth_accounts
                    (user_id, provider, provider_user_id)
                    VALUES (?, 'firebase', ?)
                    """,
                    (user_id, uid),
                )
                return user_id

            full_name = _default_name(firebase_user, None)
            cursor = connection.execute(
                """
                INSERT INTO users (email, password_hash, is_verified, is_active)
                VALUES (?, NULL, ?, 1)
                """,
                (email, 1 if email_verified else 0),
            )
            user_id = int(cursor.lastrowid)
            connection.execute(
                """
                INSERT INTO profiles (user_id, full_name, phone, role)
                VALUES (?, ?, NULL, 'ev_owner')
                """,
                (user_id, full_name),
            )
            connection.execute(
                """
                INSERT INTO oauth_accounts (user_id, provider, provider_user_id)
                VALUES (?, 'firebase', ?)
                """,
                (user_id, uid),
            )
            return user_id


@router.get("/me")
def current_user(user=Depends(get_current_user)):
    return {
        "uid": user["uid"],
        "email": user.get("email"),
        "email_verified": user.get("email_verified", False),
        "authenticated": True
    }


@router.post("/sync")
def sync_profile(
    payload: SyncProfileRequest | None = None,
    user=Depends(get_current_user),
):
    uid = user["uid"]
    email = (user.get("email") or "").strip().lower()
    email_verified = bool(user.get("email_verified", False))

    if not email:
        raise HTTPException(
            status_code=400,
            detail="Verified Firebase account must include an email address"
        )

    requested_name = payload.full_name if payload else None
    requested_phone = (
        payload.phone.strip() if payload and payload.phone else None
    )
    requested_role = payload.role if payload else None

    with closing(get_connection()) as connection:
        with connection:
            existing_oauth = connection.execute(
                """
                SELECT users.id,
                       users.email,
                       users.is_active,
                       users.is_verified,
                       profiles.full_name,
                       profiles.phone,
                       profiles.role
                FROM oauth_accounts
                JOIN users
                    ON oauth_accounts.user_id = users.id
                JOIN profiles
                    ON profiles.user_id = users.id
                WHERE oauth_accounts.provider = 'firebase'
                  AND oauth_accounts.provider_user_id = ?
                """,
                (uid,),
            ).fetchone()

            if existing_oauth:
                if not existing_oauth["is_active"]:
                    raise HTTPException(
                        status_code=403,
                        detail="Account is disabled"
                    )

                user_id = existing_oauth["id"]
                next_verified = 1 if (
                    email_verified or existing_oauth["is_verified"]
                ) else 0
                if next_verified != existing_oauth["is_verified"]:
                    connection.execute(
                        "UPDATE users SET is_verified = ? WHERE id = ?",
                        (next_verified, user_id),
                    )

                next_name = existing_oauth["full_name"]
                if requested_name and requested_name.strip():
                    next_name = requested_name.strip()

                next_phone = existing_oauth["phone"]
                if requested_phone:
                    next_phone = requested_phone

                next_role = existing_oauth["role"]
                if next_role == "pending" and requested_role:
                    next_role = _normalize_role(requested_role)

                if (
                    next_name != existing_oauth["full_name"]
                    or next_phone != existing_oauth["phone"]
                    or next_role != existing_oauth["role"]
                ):
                    connection.execute(
                        """
                        UPDATE profiles
                        SET full_name = ?, phone = ?, role = ?
                        WHERE user_id = ?
                        """,
                        (next_name, next_phone, next_role, user_id),
                    )

                return {
                    "full_name": next_name,
                    "email": existing_oauth["email"],
                    "phone": next_phone,
                    "role": next_role,
                }

            existing_user = connection.execute(
                """
                SELECT users.id,
                       users.email,
                       users.is_active,
                       users.is_verified,
                       profiles.full_name,
                       profiles.phone,
                       profiles.role
                FROM users
                LEFT JOIN profiles
                    ON profiles.user_id = users.id
                WHERE users.email = ?
                """,
                (email,),
            ).fetchone()

            if existing_user:
                if not existing_user["is_active"]:
                    raise HTTPException(
                        status_code=403,
                        detail="Account is disabled"
                    )

                if not email_verified:
                    raise HTTPException(
                        status_code=409,
                        detail=(
                            "Please verify your email address before linking "
                            "this account."
                        ),
                    )

                user_id = existing_user["id"]
                connection.execute(
                    """
                    INSERT OR IGNORE INTO oauth_accounts
                    (user_id, provider, provider_user_id)
                    VALUES (?, 'firebase', ?)
                    """,
                    (user_id, uid),
                )
                connection.execute(
                    "UPDATE users SET is_verified = 1 WHERE id = ?",
                    (user_id,),
                )

                if existing_user["full_name"] is None:
                    full_name = _default_name(user, requested_name)
                    role = _normalize_role(requested_role)
                    connection.execute(
                        """
                        INSERT INTO profiles (user_id, full_name, phone, role)
                        VALUES (?, ?, ?, ?)
                        """,
                        (user_id, full_name, requested_phone, role),
                    )
                    return {
                        "full_name": full_name,
                        "email": existing_user["email"],
                        "phone": requested_phone,
                        "role": role,
                    }

                return {
                    "full_name": existing_user["full_name"],
                    "email": existing_user["email"],
                    "phone": existing_user["phone"],
                    "role": existing_user["role"],
                }

            full_name = _default_name(user, requested_name)
            role = _normalize_role(requested_role)

            cursor = connection.execute(
                """
                INSERT INTO users (email, password_hash, is_verified, is_active)
                VALUES (?, NULL, ?, 1)
                """,
                (email, 1 if email_verified else 0),
            )
            user_id = cursor.lastrowid

            connection.execute(
                """
                INSERT INTO profiles (user_id, full_name, phone, role)
                VALUES (?, ?, ?, ?)
                """,
                (user_id, full_name, requested_phone, role),
            )

            connection.execute(
                """
                INSERT INTO oauth_accounts (user_id, provider, provider_user_id)
                VALUES (?, 'firebase', ?)
                """,
                (user_id, uid),
            )

            return {
                "full_name": full_name,
                "email": email,
                "phone": requested_phone,
                "role": role,
            }
