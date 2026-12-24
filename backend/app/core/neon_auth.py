import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import httpx
import jwt
from fastapi import HTTPException
from jwt import PyJWKClient, PyJWKClientError
from jwt.exceptions import InvalidTokenError

from app.core.config import get_settings
from app.core.database import get_connection

APP_TOKEN_PREFIX = "evc_app_"
HANDOFF_CODE_PREFIX = "evc_ho_"
SESSION_COOKIE_NAME = "__Secure-neon-auth.session_token"

_jwk_client: PyJWKClient | None = None


class NeonAuthApiError(Exception):
    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


class NeonAuthUpstreamError(RuntimeError):
    pass


def is_app_token(token: str) -> bool:
    return token.startswith(APP_TOKEN_PREFIX)


def is_handoff_code(value: str) -> bool:
    return value.startswith(HANDOFF_CODE_PREFIX)


def _base_url() -> str:
    return get_settings().NEON_AUTH_BASE_URL.rstrip("/")


def _trusted_origin() -> str:
    return get_settings().NEON_AUTH_TRUSTED_ORIGIN.rstrip("/")


def _issuer() -> str:
    parts = urlsplit(_base_url())
    return f"{parts.scheme}://{parts.netloc}"


def _jwks_url() -> str:
    configured = get_settings().NEON_AUTH_JWKS_URL.strip()
    if configured:
        return configured
    return f"{_base_url()}/.well-known/jwks.json"


def _get_jwk_client() -> PyJWKClient:
    global _jwk_client
    if _jwk_client is None:
        _jwk_client = PyJWKClient(_jwks_url(), cache_keys=True, lifespan=300)
    return _jwk_client


def _normalize_user(
    uid: str,
    email: str | None,
    email_verified: bool,
    name: str | None,
) -> dict:
    return {
        "uid": uid,
        "email": email.strip().lower() if isinstance(email, str) else email,
        "email_verified": bool(email_verified),
        "name": name.strip() if isinstance(name, str) and name.strip() else None,
        "provider": "neon_auth",
    }


def verify_neon_jwt(token: str) -> dict:
    issuer = _issuer()
    try:
        signing_key = _get_jwk_client().get_signing_key_from_jwt(token)
    except InvalidTokenError as error:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from error
    except PyJWKClientError as error:
        message = str(error).lower()
        if "signing key" in message or "kid" in message:
            raise HTTPException(
                status_code=401,
                detail="Invalid or expired authentication token",
                headers={"WWW-Authenticate": "Bearer"},
            ) from error
        raise HTTPException(
            status_code=503,
            detail="Authentication service unavailable",
        ) from error

    try:
        claims = jwt.decode(
            token,
            signing_key.key,
            algorithms=["EdDSA"],
            audience=issuer,
            issuer=issuer,
            leeway=60,
            options={"require": ["exp", "sub", "iss", "aud"]},
        )
    except InvalidTokenError as error:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from error

    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return _normalize_user(
        subject,
        claims.get("email"),
        claims.get("emailVerified", False),
        claims.get("name"),
    )


def _request(
    method: str,
    path: str,
    payload: dict | None = None,
    cookie: str | None = None,
) -> httpx.Response:
    headers = {
        "Accept": "application/json",
        "Origin": _trusted_origin(),
    }
    if payload is not None:
        headers["Content-Type"] = "application/json"
    if cookie:
        headers["Cookie"] = cookie
    try:
        response = httpx.request(
            method,
            f"{_base_url()}{path}",
            json=payload,
            headers=headers,
            timeout=10.0,
        )
    except httpx.HTTPError as error:
        raise NeonAuthUpstreamError(str(error)) from error

    if response.status_code >= 400:
        try:
            data = response.json()
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        raise NeonAuthApiError(
            response.status_code,
            str(data.get("code") or "AUTH_ERROR"),
            str(data.get("message") or "Authentication failed"),
        )
    return response


def _extract_session_cookie(response: httpx.Response) -> str | None:
    prefix = f"{SESSION_COOKIE_NAME}="
    for header in response.headers.get_list("set-cookie"):
        if header.startswith(prefix):
            value = header.split(";", 1)[0][len(prefix):]
            if value:
                return value
    return None


