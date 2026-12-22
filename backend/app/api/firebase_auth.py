from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPBearer
from firebase_admin import auth, exceptions
from google.auth.exceptions import GoogleAuthError
from pydantic import BaseModel, Field

from app.core.database import get_connection
from app.core.firebase_config import verify_firebase_token
from app.core.roles import resolve_assigned_role

router = APIRouter(prefix="/auth", tags=["Firebase Authentication"])

security = HTTPBearer(auto_error=False)


class SyncProfileRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=100)
    phone: str | None = Field(default=None, max_length=20)
    role: str | None = None
    client: Literal["owner_app", "staff_web"] | None = None
    preferred_language: Literal["en", "ur"] | None = None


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


def _create_or_get_user(
    connection,
    firebase_user: dict,
    full_name: str | None = None,
    phone: str | None = None,
    role: str = "pending",
    preferred_language: str = "en",
) -> int:
    uid = firebase_user["uid"]
    email = (firebase_user.get("email") or "").strip().lower()
    email_verified = bool(firebase_user.get("email_verified", False))

    cursor = connection.execute(
        """
        INSERT INTO users (email, password_hash, is_verified, is_active)
        VALUES (%s, NULL, %s, TRUE)
        ON CONFLICT DO NOTHING
        RETURNING id
        """,
        (email, email_verified),
    )
    created = cursor.fetchone()

    if created:
        user_id = int(created["id"])
        connection.execute(
            """
            INSERT INTO profiles
            (user_id, full_name, phone, role, preferred_language)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (user_id) DO NOTHING
            """,
            (
                user_id,
                full_name or _default_name(firebase_user, None),
                phone,
                role,
                preferred_language,
            ),
        )
    else:
        existing = connection.execute(
            "SELECT id, is_active FROM users WHERE LOWER(email) = %s",
            (email,),
        ).fetchone()
        if not existing:
            raise HTTPException(
                status_code=409,
                detail="Unable to create account for this email",
            )
        if not existing["is_active"]:
            raise HTTPException(status_code=403, detail="Account is disabled")
        user_id = int(existing["id"])
        connection.execute(
            """
            INSERT INTO profiles
            (user_id, full_name, phone, role, preferred_language)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (user_id) DO NOTHING
            """,
            (
                user_id,
                full_name or _default_name(firebase_user, None),
                phone,
                role,
                preferred_language,
            ),
        )

    connection.execute(
        """
        INSERT INTO oauth_accounts (user_id, provider, provider_user_id)
        VALUES (%s, 'firebase', %s)
        ON CONFLICT (provider, provider_user_id) DO NOTHING
        """,
        (user_id, uid),
    )
    return user_id


