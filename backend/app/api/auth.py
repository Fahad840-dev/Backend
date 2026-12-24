from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPBearer
from pydantic import BaseModel, Field

from app.core.database import get_connection
from app.core.neon_auth import (
    NeonAuthApiError,
    NeonAuthUpstreamError,
    create_app_session,
    create_handoff_code,
    exchange_handoff_code,
    is_app_token,
    password_authenticate,
    request_password_reset,
    reset_password,
    resolve_app_session,
    revoke_app_session,
    verify_neon_jwt,
)
from app.core.roles import resolve_assigned_role

router = APIRouter(prefix="/auth", tags=["Authentication"])

security = HTTPBearer(auto_error=False)

INVALID_CREDENTIAL_CODES = {
    "INVALID_EMAIL_OR_PASSWORD",
    "INVALID_PASSWORD",
    "USER_NOT_FOUND",
    "CREDENTIAL_ACCOUNT_NOT_FOUND",
}
CONFLICT_CODES = {
    "USER_ALREADY_EXISTS",
    "USER_ALREADY_EXISTS_USE_ANOTHER_EMAIL",
}


class SyncProfileRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=100)
    phone: str | None = Field(default=None, max_length=20)
    role: str | None = None
    client: Literal["owner_app", "staff_web"] | None = None
    preferred_language: Literal["en", "ur"] | None = None


class NativePasswordRequest(BaseModel):
    mode: Literal["sign-in", "sign-up"]
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)
    name: str | None = Field(default=None, max_length=100)


class NativeForgotPasswordRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)


class NativeHandoffResetRequest(BaseModel):
    code: str = Field(min_length=1, max_length=256)


class PasswordResetRequest(BaseModel):
    token: str = Field(min_length=1, max_length=512)
    new_password: str = Field(min_length=1, max_length=128)


def _call_neon(action):
    try:
        return action()
    except NeonAuthApiError as error:
        if error.code in INVALID_CREDENTIAL_CODES:
            raise HTTPException(status_code=401, detail=error.message) from error
        if error.code in CONFLICT_CODES:
            raise HTTPException(status_code=409, detail=error.message) from error
        raise HTTPException(status_code=400, detail=error.message) from error
    except NeonAuthUpstreamError as error:
        raise HTTPException(
            status_code=503,
            detail="Authentication service unavailable",
        ) from error


def _default_name(neon_user: dict, requested_name: str | None) -> str:
    if requested_name and requested_name.strip():
        return requested_name.strip()
    token_name = neon_user.get("name")
    if isinstance(token_name, str) and token_name.strip():
        return token_name.strip()
    email = neon_user.get("email") or ""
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

    token = credentials.credentials
    if is_app_token(token):
        user = resolve_app_session(token)
        if not user:
            raise HTTPException(
                status_code=401,
                detail="Invalid or expired authentication token",
                headers={"WWW-Authenticate": "Bearer"}
            )
        return user

    return verify_neon_jwt(token)


def _create_or_get_user(
    connection,
    neon_user: dict,
    full_name: str | None = None,
    phone: str | None = None,
    role: str = "pending",
    preferred_language: str = "en",
) -> int:
    uid = neon_user["uid"]
    email = (neon_user.get("email") or "").strip().lower()
    email_verified = bool(neon_user.get("email_verified", False))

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
                full_name or _default_name(neon_user, None),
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
                full_name or _default_name(neon_user, None),
                phone,
                role,
                preferred_language,
            ),
        )

    connection.execute(
        """
        INSERT INTO oauth_accounts (user_id, provider, provider_user_id)
        VALUES (%s, 'neon_auth', %s)
        ON CONFLICT (provider, provider_user_id) DO NOTHING
        """,
        (user_id, uid),
    )
    return user_id


def resolve_local_user_id(neon_user: dict) -> int:
    uid = neon_user["uid"]
    email = (neon_user.get("email") or "").strip().lower()
    email_verified = bool(neon_user.get("email_verified", False))

    if not email:
        raise HTTPException(
            status_code=400,
            detail="Signed-in account must include an email address",
        )

    with get_connection() as connection:
        with connection:
            existing_oauth = connection.execute(
                """
                SELECT users.id, users.is_active
                FROM oauth_accounts
                JOIN users ON oauth_accounts.user_id = users.id
                WHERE oauth_accounts.provider = 'neon_auth'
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
                SELECT id, is_active, is_verified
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
                if not email_verified and not existing_user["is_verified"]:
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
                    VALUES (%s, 'neon_auth', %s)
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
                    (user_id, _default_name(neon_user, None)),
                )
                return user_id

            return _create_or_get_user(connection, neon_user)


@router.get("/me")
def current_user(user=Depends(get_current_user)):
    return {
        "uid": user["uid"],
        "email": user.get("email"),
        "name": user.get("name"),
        "email_verified": user.get("email_verified", False),
        "authenticated": True,
    }


@router.post("/native/password")
def native_password_auth(payload: NativePasswordRequest):
    email = payload.email.strip().lower()
    user = _call_neon(
        lambda: password_authenticate(
            payload.mode,
            email,
            payload.password,
            payload.name,
        )
    )
    return create_app_session(user)


@router.post("/native/refresh")
def native_refresh_session(credentials=Depends(security)):
    if not credentials or not is_app_token(credentials.credentials):
        raise HTTPException(
            status_code=401,
            detail="Authentication token required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user = resolve_app_session(credentials.credentials)
    if not user:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    revoke_app_session(credentials.credentials)
    return create_app_session(user)


@router.post("/native/sign-out")
def native_sign_out(credentials=Depends(security)):
    if credentials and is_app_token(credentials.credentials):
        revoke_app_session(credentials.credentials)
    return {"status": True}


@router.post("/native/handoff")
def create_native_handoff_code(user=Depends(get_current_user)):
    return create_handoff_code(user)


@router.post("/native/handoff/exchange")
def exchange_native_handoff_code(payload: NativeHandoffResetRequest):
    user = exchange_handoff_code(payload.code.strip())
    return create_app_session(user)


@router.post("/password/forgot")
@router.post("/native/forgot-password", include_in_schema=False)
def forgot_password(payload: NativeForgotPasswordRequest):
    _call_neon(lambda: request_password_reset(payload.email.strip().lower()))
    return {
        "status": True,
        "message": "If an account exists for that email, a reset link is on its way.",
    }


@router.post("/password/reset")
def reset_password_with_token(payload: PasswordResetRequest):
    _call_neon(lambda: reset_password(payload.token, payload.new_password))
    return {"status": True}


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
            detail="Signed-in account must include an email address"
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
                WHERE oauth_accounts.provider = 'neon_auth'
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

                next_verified = bool(
                    email_verified or existing_user["is_verified"]
                )
                if not next_verified:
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
                    VALUES (%s, 'neon_auth', %s)
                    ON CONFLICT (provider, provider_user_id) DO NOTHING
                    """,
                    (user_id, uid),
                )
                if next_verified != existing_user["is_verified"]:
                    connection.execute(
                        "UPDATE users SET is_verified = %s WHERE id = %s",
                        (next_verified, user_id),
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
