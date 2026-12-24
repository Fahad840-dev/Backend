from app.api.auth import get_current_user
from app.core.database import get_connection
from app.main import app

STAFF_ROLES = (
    "mechanic",
    "partner",
    "roadside_partner",
    "station_operator",
)


def set_token(uid: str, email: str) -> None:
    app.dependency_overrides[get_current_user] = lambda: {
        "uid": uid,
        "email": email,
        "email_verified": True,
    }


def test_health_and_root(client):
    assert client.get("/").status_code == 200
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "healthy"}


def test_legacy_local_auth_endpoints_removed(client):
    assert client.post("/auth/register", json={}).status_code == 404
    assert client.post("/auth/login", json={}).status_code == 404


def test_cors_allows_expo_web_origin(client):
    response = client.options(
        "/health",
        headers={
            "Origin": "http://localhost:8081",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:8081"


def test_sync_sets_role_once_then_locks_it(client, as_user):
    profile = as_user("uid-1", "owner@example.com", role="ev_owner", name="Owner One")
    assert profile["role"] == "ev_owner"
    assert profile["full_name"] == "Owner One"

    set_token("uid-1", "owner@example.com")
    locked = client.post(
        "/auth/sync",
        json={"role": "mechanic", "client": "owner_app"},
    )
    assert locked.status_code == 409

    repeat = client.post(
        "/auth/sync",
        json={"role": "ev_owner", "client": "owner_app"},
    )
    assert repeat.status_code == 200
    assert repeat.json()["role"] == "ev_owner"
    assert repeat.json()["full_name"] == "Owner One"


def test_staff_signup_supports_doc_roles(client):
    for index, role in enumerate(STAFF_ROLES):
        uid = f"staff-{index}"
        email = f"{role}@example.com"
        set_token(uid, email)
        response = client.post(
            "/auth/sync",
            json={
                "full_name": f"{role} user",
                "role": role,
                "client": "staff_web",
            },
        )
        assert response.status_code == 200, response.text
        assert response.json()["role"] == role


def test_invalid_or_invite_only_role_rejected(client):
    set_token("uid-invalid", "invalid@example.com")
    assert client.post(
        "/auth/sync", json={"role": "superuser", "client": "staff_web"}
    ).status_code == 422

    set_token("uid-admin", "admin@example.com")
    assert client.post(
        "/auth/sync", json={"role": "admin", "client": "staff_web"}
    ).status_code == 422

    set_token("uid-owner-client", "owner-client@example.com")
    assert client.post(
        "/auth/sync", json={"role": "mechanic", "client": "owner_app"}
    ).status_code == 422

    set_token("uid-staff-client", "staff-client@example.com")
    assert client.post(
        "/auth/sync", json={"role": "ev_owner", "client": "staff_web"}
    ).status_code == 422


def test_staff_client_requires_role_and_owner_client_defaults(client):
    set_token("uid-staff-norole", "staff-norole@example.com")
    missing = client.post("/auth/sync", json={"client": "staff_web"})
    assert missing.status_code == 422

    set_token("uid-owner-default", "owner-default@example.com")
    defaulted = client.post("/auth/sync", json={"client": "owner_app"})
    assert defaulted.status_code == 200
    assert defaulted.json()["role"] == "ev_owner"


def test_wrong_platform_existing_role_still_returns_profile(client, as_user):
    as_user("uid-owner", "owner@example.com", role="ev_owner", name="Owner")
    set_token("uid-owner", "owner@example.com")
    owner_on_web = client.post("/auth/sync", json={"client": "staff_web"})
    assert owner_on_web.status_code == 200
    assert owner_on_web.json()["role"] == "ev_owner"

    set_token("uid-mech", "mech@example.com")
    assert client.post(
        "/auth/sync",
        json={"role": "mechanic", "client": "staff_web"},
    ).status_code == 200
    staff_on_app = client.post("/auth/sync", json={"client": "owner_app"})
    assert staff_on_app.status_code == 200
    assert staff_on_app.json()["role"] == "mechanic"


def test_legacy_service_center_role_is_mapped_to_mechanic(client, as_user):
    profile = as_user(
        "uid-legacy", "legacy@example.com", role="service_center", name="Legacy"
    )
    assert profile["role"] == "mechanic"


def test_unknown_stored_role_is_forbidden(client, as_user):
    as_user("uid-legacy-role", "legacy-role@example.com", role="ev_owner", name="Old")
    with get_connection() as connection:
        connection.execute(
            "UPDATE profiles SET role = 'staff' WHERE user_id = 1"
        )
        connection.commit()
    set_token("uid-legacy-role", "legacy-role@example.com")
    response = client.post("/auth/sync", json={"client": "owner_app"})
    assert response.status_code == 403


def test_implicit_profile_starts_pending(client):
    set_token("uid-implicit", "implicit@example.com")
    assert client.get("/vehicles").status_code == 200
    with get_connection() as connection:
        row = connection.execute(
            "SELECT role FROM profiles WHERE user_id = 1"
        ).fetchone()
    assert row["role"] == "pending"

    set_token("uid-implicit", "implicit@example.com")
    assert client.post(
        "/auth/sync", json={"client": "staff_web"}
    ).status_code == 422
    set_token("uid-implicit", "implicit@example.com")
    signed_up = client.post(
        "/auth/sync",
        json={"role": "roadside_partner", "client": "staff_web"},
    )
    assert signed_up.status_code == 200
    assert signed_up.json()["role"] == "roadside_partner"


def test_preferred_language_updates_and_validates(client, as_user):
    profile = as_user("uid-lang", "lang@example.com", role="ev_owner", name="Lang")
    assert profile["preferred_language"] == "en"

    set_token("uid-lang", "lang@example.com")
    updated = client.post("/auth/sync", json={"preferred_language": "ur"})
    assert updated.status_code == 200
    assert updated.json()["preferred_language"] == "ur"

    set_token("uid-lang", "lang@example.com")
    invalid = client.post("/auth/sync", json={"preferred_language": "fr"})
    assert invalid.status_code == 422


def test_resolve_local_user_id_race_keeps_requested_role(client, as_user):
    as_user("uid-2", "racer@example.com", role="partner", name="Racer")
    owned = client.get("/vehicles")
    assert owned.status_code == 200
    assert owned.json() == []

    set_token("uid-2", "racer@example.com")
    synced = client.post("/auth/sync", json={"role": "partner"})
    assert synced.status_code == 200
    assert synced.json()["role"] == "partner"


def test_malformed_bearer_token_returns_401(client):
    for token in ("not-a-token", "a.b.c"):
        response = client.get(
            "/auth/me",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 401, response.text
