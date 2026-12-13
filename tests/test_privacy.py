"""Personal data protection: notice and consent, data subject requests, access scope, sessions, retention."""

from __future__ import annotations

import datetime as dt

from conftest import login

from sovuon import privacy
from sovuon.api import create_user


def test_notice_is_public_and_says_what_goes_abroad_and_that_location_is_sensitive(client):
    n = client.get("/api/privacy/notice").json()
    text = n["text"]
    for must in ("nhạy cảm", "Liên minh châu Âu", "không", "5 năm", "2 ngày làm việc", "72 giờ", "rút lại"):
        assert must in text, must
    assert len(n["sha256"]) == 64


def test_consent_needs_the_current_notice_and_is_stored_with_its_hash(client, h3, sha):
    stale = client.post(
        "/api/households/H3/consent", headers=h3, json={"given": True, "notice_sha256": "old"}
    )
    assert stale.status_code == 409
    ok = client.post("/api/households/H3/consent", headers=h3, json={"given": True, "notice_sha256": sha})
    assert ok.json()["consent"] is True
    rec = client.get("/api/me", headers=h3).json()["household"]["consent_record"]
    assert rec["method"] == "app" and rec["notice_version"] == privacy.NOTICE_VERSION


def test_agent_recording_consent_must_cite_the_signed_paper_form(client, agent, sha):
    body = {"given": True, "notice_sha256": sha}
    assert client.post("/api/households/H3/consent", headers=agent, json=body).status_code == 422
    r = client.post(
        "/api/households/H3/consent",
        headers=agent,
        json=body | {"method": "paper", "evidence_ref": "PG-0042"},
    )
    assert r.status_code == 200


def test_withdrawal_is_recorded_as_a_completed_request(client, h1):
    client.post("/api/households/H1/consent", headers=h1, json={"given": False})
    reqs = client.get("/api/households/H1/requests", headers=h1).json()
    assert reqs[0]["kind"] == "withdraw" and reqs[0]["status"] == "done"


def test_agents_see_only_the_households_they_registered(client, settings, agent):
    other_id = create_user(client.app.state.conn, "0905555209", "Đại lý khác", "agent", "9999")
    client.app.state.conn.commit()
    other = login(client, "0905555209", "9999")
    assert client.get("/api/households", headers=other).json() == []
    assert client.get("/api/tickets?status=open", headers=other).json() == []
    assert client.get("/api/plots?household_id=H1", headers=other).status_code == 403
    assert client.get("/api/households/H1/access-log", headers=other).status_code == 403
    r = client.post(
        "/api/plots",
        headers=other,
        json={
            "household_id": "H1",
            "name": "x",
            "declared_ha": 1,
            "geom_type": "Point",
            "coordinates": [108.05, 12.7],
        },
    )
    assert r.status_code == 403
    assert other_id and len(client.get("/api/households", headers=agent).json()) == 3


def test_farmer_downloads_all_their_data(client, h1):
    r = client.get("/api/households/H1/export", headers=h1)
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    data = r.json()
    assert data["household"]["name"] == "Nguyễn Văn An"
    assert len(data["plots"]) == 2 and data["consents"][0]["notice_sha256"]
    assert any(q["kind"] == "access" for q in data["requests"])


def test_request_deadlines_follow_decree_356():
    friday = dt.date(2026, 12, 11)
    respond, due = privacy.deadlines("delete", friday)
    assert respond == "2026-12-15"  # two working days: Monday, Tuesday
    assert due == "2026-12-31"  # 20 days
    assert privacy.deadlines("correct", friday)[1] == "2026-12-21"
    assert privacy.deadlines("restrict", friday)[1] == "2026-12-26"


def test_deletion_of_unshipped_data_erases_the_household(client, h3, exporter):
    req = client.post(
        "/api/households/H3/requests", headers=h3, json={"client_id": "d1", "kind": "delete"}
    ).json()
    assert req["status"] == "open" and req["due_by"]
    done = client.post(f"/api/requests/{req['id']}/complete", headers=exporter, json={}).json()
    assert done["status"] == "done" and done["outcome"].startswith("Đã xóa")
    assert client.post("/api/login", json={"phone": "0905555103", "pin": "1111"}).status_code == 401
    conn = client.app.state.conn
    h = conn.execute("SELECT * FROM households WHERE id = 'H3'").fetchone()
    assert h["name"] == "(đã xóa)" and h["phone"] is None and h["deidentified_at"]
    p = conn.execute("SELECT * FROM plots WHERE household_id = 'H3'").fetchone()
    assert p["coordinates"] == "[]" and p["land_doc_no"] is None
    assert "H3" not in {x["id"] for x in client.get("/api/households", headers=exporter).json()}


