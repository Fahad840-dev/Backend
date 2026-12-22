def test_mechanic_request_flow(client, as_user):
    as_user("owner-1", "owner@example.com", role="ev_owner", name="Ayesha Owner")
    as_user("mech-1", "mech@example.com", role="mechanic", name="Bilal Mechanic")
    as_user("owner-1", "owner@example.com", role="ev_owner", name="Ayesha Owner")

    mechanics = client.get("/mechanic-requests/mechanics")
    assert mechanics.status_code == 200
    assert mechanics.json() == [
        {"id": 2, "full_name": "Bilal Mechanic", "phone": None}
    ]

    created = client.post(
        "/mechanic-requests/",
        json={
            "mechanic_id": 2,
            "vehicle_name": "MG ZS EV",
            "problem_description": "Charging port is loose",
        },
    )
    assert created.status_code == 201, created.text
    request_id = created.json()["request_id"]

    as_user("mech-1", "mech@example.com", role="mechanic", name="Bilal Mechanic")
    pending = client.get("/mechanic-requests/mechanic/2")
    assert pending.status_code == 200
    assert pending.json()[0]["owner_name"] == "Ayesha Owner"

    as_user("mech-other", "other@example.com", role="mechanic", name="Other Mech")
    assert client.get("/mechanic-requests/mechanic/2").status_code == 403
    assert client.patch(
        f"/mechanic-requests/{request_id}/decision",
        json={"decision": "accepted"},
    ).status_code == 404

    as_user("mech-1", "mech@example.com", role="mechanic", name="Bilal Mechanic")
    accepted = client.patch(
        f"/mechanic-requests/{request_id}/decision",
        json={"decision": "accepted"},
    )
    assert accepted.status_code == 200
    assert accepted.json()["status"] == "accepted"

    started = client.patch(
        f"/mechanic-requests/{request_id}/status",
        json={"status": "in_progress"},
    )
    assert started.status_code == 200

    completed = client.patch(
        f"/mechanic-requests/{request_id}/status",
        json={"status": "completed"},
    )
    assert completed.status_code == 200

    as_user("owner-1", "owner@example.com", role="ev_owner", name="Ayesha Owner")
    owner_view = client.get("/mechanic-requests/owner/1")
    assert owner_view.status_code == 200
    assert owner_view.json()[0]["status"] == "completed"
    assert owner_view.json()[0]["mechanic_name"] == "Bilal Mechanic"


def test_partner_matching_flow(client, as_user):
    as_user("owner-1", "owner@example.com", role="ev_owner", name="Ayesha Owner")
    as_user("partner-1", "partner@example.com", role="partner", name="Sara Partner")

    as_user("partner-1", "partner@example.com", role="partner", name="Sara Partner")
    garage = client.post(
        "/partner-matching/garage",
        json={
            "garage_name": "Green Drive Garage",
            "description": "EV specialists",
            "phone": "03001112222",
            "address": "12 Main Boulevard",
            "location": "Lahore",
            "latitude": 31.52,
            "longitude": 74.35,
            "services": ["battery", "charging"],
        },
    )
    assert garage.status_code == 201, garage.text
    assert garage.json()["services"] == ["battery", "charging"]

    duplicate = client.post(
        "/partner-matching/garage",
        json={
            "garage_name": "Another",
            "phone": "03001112222",
            "address": "12 Main Boulevard",
            "location": "Lahore",
            "services": ["battery"],
        },
    )
    assert duplicate.status_code == 409

    as_user("owner-1", "owner@example.com", role="ev_owner", name="Ayesha Owner")
    issue = client.post(
        "/issues",
        json={
            "title": "Battery balancing",
            "category": "battery",
            "description": "Pack needs cell balancing",
            "offer_pkr": 5000,
            "location": "Lahore",
        },
    )
    issue_id = issue.json()["id"]

    matched = client.post(f"/partner-matching/issues/{issue_id}/match")
    assert matched.status_code == 200, matched.text
    assert matched.json()["total_matches"] == 1
    partner_request_id = client.get("/issues").json()[0]["id"]
    assert partner_request_id == issue_id

    as_user("partner-1", "partner@example.com", role="partner", name="Sara Partner")
    dashboard = client.get("/partner-matching/dashboard")
    assert dashboard.status_code == 200, dashboard.text
    assert dashboard.json()["total_requests"] == 1
    assert dashboard.json()["garage"]["is_available"] is True
    request_id = dashboard.json()["requests"][0]["request_id"]

    no_route = client.get("/partner-matching/requests")
    assert no_route.status_code == 404

    accepted = client.patch(
        f"/partner-matching/requests/{request_id}/decision",
        json={"decision": "accepted"},
    )
    assert accepted.status_code == 200

    located = client.patch(
        f"/partner-matching/requests/{request_id}/location",
        json={"latitude": 31.53, "longitude": 74.36},
    )
    assert located.status_code == 200

    started = client.patch(
        f"/partner-matching/requests/{request_id}/status",
        json={"status": "in_progress"},
    )
    assert started.status_code == 200

    completed = client.patch(
        f"/partner-matching/requests/{request_id}/status",
        json={"status": "completed"},
    )
    assert completed.status_code == 200

    unavailable = client.patch(
        "/partner-matching/garage/availability",
        json={"is_available": False},
    )
    assert unavailable.status_code == 200
    assert unavailable.json()["is_available"] is False
