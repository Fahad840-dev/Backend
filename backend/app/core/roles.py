from typing import Iterable

from fastapi import HTTPException

STAFF_ROLES = (
    "mechanic",
    "partner",
    "roadside_partner",
    "station_operator",
    "admin",
)

SELF_SIGNUP_STAFF_ROLES = (
    "mechanic",
    "partner",
    "roadside_partner",
    "station_operator",
)

CLIENT_PLATFORMS = {
    "owner_app": "owner",
    "staff_web": "staff",
}

ROLE_META: dict[str, dict[str, object]] = {
    "ev_owner": {
        "label": "EV Owner",
        "platform": "owner",
        "self_signup": True,
        "home": "/",
    },
    "mechanic": {
        "label": "Mechanic",
        "platform": "staff",
        "self_signup": True,
        "home": "/mechanic-requests",
    },
    "partner": {
        "label": "Workshop / Garage Partner",
        "platform": "staff",
        "self_signup": True,
        "home": "/partner-dashboard",
    },
    "roadside_partner": {
        "label": "Roadside & Towing Partner",
        "platform": "staff",
        "self_signup": True,
        "home": "/roadside",
    },
    "station_operator": {
        "label": "Charging & Swapping Station Operator",
        "platform": "staff",
        "self_signup": True,
        "home": "/station",
    },
    "admin": {
        "label": "Platform Admin",
        "platform": "staff",
        "self_signup": False,
        "home": "/rules",
    },
}

LEGACY_ROLE_MAP = {
    "service_center": "mechanic",
}


def normalize_legacy_role(role: str | None) -> str | None:
    if role is None:
        return None
    return LEGACY_ROLE_MAP.get(role, role)


def is_registered_role(role: str | None) -> bool:
    normalized = normalize_legacy_role(role)
    return normalized in ROLE_META


def is_staff_role(role: str | None) -> bool:
    normalized = normalize_legacy_role(role)
    return normalized in STAFF_ROLES


def get_role_meta(role: str | None) -> dict[str, object] | None:
    return ROLE_META.get(normalize_legacy_role(role))


def validate_role_for_client(role: str, client: str | None) -> str:
    normalized = normalize_legacy_role(role)
    meta = ROLE_META.get(normalized)
    if meta is None or not meta["self_signup"]:
        raise HTTPException(
            status_code=422,
            detail="Invalid role for self sign-up",
        )
    if client is not None:
        expected_platform = CLIENT_PLATFORMS.get(client)
        if expected_platform is None:
            raise HTTPException(status_code=422, detail="Invalid client")
        if meta["platform"] != expected_platform:
            raise HTTPException(
                status_code=422,
                detail="Role cannot be used with this app",
            )
    return normalized


def validate_signup_role(role: str | None, client: str | None = None) -> str:
    if role is None:
        raise HTTPException(status_code=422, detail="Role is required")
    return validate_role_for_client(role, client)


def resolve_assigned_role(
    existing_role: str | None,
    requested_role: str | None,
    client: str | None = None,
) -> str:
    if not existing_role or existing_role == "pending":
        if requested_role is not None:
            return validate_signup_role(requested_role, client)
        if client == "staff_web":
            raise HTTPException(
                status_code=422,
                detail="Role is required for staff accounts",
            )
        return "ev_owner"

    normalized = normalize_legacy_role(existing_role)
    if normalized not in ROLE_META:
        raise HTTPException(
            status_code=403,
            detail="Account role is not supported",
        )
    if requested_role is not None:
        requested = normalize_legacy_role(requested_role)
        if requested != normalized:
            raise HTTPException(
                status_code=409,
                detail="Role cannot be changed after signup",
            )
    return normalized


def require_role(
    connection,
    user_id: int,
    allowed_roles: Iterable[str],
):
    allowed = {
        normalize_legacy_role(role)
        for role in allowed_roles
    }
    row = connection.execute(
        """
        SELECT users.id, users.is_active, profiles.role
        FROM users
        JOIN profiles ON profiles.user_id = users.id
        WHERE users.id = %s
        """,
        (user_id,),
    ).fetchone()
    normalized_role = normalize_legacy_role(row["role"]) if row else None
    if (
        not row
        or not row["is_active"]
        or normalized_role not in allowed
    ):
        raise HTTPException(
            status_code=403,
            detail="Active account with a permitted role required",
        )
    return {**row, "role": normalized_role}
