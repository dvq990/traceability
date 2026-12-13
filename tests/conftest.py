from __future__ import annotations

import dataclasses

import pytest
from fastapi.testclient import TestClient

from sovuon import config
from sovuon.api import create_app
from sovuon.seed import seed

IMPORTER = {
    "contract_no": "HD-2026-118",
    "importer_name": "Kaffee Import GmbH (mẫu)",
    "importer_address": "Musterstraße 1, 20457 Hamburg",
    "importer_email": "eudr@example.com",
    "importer_country": "DE",
    "description": "Cà phê Robusta nhân xanh, chưa rang, chưa khử caffeine",
}


@pytest.fixture()
def settings(tmp_path):
    return dataclasses.replace(config.load(), db_path=str(tmp_path / "test.db"))


@pytest.fixture()
def client(settings):
    seed(settings)
    return TestClient(create_app(settings))


def login(client: TestClient, phone: str, pin: str) -> dict:
    r = client.post("/api/login", json={"phone": phone, "pin": pin})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture()
def h1(client):
    return login(client, "0905555101", "1111")


@pytest.fixture()
def h2(client):
    return login(client, "0905555102", "1111")


@pytest.fixture()
def h3(client):
    return login(client, "0905555103", "1111")


@pytest.fixture()
def agent(client):
    return login(client, "0905555201", "2222")


@pytest.fixture()
def exporter(client):
    return login(client, "0905555301", "3333")


@pytest.fixture()
def sha(client):
    return client.get("/api/privacy/notice").json()["sha256"]


def open_tickets(client, headers):
    return [t for t in client.get("/api/tickets", headers=headers).json() if t["status"] == "open"]


@pytest.fixture()
def ready_lot(client, h1, agent, exporter):
    """A purchase lot that passes all 7 groups: H2's seeded receipt plus H1's open ticket, received."""
    code = open_tickets(client, h1)[0]["code"]
    rec = client.post(
        "/api/receipts", headers=agent, json={"client_id": "r-h1", "ticket_code": code, "kg": 2380}
    ).json()
    assert rec["eu_eligible"] == 1, rec
    lot = client.post(
        "/api/lots", headers=exporter, json={"name": "Nguyên liệu 1", "receipt_ids": ["PN-0001", rec["id"]]}
    ).json()
    assert lot["ok"], lot
    return lot  # 8950 + 2380 = 11330 kg


@pytest.fixture()
def batch(client, exporter, ready_lot):
    r = client.post(
        "/api/batches",
        headers=exporter,
        json={
            "name": "Mẻ sàng 1",
            "lot_ids": [ready_lot["lot_id"]],
            "input_kg": 11300,
            "byproduct_kg": 600,
            "outputs": [{"grade": "R1 S18", "kg": 6000}, {"grade": "R2 S13", "kg": 4500}],
        },
    )
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture()
def shipment(client, exporter, batch):
    out = batch["outputs"][0]
    r = client.post(
        "/api/shipments",
        headers=exporter,
        json=IMPORTER | {"items": [{"output_id": out["id"], "kg": 6000}], "container_no": "TGHU 123456-7"},
    )
    assert r.status_code == 200, r.text
    return r.json()
