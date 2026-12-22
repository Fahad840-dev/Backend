def test_tracking_lifecycle(client, as_user):
    owner = as_user("owner-1", "owner@example.com", role="ev_owner", name="Owner")
    provider = as_user("prov-1", "prov@example.com", role="mechanic", name="Provider")

    # Create session
    res = client.post(
        "/tracking/sessions",
        json={
            "job_type": "mechanic",
            "job_id": 10,
            "provider_id": provider["id"],
            "owner_id": owner["id"],
            "destination_lat": 31.52,
            "destination_lng": 74.35
        }
    )
    assert res.status_code == 200, res.text
    session_id = res.json()["session_id"]
    assert res.json()["status"] == "assigned"

    # Start journey by provider
    as_user("prov-1", "prov@example.com", role="mechanic", name="Provider")
    start_res = client.post(f"/tracking/sessions/{session_id}/start")
    assert start_res.status_code == 200, start_res.text
    assert start_res.json()["status"] == "en_route"

    # Update location
    loc_res = client.patch(
        f"/tracking/sessions/{session_id}/location",
        json={"latitude": 31.51, "longitude": 74.34, "accuracy_m": 5.0}
    )
    assert loc_res.status_code == 200, loc_res.text

    # Get session
    get_res = client.get(f"/tracking/sessions/{session_id}")
    assert get_res.status_code == 200
    assert get_res.json()["status"] == "en_route"

    # Stop session
    stop_res = client.post(f"/tracking/sessions/{session_id}/stop")
    assert stop_res.status_code == 200
    assert stop_res.json()["status"] == "completed"