def resolve_local_user_id(firebase_user: dict) -> int:
    uid = firebase_user["uid"]
    email = (firebase_user.get("email") or "").strip().lower()
    email_verified = bool(firebase_user.get("email_verified", False))

    if not email:
        raise HTTPException(
            status_code=400,
            detail="Verified Firebase account must include an email address",
        )

    with get_connection() as connection:
        with connection:
            existing_oauth = connection.execute(
                """
                SELECT users.id, users.is_active
                FROM oauth_accounts
                JOIN users ON oauth_accounts.user_id = users.id
                WHERE oauth_accounts.provider = 'firebase'
                  AND oauth_accounts.provider_user_id = %s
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
                """
                SELECT id, is_active
                FROM users
                WHERE LOWER(email) = %s
                """,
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
                    INSERT INTO oauth_accounts
                    (user_id, provider, provider_user_id)
                    VALUES (%s, 'firebase', %s)
                    ON CONFLICT (provider, provider_user_id) DO NOTHING
                    """,
                    (user_id, uid),
                )
                connection.execute(
                    """
                    INSERT INTO profiles (user_id, full_name, phone, role)
                    VALUES (%s, %s, NULL, 'pending')
                    ON CONFLICT (user_id) DO NOTHING
                    """,
                    (user_id, _default_name(firebase_user, None)),
                )
                return user_id

            return _create_or_get_user(connection, firebase_user)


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
    client = payload.client if payload else None
    requested_language = (
        payload.preferred_language if payload else None
    )

    with get_connection() as connection:
        with connection:
            existing_profile = connection.execute(
                """
                SELECT users.id,
                       users.email,
                       users.is_active,
                       users.is_verified,
                       profiles.full_name,
                       profiles.phone,
                       profiles.role,
                       profiles.preferred_language
                FROM oauth_accounts
                JOIN users
                    ON oauth_accounts.user_id = users.id
                LEFT JOIN profiles
                    ON profiles.user_id = users.id
                WHERE oauth_accounts.provider = 'firebase'
                  AND oauth_accounts.provider_user_id = %s
                """,
                (uid,),
            ).fetchone()

            if existing_profile:
                if not existing_profile["is_active"]:
                    raise HTTPException(
                        status_code=403,
                        detail="Account is disabled"
                    )

                user_id = existing_profile["id"]
                next_verified = bool(
                    email_verified or existing_profile["is_verified"]
                )
                if next_verified != existing_profile["is_verified"]:
                    connection.execute(
                        "UPDATE users SET is_verified = %s WHERE id = %s",
                        (next_verified, user_id),
                    )

                next_name = existing_profile["full_name"]
                if requested_name and requested_name.strip():
                    next_name = requested_name.strip()
                elif not next_name:
                    next_name = _default_name(user, None)

                next_phone = existing_profile["phone"]
                if requested_phone:
                    next_phone = requested_phone

                next_role = resolve_assigned_role(
                    existing_profile["role"],
                    requested_role,
                    client,
                )

                next_language = (
                    existing_profile["preferred_language"] or "en"
                )
                if requested_language:
                    next_language = requested_language

                if existing_profile["full_name"] is None:
                    connection.execute(
                        """
                        INSERT INTO profiles
                        (user_id, full_name, phone, role, preferred_language)
                        VALUES (%s, %s, %s, %s, %s)
                        ON CONFLICT (user_id) DO NOTHING
                        """,
                        (
                            user_id,
                            next_name,
                            next_phone,
                            next_role,
                            next_language,
                        ),
                    )
                elif (
                    next_name != existing_profile["full_name"]
                    or next_phone != existing_profile["phone"]
                    or next_role != existing_profile["role"]
                    or next_language
                    != (existing_profile["preferred_language"] or "en")
                ):
                    connection.execute(
                        """
                        UPDATE profiles
                        SET full_name = %s,
                            phone = %s,
                            role = %s,
                            preferred_language = %s
                        WHERE user_id = %s
                        """,
                        (
                            next_name,
                            next_phone,
                            next_role,
                            next_language,
                            user_id,
                        ),
                    )

                return {
                    "id": user_id,
                    "full_name": next_name,
                    "email": existing_profile["email"],
                    "phone": next_phone,
                    "role": next_role,
                    "preferred_language": next_language,
                }

            existing_user = connection.execute(
                """
                SELECT users.id,
                       users.email,
                       users.is_active,
                       users.is_verified,
                       profiles.full_name,
                       profiles.phone,
                       profiles.role,
                       profiles.preferred_language
                FROM users
                LEFT JOIN profiles
                    ON profiles.user_id = users.id
                WHERE LOWER(users.email) = %s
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
                    INSERT INTO oauth_accounts
                    (user_id, provider, provider_user_id)
                    VALUES (%s, 'firebase', %s)
                    ON CONFLICT (provider, provider_user_id) DO NOTHING
                    """,
                    (user_id, uid),
                )
                connection.execute(
                    "UPDATE users SET is_verified = TRUE WHERE id = %s",
                    (user_id,),
                )

                next_name = existing_user["full_name"]
                if requested_name and requested_name.strip():
                    next_name = requested_name.strip()
                elif not next_name:
                    next_name = _default_name(user, None)

                next_phone = existing_user["phone"]
                if requested_phone:
                    next_phone = requested_phone

                next_role = resolve_assigned_role(
                    existing_user["role"],
                    requested_role,
                    client,
                )

                next_language = (
                    existing_user["preferred_language"] or "en"
                )
                if requested_language:
                    next_language = requested_language

                if existing_user["full_name"] is None:
                    connection.execute(
                        """
                        INSERT INTO profiles
                        (user_id, full_name, phone, role, preferred_language)
                        VALUES (%s, %s, %s, %s, %s)
                        ON CONFLICT (user_id) DO NOTHING
                        """,
                        (
                            user_id,
                            next_name,
                            next_phone,
                            next_role,
                            next_language,
                        ),
                    )
                else:
                    connection.execute(
                        """
                        UPDATE profiles
                        SET full_name = %s,
                            phone = %s,
                            role = %s,
                            preferred_language = %s
                        WHERE user_id = %s
                        """,
                        (
                            next_name,
                            next_phone,
                            next_role,
                            next_language,
                            user_id,
                        ),
                    )

                return {
                    "id": user_id,
                    "full_name": next_name,
                    "email": existing_user["email"],
                    "phone": next_phone,
                    "role": next_role,
                    "preferred_language": next_language,
                }

            full_name = _default_name(user, requested_name)
            role = resolve_assigned_role(None, requested_role, client)
            language = requested_language or "en"
            user_id = _create_or_get_user(
                connection,
                user,
                full_name=full_name,
                phone=requested_phone,
                role=role,
                preferred_language=language,
            )
            return {
                "id": user_id,
                "full_name": full_name,
                "email": email,
                "phone": requested_phone,
                "role": role,
                "preferred_language": language,
            }
