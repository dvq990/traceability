"""Processing batches and export shipments: segregation, no overselling, and the package for the importer."""

from __future__ import annotations

import hashlib
import json

from conftest import IMPORTER

from sovuon import eudr


def test_batch_cannot_weigh_in_more_than_was_bought(client, exporter, ready_lot):
    r = client.post(
        "/api/batches",
        headers=exporter,
        json={
            "name": "x",
            "lot_ids": [ready_lot["lot_id"]],
            "input_kg": 12500,  # bought 11330
            "outputs": [{"grade": "R1", "kg": 12000}],
        },
    )
    assert r.status_code == 422 and "trộn" in r.json()["detail"]


def test_batch_output_cannot_exceed_input(client, exporter, ready_lot):
    r = client.post(
        "/api/batches",
        headers=exporter,
        json={
            "name": "x",
            "lot_ids": [ready_lot["lot_id"]],
            "input_kg": 11300,
            "byproduct_kg": 500,
            "outputs": [{"grade": "R1", "kg": 11000}],
        },
    )
    assert r.status_code == 422


def test_a_purchase_lot_goes_into_one_batch_only(client, exporter, batch, ready_lot):
    r = client.post(
        "/api/batches",
        headers=exporter,
        json={
            "name": "x",
            "lot_ids": [ready_lot["lot_id"]],
            "input_kg": 100,
            "outputs": [{"grade": "R1", "kg": 90}],
        },
    )
    assert r.status_code == 422 and "mẻ chế biến khác" in r.json()["detail"]


def test_high_loss_is_a_warning_not_a_block(client, exporter, ready_lot):
    r = client.post(
        "/api/batches",
        headers=exporter,
        json={
            "name": "x",
            "lot_ids": [ready_lot["lot_id"]],
            "input_kg": 11300,
            "outputs": [{"grade": "R1", "kg": 9000}],
        },
    )
    assert r.status_code == 200
    assert any("Hao hụt" in w for w in r.json()["warnings"])


def test_shipment_cannot_take_more_than_the_batch_produced(client, exporter, batch):
    out = batch["outputs"][0]  # 6000 kg R1 S18
    ok = client.post(
        "/api/shipments", headers=exporter, json=IMPORTER | {"items": [{"output_id": out["id"], "kg": 4000}]}
    )
    assert ok.status_code == 200
    over = client.post(
        "/api/shipments", headers=exporter, json=IMPORTER | {"items": [{"output_id": out["id"], "kg": 2500}]}
    )
    assert over.status_code == 422 and "chỉ còn 2.000 kg" in over.json()["detail"]


def test_shipment_needs_importer_identity(client, exporter, batch):
    out = batch["outputs"][0]
    r = client.post(
        "/api/shipments",
        headers=exporter,
        json=IMPORTER | {"importer_email": "not-an-email", "items": [{"output_id": out["id"], "kg": 10}]},
    )
    assert r.status_code == 422
    r = client.post(
        "/api/shipments",
        headers=exporter,
        json=IMPORTER | {"importer_country": "Germany", "items": [{"output_id": out["id"], "kg": 10}]},
    )
    assert r.status_code == 422


def test_shipment_passes_seven_groups_with_harvest_period(shipment):
    check = shipment["check"]
    assert check["ok"], check
    assert check["kg"] == 6000
    assert check["harvest_from"] == "2026-10-20" and check["harvest_to"] == "2026-12-15"
    ident = next(g for g in check["groups"] if g["group"] == "Định danh, đồng ý")
    assert "Kaffee Import" in ident["summary"]


def test_geojson_package_is_valid_has_no_names_and_is_recorded_as_a_transfer(client, exporter, h1, shipment):
    sid = shipment["id"]
    r = client.post(f"/api/shipments/{sid}/geojson", headers=exporter)
    assert r.status_code == 200
    fc = r.json()
    assert eudr.validate_eu_geojson(fc) == []
    assert len(fc["features"]) == 2  # H1-T1 point, H2-T1 polygon
    for f in fc["features"]:
        assert set(f["properties"]) <= {"ProducerCountry", "ProductionPlace", "Area"}
    digest = hashlib.sha256(json.dumps(fc, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    assert r.headers["x-sha256"] == digest
    reg = client.get("/api/privacy/register", headers=exporter).json()
    t = reg["transfers"][0]
    assert (
        t["recipient_country"] == "DE" and t["households"] == 2 and t["plots"] == 2 and t["sha256"] == digest
    )
    assert reg["ctia_due_by"] is not None
    log = client.get("/api/households/H1/access-log", headers=h1).json()
    assert any("gửi tọa độ thửa cho Kaffee Import" in a["action"] for a in log)
    dossier = client.get(f"/api/shipments/{sid}/dossier", headers=exporter).json()
    assert dossier["ready"] and dossier["operator_information"]["geolocation"]["sha256"] == digest
    assert dossier["operator_information"]["net_mass_kg"] == 6000
    assert "Nguyễn Văn An" not in json.dumps(dossier, ensure_ascii=False)


def test_withdrawn_consent_blocks_the_package(client, exporter, h2, shipment):
    client.post("/api/households/H2/consent", headers=h2, json={"given": False})
    r = client.post(f"/api/shipments/{shipment['id']}/geojson", headers=exporter)
    assert r.status_code == 409
    assert client.get("/api/privacy/register", headers=exporter).json()["transfers"] == []


def test_shipping_sets_five_year_retention_and_dds_is_stored(client, exporter, shipment):
    sid = shipment["id"]
    client.post(
        f"/api/shipments/{sid}/dds",
        headers=exporter,
        json={"reference": "26DEXXXXXX1234", "verification": "AB12CD34"},
    )
    s = client.post(f"/api/shipments/{sid}/ship", headers=exporter).json()
    assert s["status"] == "shipped" and s["dds_reference"] == "26DEXXXXXX1234"
    assert int(s["retain_until"][:4]) - int(s["shipped_at"][:4]) == 5
    assert client.post(f"/api/shipments/{sid}/ship", headers=exporter).status_code == 409


def test_trace_goes_from_shipment_to_receipts_without_names(client, exporter, shipment):
    tr = client.get(f"/api/shipments/{shipment['id']}/trace", headers=exporter).json()
    lot = tr[0]["lots"][0]
    assert {r["id"] for r in lot["receipts"]} == {"PN-0001", "PN-0002"}
    assert lot["households"] == ["H1", "H2"]


def test_only_the_exporter_can_ship_or_send_coordinates(client, agent, h1, shipment):
    for h in (agent, h1):
        assert client.post(f"/api/shipments/{shipment['id']}/geojson", headers=h).status_code == 403
        assert client.post("/api/batches", headers=h, json={}).status_code in (403, 422)
