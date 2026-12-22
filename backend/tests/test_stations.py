def test_stations_crud(client, as_user):
    op = as_user("op-1", "op@example.com", role="station_operator", name="Operator")

    # Create station
    res = client.post(
        "/stations",
        json={
            "name": "FastCharge Hub",
            "address": "45 Mall Road",
            "city": "Lahore",
            "latitude": 31.55,
            "longitude": 74.33,
            "connector_types": ["CCS2", "Type 2"],
            "operating_hours": "24/7"
        }
    )
    assert res.status_code == 200, res.text
    station_id = res.json()["station_id"]

    # List mine
    mine = client.get("/stations/mine")
    assert mine.status_code == 200
    assert len(mine.json()) == 1
    assert mine.json()[0]["name"] == "FastCharge Hub"

    # List all with city filter
    all_stations = client.get("/stations?city=Lahore")
    assert all_stations.status_code == 200
    assert len(all_stations.json()) == 1