def test_deletion_of_shipped_data_restricts_now_and_erases_after_retention(client, h1, exporter, shipment):
    sid = shipment["id"]
    client.post(f"/api/shipments/{sid}/ship", headers=exporter)
    req = client.post(
        "/api/households/H1/requests", headers=h1, json={"client_id": "d2", "kind": "delete"}
    ).json()
    done = client.post(f"/api/requests/{req['id']}/complete", headers=exporter, json={}).json()
    assert "Điều 14" in done["outcome"]
    me = client.get("/api/me", headers=h1).json()["household"]
    assert me["restricted"] and me["delete_after"]
    # restricted: nothing new may be recorded, and the shipment can no longer send coordinates
    r = client.post(
        "/api/tickets",
        headers=h1,
        json={"client_id": "x", "plot_ids": ["H1-T1"], "season": "2026/27", "kg": 10},
    )
    assert r.status_code == 409
    assert client.post(f"/api/shipments/{sid}/geojson", headers=exporter).status_code == 409
    conn = client.app.state.conn
    assert privacy.purge_due(conn, dt.date.today()) == []
    later = dt.date.fromisoformat(me["delete_after"]) + dt.timedelta(days=1)
    assert privacy.purge_due(conn, later) == ["H1"]
    assert conn.execute("SELECT name FROM households WHERE id = 'H1'").fetchone()["name"] == "(đã xóa)"


def test_restriction_blocks_new_lots(client, h2, exporter):
    req = client.post(
        "/api/households/H2/requests", headers=h2, json={"client_id": "r1", "kind": "restrict"}
    ).json()
    client.post(f"/api/requests/{req['id']}/complete", headers=exporter, json={})
    r = client.post("/api/lots", headers=exporter, json={"name": "x", "receipt_ids": ["PN-0001"]})
    assert r.status_code == 422 and "hạn chế" in r.json()["detail"]


def test_correction_needs_detail_and_refusal_needs_a_reason(client, h1, exporter):
    assert (
        client.post(
            "/api/households/H1/requests", headers=h1, json={"client_id": "c0", "kind": "correct"}
        ).status_code
        == 422
    )
    req = client.post(
        "/api/households/H1/requests",
        headers=h1,
        json={"client_id": "c1", "kind": "correct", "detail": "Sai diện tích"},
    ).json()
    assert (
        client.post(
            f"/api/requests/{req['id']}/complete", headers=exporter, json={"refuse": True}
        ).status_code
        == 422
    )
    ok = client.post(
        f"/api/requests/{req['id']}/complete", headers=exporter, json={"outcome": "Đã đo lại thửa H1-T1"}
    )
    assert ok.json()["status"] == "done"
    assert client.post(f"/api/requests/{req['id']}/complete", headers=exporter, json={}).status_code == 409


def test_sessions_expire_and_logout_ends_them(client, h1):
    assert client.get("/api/me", headers=h1).status_code == 200
    client.post("/api/logout", headers=h1)
    assert client.get("/api/me", headers=h1).status_code == 401
    h = login(client, "0905555101", "1111")
    conn = client.app.state.conn
    conn.execute("UPDATE sessions SET expires_at = datetime('now', '-1 minute')")
    conn.commit()
    assert client.get("/api/me", headers=h).status_code == 401


def test_tokens_are_not_stored_in_clear(client, h1):
    token = h1["Authorization"].removeprefix("Bearer ")
    rows = client.app.state.conn.execute("SELECT token_hash FROM sessions").fetchall()
    assert token not in {r["token_hash"] for r in rows}


def test_repeated_wrong_pins_lock_the_account(client):
    for _ in range(5):
        assert client.post("/api/login", json={"phone": "0905555101", "pin": "0000"}).status_code == 401
    assert client.post("/api/login", json={"phone": "0905555101", "pin": "1111"}).status_code == 429


def test_register_counts_subjects_against_the_threshold(client, exporter):
    reg = client.get("/api/privacy/register", headers=exporter).json()
    assert reg["data_subjects"] == 3 and reg["subject_threshold"] == 100_000 and not reg["over_threshold"]
    assert reg["consented"] == 2
