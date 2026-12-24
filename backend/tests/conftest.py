import os

import pytest

os.environ.setdefault(
    "DATABASE_URL",
    os.environ.get(
        "TEST_DATABASE_URL",
        "postgresql://evcare:evcare@localhost:5432/evcare_pytest",
    ),
)

from fastapi.testclient import TestClient  # noqa: E402

from app.api.auth import get_current_user  # noqa: E402
from app.core.database import get_connection  # noqa: E402
from app.core.migrations import run_migrations  # noqa: E402
from app.main import app  # noqa: E402

TABLES = (
    "native_handoff_codes, app_sessions, tracking_sessions, charging_stations, "
    "device_tokens, partner_requests, partner_garage_services, "
    "partner_garages, mechanic_requests, emergency_requests, "
    "service_issues, ev_vehicles, oauth_accounts, profiles, users"
)


@pytest.fixture(scope="session", autouse=True)
def migrated_database():
    run_migrations()


@pytest.fixture(autouse=True)
def clean_database():
    with get_connection() as conn:
        conn.execute(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE")
        conn.commit()
    yield
    app.dependency_overrides.clear()


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def as_user(client):
    def _as_user(
        uid: str,
        email: str,
        role: str | None = None,
        name: str | None = None,
    ):
        token_user = {
            "uid": uid,
            "email": email,
            "email_verified": True,
        }
        if name:
            token_user["name"] = name
        app.dependency_overrides[get_current_user] = lambda: token_user
        payload = {}
        if role:
            payload["role"] = role
        if name:
            payload["full_name"] = name
        response = client.post("/auth/sync", json=payload)
        assert response.status_code == 200, response.text
        return response.json()

    return _as_user
