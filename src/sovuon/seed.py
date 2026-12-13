"""Demo data: three households, one agent, one exporter. All names, phones and documents are made up.

python -m sovuon.seed            # writes into SOVUON_DB (default sovuon.db)
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from . import config
from .api import create_app, create_user

SEASON = "2026/27"
DEMO_ACCOUNTS = [
    # phone, PIN, role, name, household
    ("0905555101", "1111", "farmer", "Nguyễn Văn An", "H1"),
    ("0905555102", "1111", "farmer", "H'Linh Mlô", "H2"),
    ("0905555103", "1111", "farmer", "Trần Thị Bình", "H3"),
    ("0905555201", "2222", "agent", "Đại lý Ea Tu", None),
    ("0905555301", "3333", "exporter", "Công ty XNK mẫu", None),
]


def seed(settings: config.Settings | None = None) -> None:
    settings = settings or config.load()
    app = create_app(settings)
    conn = app.state.conn
    if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
        print("Database already has users; nothing to do.")
        return
    agent_id = create_user(conn, "0905555201", "Đại lý Ea Tu", "agent", "2222")
    create_user(conn, "0905555301", "Công ty XNK mẫu", "exporter", "3333")
    conn.commit()

    c = TestClient(app)
    tok = c.post("/api/login", json={"phone": "0905555201", "pin": "2222"}).json()["token"]
    agent = {"Authorization": f"Bearer {tok}"}
    households = [
        ("H1", "Nguyễn Văn An", "0905555101", "Xã Hòa Thuận"),
        ("H2", "H'Linh Mlô", "0905555102", "Xã Ea Tu"),
        ("H3", "Trần Thị Bình", "0905555103", "Xã Hòa Phú"),
    ]
    for hid, name, phone, commune in households:
        r = c.post(
            "/api/households",
            headers=agent,
            json={
                "client_id": f"seed-{hid}",
                "name": name,
                "phone": phone,
                "commune": commune,
                "province": "Đắk Lắk",
            },
        )
        assert r.json()["id"] == hid
        create_user(conn, phone, name, "farmer", "1111", household_id=hid)
    conn.commit()

    def farmer(phone: str) -> dict:
        t = c.post("/api/login", json={"phone": phone, "pin": "1111"}).json()["token"]
        return {"Authorization": f"Bearer {t}"}

    f1, f2, f3 = farmer("0905555101"), farmer("0905555102"), farmer("0905555103")
    sha = c.get("/api/privacy/notice").json()["sha256"]
    for h, hid in ((f1, "H1"), (f2, "H2")):
        r = c.post(f"/api/households/{hid}/consent", headers=h, json={"given": True, "notice_sha256": sha})
        assert r.status_code == 200, r.text

    plots = [
        (
            f1,
            {
                "client_id": "seed-p1",
                "name": "Vườn sau nhà",
                "declared_ha": 1.2,
                "geom_type": "Point",
                "coordinates": [108.044613, 12.705842],
                "gps_accuracy_m": 6,
                "land_doc_type": "Giấy chứng nhận QSDĐ",
                "land_doc_no": "CS 051234",
            },
        ),
        (
            f1,
            {
                "client_id": "seed-p2",
                "name": "Rẫy suối",
                "declared_ha": 0.8,
                "geom_type": "Point",
                "coordinates": [108.0472, 12.7081],
                "source": "import",
            },
        ),
        (
            f2,
            {
                "client_id": "seed-p3",
                "name": "Rẫy lớn",
                "declared_ha": 5.1,
                "geom_type": "Polygon",
                "coordinates": [
                    [108.041874, 12.700512],
                    [108.044361, 12.700604],
                    [108.044493, 12.698597],
                    [108.041937, 12.698463],
                ],
                "gps_accuracy_m": 5,
                "land_doc_type": "Giấy chứng nhận QSDĐ",
                "land_doc_no": "CS 077810",
            },
        ),
        (
            f3,
            {
                "client_id": "seed-p4",
                "name": "Rẫy đồi",
                "declared_ha": 2.3,
                "geom_type": "Polygon",
                "coordinates": [
                    [108.053402, 12.704071],
                    [108.055104, 12.704163],
                    [108.055187, 12.702771],
                    [108.053488, 12.702650],
                ],
                "gps_accuracy_m": 7,
                "land_doc_type": "Giấy chứng nhận QSDĐ",
                "land_doc_no": "CS 090021",
            },
        ),
    ]
    for h, body in plots:
        c.post("/api/plots", headers=h, json=body)
    c.post(
        "/api/harvests",
        headers=f1,
        json={
            "client_id": "seed-h1",
            "plot_id": "H1-T1",
            "season": SEASON,
            "date_from": "2026-10-20",
            "date_to": "2026-12-10",
            "est_kg": 3000,
        },
    )
    c.post(
        "/api/harvests",
        headers=f2,
        json={
            "client_id": "seed-h2",
            "plot_id": "H2-T1",
            "season": SEASON,
            "date_from": "2026-10-25",
            "date_to": "2026-12-15",
            "est_kg": 15000,
        },
    )
    c.post(
        "/api/tickets",
        headers=f1,
        json={"client_id": "seed-t1", "plot_ids": ["H1-T1"], "season": SEASON, "kg": 2400},
    )
    t2 = c.post(
        "/api/tickets",
        headers=f2,
        json={"client_id": "seed-t2", "plot_ids": ["H2-T1"], "season": SEASON, "kg": 9000},
    ).json()
    c.post(
        "/api/tickets",
        headers=f3,
        json={"client_id": "seed-t3", "plot_ids": ["H3-T1"], "season": SEASON, "kg": 1800},
    )
    c.post(
        "/api/receipts",
        headers=agent,
        json={"client_id": "seed-r1", "ticket_code": t2["code"], "kg": 8950, "moisture": 12.8},
    )
    print(f"Seeded demo data into {settings.db_path} (agent user id {agent_id}).")
    for phone, pin, role, name, _ in DEMO_ACCOUNTS:
        print(f"  {role:9} {name:18} phone {phone}  PIN {pin}")


if __name__ == "__main__":
    seed()
