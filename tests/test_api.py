from __future__ import annotations

from sovuon import eudr

SEASON = "2026/27"


def open_ticket(client, headers, code_prefix=None):
    tickets = client.get("/api/tickets", headers=headers).json()
    return [t for t in tickets if t["status"] == "open"]


def test_wrong_pin_is_rejected(client):
    assert client.post("/api/login", json={"phone": "0905555101", "pin": "0000"}).status_code == 401


def test_farmer_sees_only_own_household(client, h1, h3):
    t3 = open_ticket(client, h3)[0]["code"]
    assert client.get(f"/api/tickets/{t3}", headers=h1).status_code == 403
    assert [h["id"] for h in client.get("/api/households", headers=h1).json()] == ["H1"]
    assert client.post("/api/households/H3/consent", headers=h1, json={"given": True}).status_code == 403


def test_resending_a_plot_after_a_dropped_connection_does_not_duplicate(client, h1):
    body = {
        "client_id": "phone-uuid-1",
        "name": "Vườn mới",
        "declared_ha": 0.6,
        "geom_type": "Point",
        "coordinates": [108.046012, 12.707531],
        "gps_accuracy_m": 4,
    }
    first = client.post("/api/plots", headers=h1, json=body).json()
    second = client.post("/api/plots", headers=h1, json=body).json()
    assert first["id"] == second["id"]
    assert len(client.get("/api/plots", headers=h1).json()) == 3


def test_agent_records_on_behalf_and_source_is_marked(client, agent):
    r = client.post(
        "/api/households",
        headers=agent,
        json={"client_id": "x1", "name": "Hộ mẫu", "commune": "Xã Ea Tu", "province": "Đắk Lắk"},
    ).json()
    p = client.post(
        "/api/plots",
        headers=agent,
        json={
            "client_id": "x2",
            "household_id": r["id"],
            "name": "Rẫy",
            "declared_ha": 1.0,
            "geom_type": "Point",
            "coordinates": [108.047711, 12.709913],
        },
    ).json()
    assert p["source"] == "gps-by-agent"


def test_full_flow_to_a_valid_eu_geojson_package(client, h1, agent, exporter):
    code = open_ticket(client, h1)[0]["code"]
    ticket = client.get(f"/api/tickets/{code}", headers=agent).json()
    assert not [i for i in ticket["issues"] if i["level"] == "bad"]
    rec = client.post(
        "/api/receipts",
        headers=agent,
        json={"client_id": "r-1", "ticket_code": code, "kg": 2380, "moisture": 13.0},
    ).json()
    assert rec["eu_eligible"] == 1
    lot = client.post(
        "/api/lots", headers=exporter, json={"name": "Container 1", "receipt_ids": ["PN-0001", rec["id"]]}
    ).json()
    assert lot["ok"], lot
    assert {g["group"] for g in lot["groups"]} >= {"Khối lượng", "Tọa độ thửa", "Thời gian thu hoạch"}
    r = client.get(f"/api/lots/{lot['lot_id']}/geojson", headers=exporter)
    assert r.status_code == 200
    fc = r.json()
    assert eudr.validate_eu_geojson(fc) == []
    for f in fc["features"]:
        assert "ProducerName" not in f["properties"]
        assert f["properties"]["ProducerCountry"] == "VN"
        if f["geometry"]["type"] == "Point":
            assert isinstance(f["properties"]["Area"], float)
        else:
            ring = f["geometry"]["coordinates"][0]
            assert ring[0] == ring[-1] and len(ring) >= 4
    log = client.get("/api/households/H1/access-log", headers=h1).json()
    assert any(a["action"].startswith("xuất gói tọa độ") for a in log)
    assert any(a["action"] == "nhận hàng" for a in log)


def test_deforestation_and_no_consent_keep_coffee_out_of_the_eu_stream(client, h3, agent, exporter):
    code = open_ticket(client, h3)[0]["code"]
    rec = client.post(
        "/api/receipts", headers=agent, json={"client_id": "r-3", "ticket_code": code, "kg": 1780}
    ).json()
    assert rec["eu_eligible"] == 0
    codes = {i["code"] for i in rec["reasons"]}
    assert {"NO_CONSENT", "PLOT_NOT_READY"} <= codes
    r = client.post("/api/lots", headers=exporter, json={"name": "x", "receipt_ids": [rec["id"]]})
    assert r.status_code == 422


def test_selling_more_than_the_plot_can_grow_blocks_the_export(client, h1, agent, exporter):
    big = client.post(
        "/api/tickets",
        headers=h1,
        json={"client_id": "t-big", "plot_ids": ["H1-T1"], "season": SEASON, "kg": 6000},
    ).json()
    assert any(i["code"] == "OVER_YIELD" for i in big["issues"])
    rec = client.post(
        "/api/receipts", headers=agent, json={"client_id": "r-big", "ticket_code": big["code"], "kg": 6000}
    ).json()
    lot = client.post("/api/lots", headers=exporter, json={"name": "y", "receipt_ids": [rec["id"]]}).json()
    assert not lot["ok"]
    assert client.get(f"/api/lots/{lot['lot_id']}/geojson", headers=exporter).status_code == 409


def test_withdrawn_consent_fails_the_identity_group(client, exporter):
    h2 = client.post("/api/login", json={"phone": "0905555102", "pin": "1111"}).json()["token"]
    client.post(
        "/api/households/H2/consent", headers={"Authorization": f"Bearer {h2}"}, json={"given": False}
    )
    lot = client.post("/api/lots", headers=exporter, json={"name": "z", "receipt_ids": ["PN-0001"]}).json()
    ident = next(g for g in lot["groups"] if g["group"] == "Định danh, đồng ý")
    assert not ident["ok"]


def test_a_receipt_cannot_be_taken_twice(client, h1, agent):
    code = open_ticket(client, h1)[0]["code"]
    client.post("/api/receipts", headers=agent, json={"client_id": "a", "ticket_code": code, "kg": 100})
    r = client.post("/api/receipts", headers=agent, json={"client_id": "b", "ticket_code": code, "kg": 100})
    assert r.status_code == 409


def test_harvest_dates_must_be_in_order(client, h1):
    r = client.post(
        "/api/harvests",
        headers=h1,
        json={
            "client_id": "hx",
            "plot_id": "H1-T1",
            "season": SEASON,
            "date_from": "2026-12-10",
            "date_to": "2026-11-01",
            "est_kg": 10,
        },
    )
    assert r.status_code == 422


def test_recheck_records_the_forest_layer_version(client, h1):
    p = client.post("/api/plots/H1-T1/recheck", headers=h1).json()
    assert p["forest_layer"].startswith("sample-forest-loss")


def test_geojson_validator_catches_common_errors():
    bad = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"Area": "3"},
                "geometry": {"type": "Point", "coordinates": [108.1, 12.7]},
            },
            {
                "type": "Feature",
                "properties": {},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[108.1, 12.7], [108.2, 12.7], [108.2, 12.8]]],
                },
            },
            {
                "type": "Feature",
                "properties": {"farmer": "x"},
                "geometry": {"type": "Point", "coordinates": [108.1234567, 12.7]},
            },
            {
                "type": "Feature",
                "properties": {},
                "geometry": {"type": "LineString", "coordinates": [[108.1, 12.7], [108.2, 12.7]]},
            },
        ],
    }
    errors = " ".join(eudr.validate_eu_geojson(bad))
    for expected in (
        "Area must be a number",
        "first equal to last",
        "more than 6 decimals",
        "ignored",
        "not accepted",
    ):
        assert expected in errors
