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


def test_sync_creates_profile_and_updates_role(client, as_user):
    profile = as_user("uid-1", "owner@example.com", role="ev_owner", name="Owner One")
    assert profile["role"] == "ev_owner"
    assert profile["full_name"] == "Owner One"

    updated = as_user("uid-1", "owner@example.com", role="mechanic")
    assert updated["role"] == "mechanic"
    assert updated["full_name"] == "Owner One"


def test_resolve_local_user_id_race_keeps_requested_role(client, as_user):
    as_user("uid-2", "racer@example.com", role="partner", name="Racer")
    owned = client.get("/vehicles")
    assert owned.status_code == 200
    assert owned.json() == []

    synced = client.post("/auth/sync", json={"role": "partner"})
    assert synced.status_code == 200
    assert synced.json()["role"] == "partner"
