from __future__ import annotations

import dataclasses

import pytest
from fastapi.testclient import TestClient

from sovuon import config
from sovuon.api import create_app
from sovuon.seed import seed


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
def h3(client):
    return login(client, "0905555103", "1111")


@pytest.fixture()
def agent(client):
    return login(client, "0905555201", "2222")


@pytest.fixture()
def exporter(client):
    return login(client, "0905555301", "3333")
