def test_vehicle_and_issue_isolation(client, as_user):
    as_user("owner-a", "a@example.com", role="ev_owner", name="Owner A")

    vehicle = client.post(
        "/vehicles",
        json={
            "model_name": "BYD Atto 3",
            "year": 2024,
            "plate_number": "LEA-1234",
            "battery_soh": 95,
            "range_km": 420,
            "location": "Lahore",
            "image_key": "byd-atto-3",
            "color_hex": "#00c389",
        },
    )
    assert vehicle.status_code == 201, vehicle.text
    vehicle_id = vehicle.json()["id"]
    assert vehicle.json()["health_label"] == "EXCELLENT"

    issue = client.post(
        "/issues",
        json={
            "vehicle_id": vehicle_id,
            "title": "Brake noise",
            "category": "brakes",
            "description": "Grinding noise while braking",
            "offer_pkr": 3000,
            "location": "Lahore",
        },
    )
    assert issue.status_code == 201, issue.text
    issue_id = issue.json()["id"]
    assert issue.json()["vehicle_name"] == "BYD Atto 3"
    assert issue.json()["status"] == "open"

    as_user("owner-b", "b@example.com", role="ev_owner", name="Owner B")
    assert client.get("/vehicles").json() == []
    assert client.get("/issues").json() == []
    assert client.delete(f"/vehicles/{vehicle_id}").status_code == 404
    assert client.delete(f"/issues/{issue_id}").status_code == 404

    as_user("owner-a", "a@example.com", role="ev_owner", name="Owner A")
    updated = client.patch(
        f"/issues/{issue_id}/status",
        json={"status": "resolved"},
    )
    assert updated.status_code == 200
    assert updated.json()["status"] == "resolved"

    assert client.delete(f"/issues/{issue_id}").status_code == 204
    assert client.delete(f"/vehicles/{vehicle_id}").status_code == 204


def test_issue_budget_validation(client, as_user):
    as_user("owner-a", "a@example.com", role="ev_owner")
    response = client.post(
        "/issues",
        json={
            "title": "Cheap brakes",
            "category": "brakes",
            "description": "Brake pads need replacement",
            "offer_pkr": 500,
        },
    )
    assert response.status_code == 422


def test_emergency_flow(client, as_user):
    as_user("owner-a", "a@example.com", role="ev_owner")
    created = client.post(
        "/emergency",
        json={
            "emergency_type": "dead_battery",
            "notes": "Car will not start",
            "latitude": 31.5204,
            "longitude": 74.3587,
            "accuracy_meters": 12.5,
            "contact_phone": "03001234567",
        },
    )
    assert created.status_code == 201, created.text
    request_id = created.json()["id"]
    assert created.json()["maps_url"].startswith("https://www.google.com/maps?q=")

    located = client.patch(
        f"/emergency/{request_id}/location",
        json={"latitude": 31.53, "longitude": 74.36},
    )
    assert located.status_code == 200
    assert located.json()["latitude"] == 31.53

    resolved = client.patch(
        f"/emergency/{request_id}/status",
        json={"status": "resolved"},
    )
    assert resolved.status_code == 200
    assert resolved.json()["status"] == "resolved"

    closed_update = client.patch(
        f"/emergency/{request_id}/location",
        json={"latitude": 31.54, "longitude": 74.37},
    )
    assert closed_update.status_code == 404

    assert client.get("/emergency").json()[0]["id"] == request_id
    assert client.delete(f"/emergency/{request_id}").status_code == 204