def password_authenticate(
    mode: str,
    email: str,
    password: str,
    name: str | None = None,
) -> dict:
    if mode == "sign-up":
        display_name = name.strip() if isinstance(name, str) and name.strip() else email.split("@", 1)[0]
        payload = {"email": email, "password": password, "name": display_name}
        response = _request("POST", "/sign-up/email", payload)
    else:
        response = _request(
            "POST",
            "/sign-in/email",
            {"email": email, "password": password},
        )

    session_cookie = _extract_session_cookie(response)
    if not session_cookie:
        raise NeonAuthUpstreamError("Neon Auth did not return a session cookie")

    token_response = _request(
        "GET",
        "/token",
        cookie=f"{SESSION_COOKIE_NAME}={session_cookie}",
    )
    try:
        token_data = token_response.json()
    except ValueError as error:
        raise NeonAuthUpstreamError("Neon Auth returned an invalid response") from error
    jwt_token = token_data.get("token") if isinstance(token_data, dict) else None
    if not isinstance(jwt_token, str) or not jwt_token:
        raise NeonAuthUpstreamError("Neon Auth did not return a JWT")

    user = verify_neon_jwt(jwt_token)
    try:
        upstream = response.json()
    except ValueError:
        upstream = {}
    if isinstance(upstream, dict) and isinstance(upstream.get("user"), dict):
        upstream_user = upstream["user"]
        user["email"] = upstream_user.get("email") or user.get("email")
        if upstream_user.get("name"):
            user["name"] = upstream_user["name"]
        if "emailVerified" in upstream_user:
            user["email_verified"] = bool(upstream_user["emailVerified"])
    return user


def request_password_reset(email: str) -> None:
    _request(
        "POST",
        "/request-password-reset",
        {
            "email": email,
            "redirectTo": f"{_trusted_origin()}/reset-password",
        },
    )


def reset_password(token: str, new_password: str) -> None:
    _request(
        "POST",
        "/reset-password",
        {"newPassword": new_password, "token": token},
    )


def _hash_value(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _public_user(user: dict) -> dict:
    return {
        "uid": user["uid"],
        "email": user.get("email"),
        "email_verified": bool(user.get("email_verified", False)),
        "name": user.get("name"),
    }


def create_app_session(user: dict) -> dict:
    ttl_days = max(1, int(get_settings().APP_SESSION_TTL_DAYS))
    token = f"{APP_TOKEN_PREFIX}{secrets.token_urlsafe(32)}"
    expires_at = datetime.now(timezone.utc) + timedelta(days=ttl_days)
    with get_connection() as connection:
        with connection:
            connection.execute(
                """
                INSERT INTO app_sessions
                (subject, email, email_verified, name, token_hash, expires_at)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    user["uid"],
                    user.get("email"),
                    bool(user.get("email_verified", False)),
                    user.get("name"),
                    _hash_value(token),
                    expires_at,
                ),
            )
    return {
        "token": token,
        "expires_at": expires_at.isoformat(),
        "user": _public_user(user),
    }


def resolve_app_session(token: str) -> dict | None:
    with get_connection() as connection:
        with connection:
            row = connection.execute(
                """
                UPDATE app_sessions
                SET last_used_at = NOW()
                WHERE token_hash = %s
                  AND revoked_at IS NULL
                  AND expires_at > NOW()
                RETURNING subject, email, email_verified, name
                """,
                (_hash_value(token),),
            ).fetchone()
    if not row:
        return None
    return _normalize_user(
        row["subject"],
        row["email"],
        row["email_verified"],
        row["name"],
    )


def revoke_app_session(token: str) -> None:
    with get_connection() as connection:
        with connection:
            connection.execute(
                """
                UPDATE app_sessions
                SET revoked_at = NOW()
                WHERE token_hash = %s AND revoked_at IS NULL
                """,
                (_hash_value(token),),
            )


def create_handoff_code(user: dict) -> dict:
    ttl_seconds = max(30, int(get_settings().NATIVE_HANDOFF_TTL_SECONDS))
    code = f"{HANDOFF_CODE_PREFIX}{secrets.token_urlsafe(24)}"
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds)
    with get_connection() as connection:
        with connection:
            connection.execute(
                """
                INSERT INTO native_handoff_codes
                (code_hash, subject, email, email_verified, name, expires_at)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    _hash_value(code),
                    user["uid"],
                    user.get("email"),
                    bool(user.get("email_verified", False)),
                    user.get("name"),
                    expires_at,
                ),
            )
    return {"code": code, "expires_in": ttl_seconds}


def exchange_handoff_code(code: str) -> dict:
    invalid = HTTPException(
        status_code=400,
        detail="This sign-in link has expired. Please try again.",
    )
    if not is_handoff_code(code):
        raise invalid
    with get_connection() as connection:
        with connection:
            row = connection.execute(
                """
                UPDATE native_handoff_codes
                SET used_at = NOW()
                WHERE code_hash = %s
                  AND used_at IS NULL
                  AND expires_at > NOW()
                RETURNING subject, email, email_verified, name
                """,
                (_hash_value(code),),
            ).fetchone()
    if not row:
        raise invalid
    return _normalize_user(
        row["subject"],
        row["email"],
        row["email_verified"],
        row["name"],
    )
