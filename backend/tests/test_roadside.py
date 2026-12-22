def test_roadside_dispatch_flow(client, as_user):
    owner = as_user("owner-1", "owner@example.com", role="ev_owner", name="Owner")
    partner1 = as_user("part-1", "part1@example.com", role="roadside_partner", name="Partner One")

    # Create emergency request as owner
    emergency = client.post(
        "/emergency",
        json={
            "emergency_type": "dead_battery",
            "latitude": 31.52,
            "longitude": 74.35,
            "notes": "Stuck on highway"
        }
    )
    assert emergency.status_code == 201
    emergency_id = emergency.json()["id"]

    # List requests as partner1
    reqs = client.get("/roadside/requests")
    assert reqs.status_code == 200
    data = reqs.json()
    assert len(data) == 1
    assert data[0]["id"] == emergency_id

    # Accept request
    accept = client.post(f"/roadside/requests/{emergency_id}/accept")
    assert accept.status_code == 200
    assert "session_id" in accept.json()

    # Another partner tries to accept -> 409
    as_user("part-2", "part2@example.com", role="roadside_partner", name="Partner Two")
    accept2 = client.post(f"/roadside/requests/{emergency_id}/accept")
    assert accept2.status_code == 409
