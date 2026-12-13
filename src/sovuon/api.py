"""HTTP API and the static web app.

Roles: a farmer sees and edits only their own household; an agent (đại lý, HTX) can register households,
record data on their behalf and receive coffee; an exporter builds EU lots and exports the GeoJSON package.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import sqlite3
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from . import config, db, eudr, geo

CONSENT_TEXT_VERSION = "v1-2026-12"
SEASON_RE = re.compile(r"^\d{4}/\d{2}$")
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


# ---------- security ----------


def hash_pin(pin: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), salt, 200_000)


def create_user(
    conn: sqlite3.Connection, phone: str, name: str, role: str, pin: str, household_id: str | None = None
) -> int:
    salt = secrets.token_bytes(16)
    cur = conn.execute(
        "INSERT INTO users (phone, display_name, role, household_id, pin_salt, pin_hash) VALUES (?, ?, ?, ?, ?, ?)",
        (phone, name, role, household_id, salt, hash_pin(pin, salt)),
    )
    return int(cur.lastrowid)


# ---------- request bodies ----------


class Login(BaseModel):
    phone: str
    pin: str


class HouseholdIn(BaseModel):
    client_id: str
    name: str = Field(min_length=1)
    phone: str | None = None
    commune: str = Field(min_length=1)
    province: str = Field(min_length=1)


class ConsentIn(BaseModel):
    given: bool


class PlotIn(BaseModel):
    client_id: str | None = None
    household_id: str | None = None
    name: str = Field(min_length=1)
    declared_ha: float = Field(ge=0)
    geom_type: Literal["Point", "Polygon"]
    coordinates: list = Field(default_factory=list)
    gps_accuracy_m: float | None = None
    source: Literal["gps", "import", "map"] = "gps"
    land_doc_type: str | None = None
    land_doc_no: str | None = None


class HarvestIn(BaseModel):
    client_id: str
    plot_id: str
    season: str
    date_from: str
    date_to: str
    est_kg: float = Field(ge=0)

    @field_validator("season")
    @classmethod
    def season_format(cls, v: str) -> str:
        if not SEASON_RE.match(v):
            raise ValueError("season must look like 2026/27")
        return v


class TicketIn(BaseModel):
    client_id: str
    household_id: str | None = None
    plot_ids: list[str] = Field(min_length=1)
    season: str
    kg: float = Field(gt=0)

    @field_validator("season")
    @classmethod
    def season_format(cls, v: str) -> str:
        if not SEASON_RE.match(v):
            raise ValueError("season must look like 2026/27")
        return v


class ReceiptIn(BaseModel):
    client_id: str
    ticket_code: str
    kg: float = Field(gt=0)
    moisture: float | None = Field(default=None, ge=0, le=100)


class LotIn(BaseModel):
    name: str
    receipt_ids: list[str] = Field(min_length=1)


# ---------- app ----------


def create_app(settings: config.Settings | None = None) -> FastAPI:
    settings = settings or config.load()
    conn = db.connect(settings.db_path)
    db.init(conn)
    forest, forest_version = geo.load_forest_layer(settings.forest_layer)

    app = FastAPI(title="Sổ Vườn", version="0.1.0")
    app.state.conn, app.state.settings = conn, settings
    app.state.forest, app.state.forest_version = forest, forest_version

    def user(authorization: str | None = Header(default=None)) -> sqlite3.Row:
        token = (authorization or "").removeprefix("Bearer ").strip()
        row = conn.execute(
            "SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token = ?", (token,)
        ).fetchone()
        if row is None:
            raise HTTPException(401, "Cần đăng nhập.")
        return row

    def require(u: sqlite3.Row, *roles: str) -> None:
        if u["role"] not in roles:
            raise HTTPException(403, "Tài khoản này không làm được việc đó.")

    def household_for(u: sqlite3.Row, requested: str | None) -> str:
        """Farmers always act on their own household; agents must say which one."""
        if u["role"] == "farmer":
            return u["household_id"]
        if u["role"] == "agent" and requested:
            if conn.execute("SELECT 1 FROM households WHERE id = ?", (requested,)).fetchone() is None:
                raise HTTPException(404, "Không tìm thấy hộ.")
            return requested
        raise HTTPException(400, "Thiếu mã hộ.")

    def can_read(u: sqlite3.Row, household_id: str) -> None:
        if u["role"] == "farmer" and u["household_id"] != household_id:
            raise HTTPException(403, "Chỉ xem được dữ liệu của hộ mình.")

    def log(household_id: str, u: sqlite3.Row, action: str) -> None:
        conn.execute(
            "INSERT INTO access_log (household_id, user_id, action) VALUES (?, ?, ?)",
            (household_id, u["id"], action),
        )

    def neighbours(exclude: str | None = None) -> list[geo.Neighbour]:
        rows = conn.execute("SELECT id, household_id, geom_type, coordinates FROM plots").fetchall()
        out = []
        for r in rows:
            if r["id"] == exclude:
                continue
            try:
                out.append(
                    geo.Neighbour(
                        r["id"],
                        r["household_id"],
                        geo.build_geometry(r["geom_type"], json.loads(r["coordinates"])),
                    )
                )
            except ValueError:
                continue
        return out

    def run_checks(
        body: PlotIn, household_id: str, exclude: str | None = None
    ) -> tuple[list[geo.Issue], float]:
        return geo.check_plot(
            body.geom_type,
            body.coordinates,
            body.declared_ha,
            body.gps_accuracy_m,
            body.land_doc_type,
            body.land_doc_no,
            household_id,
            neighbours(exclude),
            forest,
            settings,
            source=body.source,
        )

    def plot_out(r: sqlite3.Row) -> dict:
        return {
            "id": r["id"],
            "household_id": r["household_id"],
            "name": r["name"],
            "declared_ha": r["declared_ha"],
            "geom_type": r["geom_type"],
            "coordinates": json.loads(r["coordinates"]),
            "gps_accuracy_m": r["gps_accuracy_m"],
            "source": r["source"],
            "land_doc_type": r["land_doc_type"],
            "land_doc_no": r["land_doc_no"],
            "area_ha": r["area_ha"],
            "issues": json.loads(r["issues"]),
            "blocking": bool(r["blocking"]),
            "forest_layer": r["forest_layer"],
            "checked_at": r["checked_at"],
            "created_at": r["created_at"],
        }

    def ticket_out(code: str) -> dict:
        t = conn.execute(
            "SELECT t.*, h.name AS household_name, h.commune FROM tickets t JOIN households h ON h.id = t.household_id WHERE t.code = ?",
            (code,),
        ).fetchone()
        plots = eudr.ticket_plots(conn, code)
        return {
            "code": t["code"],
            "household_id": t["household_id"],
            "household_name": t["household_name"],
            "commune": t["commune"],
            "season": t["season"],
            "kg": t["kg"],
            "status": t["status"],
            "created_at": t["created_at"],
            "plots": [{"id": p["id"], "name": p["name"]} for p in plots],
            "issues": [i.as_dict() for i in eudr.ticket_issues(conn, code, settings)],
        }

    def receipt_out(r: sqlite3.Row) -> dict:
        return dict(r) | {"reasons": json.loads(r["reasons"])}

    # ----- session -----
    @app.post("/api/login")
    def login(body: Login):
        u = conn.execute("SELECT * FROM users WHERE phone = ?", (body.phone.replace(" ", ""),)).fetchone()
        if u is None or not hmac.compare_digest(hash_pin(body.pin, u["pin_salt"]), u["pin_hash"]):
            raise HTTPException(401, "Sai số điện thoại hoặc mã PIN.")
        token = secrets.token_urlsafe(24)
        with db.tx(conn):
            conn.execute("INSERT INTO sessions (token, user_id) VALUES (?, ?)", (token, u["id"]))
        return {
            "token": token,
            "user": {
                "id": u["id"],
                "role": u["role"],
                "name": u["display_name"],
                "household_id": u["household_id"],
            },
        }

    @app.get("/api/me")
    def me(u: sqlite3.Row = Depends(user)):
        out = {"id": u["id"], "role": u["role"], "name": u["display_name"], "household_id": u["household_id"]}
        if u["household_id"]:
            h = conn.execute("SELECT * FROM households WHERE id = ?", (u["household_id"],)).fetchone()
            out["household"] = dict(h) | {"consent": eudr.consent_given(conn, h["id"])}
        return out

    @app.get("/api/health")
    def health():
        return {"ok": True, "forest_layer": forest_version}

    # ----- households and consent -----
    @app.get("/api/households")
    def households(u: sqlite3.Row = Depends(user)):
        rows = conn.execute("SELECT * FROM households ORDER BY id").fetchall()
        if u["role"] == "farmer":
            rows = [r for r in rows if r["id"] == u["household_id"]]
        return [
            {
                "id": r["id"],
                "name": r["name"],
                "phone": r["phone"],
                "commune": r["commune"],
                "province": r["province"],
                "consent": eudr.consent_given(conn, r["id"]),
                "plots": conn.execute(
                    "SELECT COUNT(*) FROM plots WHERE household_id = ?", (r["id"],)
                ).fetchone()[0],
            }
            for r in rows
        ]

    @app.post("/api/households")
    def create_household(body: HouseholdIn, u: sqlite3.Row = Depends(user)):
        require(u, "agent")
        existing = conn.execute("SELECT id FROM households WHERE client_id = ?", (body.client_id,)).fetchone()
        if existing:
            return {"id": existing["id"], "created": False}
        n = conn.execute("SELECT COUNT(*) FROM households").fetchone()[0] + 1
        hid = f"H{n}"
        while conn.execute("SELECT 1 FROM households WHERE id = ?", (hid,)).fetchone():
            n += 1
            hid = f"H{n}"
        with db.tx(conn):
            conn.execute(
                "INSERT INTO households (id, client_id, name, phone, commune, province, created_by) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (hid, body.client_id, body.name, body.phone, body.commune, body.province, u["id"]),
            )
        return {"id": hid, "created": True}

    @app.post("/api/households/{hid}/consent")
    def consent(hid: str, body: ConsentIn, u: sqlite3.Row = Depends(user)):
        require(u, "farmer", "agent")
        can_read(u, hid)
        hid = household_for(u, hid)
        version = CONSENT_TEXT_VERSION + ("" if u["role"] == "farmer" else "-recorded-by-agent")
        with db.tx(conn):
            conn.execute(
                "INSERT INTO consents (household_id, given, text_version, recorded_by) VALUES (?, ?, ?, ?)",
                (hid, int(body.given), version, u["id"]),
            )
        return {"household_id": hid, "consent": eudr.consent_given(conn, hid)}

    @app.get("/api/households/{hid}/access-log")
    def access_log(hid: str, u: sqlite3.Row = Depends(user)):
        can_read(u, hid)
        rows = conn.execute(
            "SELECT a.action, a.at, us.display_name, us.role FROM access_log a JOIN users us ON us.id = a.user_id "
            "WHERE a.household_id = ? ORDER BY a.id DESC LIMIT 50",
            (hid,),
        ).fetchall()
        return [dict(r) for r in rows]

    # ----- plots -----
    @app.post("/api/plots/check")
    def check_only(body: PlotIn, u: sqlite3.Row = Depends(user)):
        hid = household_for(u, body.household_id) if u["role"] != "exporter" else (body.household_id or "")
        issues, area = run_checks(body, hid)
        return {"issues": [i.as_dict() for i in issues], "area_ha": area, "blocking": geo.is_blocking(issues)}

    @app.post("/api/plots")
    def create_plot(body: PlotIn, u: sqlite3.Row = Depends(user)):
        require(u, "farmer", "agent")
        hid = household_for(u, body.household_id)
        if body.client_id:
            existing = conn.execute("SELECT * FROM plots WHERE client_id = ?", (body.client_id,)).fetchone()
            if existing:
                return plot_out(existing)
        issues, area = run_checks(body, hid)
        n = conn.execute("SELECT COUNT(*) FROM plots WHERE household_id = ?", (hid,)).fetchone()[0] + 1
        pid = f"{hid}-T{n}"
        while conn.execute("SELECT 1 FROM plots WHERE id = ?", (pid,)).fetchone():
            n += 1
            pid = f"{hid}-T{n}"
        with db.tx(conn):
            conn.execute(
                """INSERT INTO plots (id, client_id, household_id, name, declared_ha, geom_type, coordinates, gps_accuracy_m,
                   source, captured_by, land_doc_type, land_doc_no, area_ha, issues, blocking, forest_layer)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    pid,
                    body.client_id,
                    hid,
                    body.name,
                    body.declared_ha,
                    body.geom_type,
                    json.dumps(body.coordinates),
                    body.gps_accuracy_m,
                    body.source if u["role"] == "farmer" else f"{body.source}-by-agent",
                    u["id"],
                    body.land_doc_type,
                    body.land_doc_no,
                    area,
                    json.dumps([i.as_dict() for i in issues]),
                    int(geo.is_blocking(issues)),
                    forest_version,
                ),
            )
        return plot_out(conn.execute("SELECT * FROM plots WHERE id = ?", (pid,)).fetchone())

    @app.post("/api/plots/{pid}/recheck")
    def recheck(pid: str, u: sqlite3.Row = Depends(user)):
        r = conn.execute("SELECT * FROM plots WHERE id = ?", (pid,)).fetchone()
        if r is None:
            raise HTTPException(404, "Không tìm thấy thửa.")
        can_read(u, r["household_id"])
        body = PlotIn(
            name=r["name"],
            declared_ha=r["declared_ha"],
            geom_type=r["geom_type"],
            coordinates=json.loads(r["coordinates"]),
            gps_accuracy_m=r["gps_accuracy_m"],
            land_doc_type=r["land_doc_type"],
            land_doc_no=r["land_doc_no"],
            source=r["source"].removesuffix("-by-agent"),
        )
        issues, area = run_checks(body, r["household_id"], exclude=pid)
        with db.tx(conn):
            conn.execute(
                "UPDATE plots SET issues = ?, blocking = ?, area_ha = ?, forest_layer = ?, checked_at = datetime('now') WHERE id = ?",
                (
                    json.dumps([i.as_dict() for i in issues]),
                    int(geo.is_blocking(issues)),
                    area,
                    forest_version,
                    pid,
                ),
            )
        return plot_out(conn.execute("SELECT * FROM plots WHERE id = ?", (pid,)).fetchone())

    @app.get("/api/plots")
    def list_plots(household_id: str | None = None, u: sqlite3.Row = Depends(user)):
        hid = u["household_id"] if u["role"] == "farmer" else household_id
        rows = (
            conn.execute("SELECT * FROM plots WHERE household_id = ? ORDER BY id", (hid,))
            if hid
            else conn.execute("SELECT * FROM plots ORDER BY id")
        ).fetchall()
        return [plot_out(r) for r in rows]

    # ----- harvests -----
    @app.post("/api/harvests")
    def create_harvest(body: HarvestIn, u: sqlite3.Row = Depends(user)):
        require(u, "farmer", "agent")
        plot = conn.execute("SELECT * FROM plots WHERE id = ?", (body.plot_id,)).fetchone()
        if plot is None:
            raise HTTPException(404, "Không tìm thấy thửa.")
        if u["role"] == "agent":
            household_for(u, plot["household_id"])
        else:
            can_read(u, plot["household_id"])
        if body.date_from > body.date_to:
            raise HTTPException(422, "Ngày bắt đầu hái phải trước ngày kết thúc.")
        with db.tx(conn):
            conn.execute(
                "INSERT OR IGNORE INTO harvests (client_id, plot_id, season, date_from, date_to, est_kg) VALUES (?, ?, ?, ?, ?, ?)",
                (body.client_id, body.plot_id, body.season, body.date_from, body.date_to, body.est_kg),
            )
        return dict(conn.execute("SELECT * FROM harvests WHERE client_id = ?", (body.client_id,)).fetchone())

    @app.get("/api/harvests")
    def list_harvests(household_id: str | None = None, u: sqlite3.Row = Depends(user)):
        hid = u["household_id"] if u["role"] == "farmer" else household_id
        rows = conn.execute(
            "SELECT h.*, p.name AS plot_name FROM harvests h JOIN plots p ON p.id = h.plot_id WHERE p.household_id = ? ORDER BY h.id",
            (hid,),
        ).fetchall()
        return [dict(r) for r in rows]

    # ----- sale tickets -----
    @app.post("/api/tickets")
    def create_ticket(body: TicketIn, u: sqlite3.Row = Depends(user)):
        require(u, "farmer", "agent")
        existing = conn.execute("SELECT code FROM tickets WHERE client_id = ?", (body.client_id,)).fetchone()
        if existing:
            return ticket_out(existing["code"])
        hid = household_for(u, body.household_id)
        for pid in body.plot_ids:
            p = conn.execute("SELECT household_id FROM plots WHERE id = ?", (pid,)).fetchone()
            if p is None or p["household_id"] != hid:
                raise HTTPException(422, f"Thửa {pid} không thuộc hộ này.")
        code = "SV-" + "".join(secrets.choice(CODE_ALPHABET) for _ in range(4))
        while conn.execute("SELECT 1 FROM tickets WHERE code = ?", (code,)).fetchone():
            code = "SV-" + "".join(secrets.choice(CODE_ALPHABET) for _ in range(4))
        with db.tx(conn):
            conn.execute(
                "INSERT INTO tickets (code, client_id, household_id, season, kg) VALUES (?, ?, ?, ?, ?)",
                (code, body.client_id, hid, body.season, body.kg),
            )
            conn.executemany(
                "INSERT INTO ticket_plots (code, plot_id) VALUES (?, ?)", [(code, p) for p in body.plot_ids]
            )
        return ticket_out(code)

    @app.get("/api/tickets")
    def list_tickets(
        household_id: str | None = None, status: str | None = None, u: sqlite3.Row = Depends(user)
    ):
        hid = u["household_id"] if u["role"] == "farmer" else household_id
        q, args = "SELECT code FROM tickets WHERE 1=1", []
        if hid:
            q, args = q + " AND household_id = ?", [*args, hid]
        if status:
            q, args = q + " AND status = ?", [*args, status]
        return [ticket_out(r["code"]) for r in conn.execute(q + " ORDER BY created_at DESC", args).fetchall()]

    @app.get("/api/tickets/{code}")
    def get_ticket(code: str, u: sqlite3.Row = Depends(user)):
        t = conn.execute("SELECT household_id FROM tickets WHERE code = ?", (code.upper(),)).fetchone()
        if t is None:
            raise HTTPException(404, "Không tìm thấy mã phiếu.")
        can_read(u, t["household_id"])
        if u["role"] != "farmer":
            with db.tx(conn):
                log(t["household_id"], u, "xem phiếu bán")
        return ticket_out(code.upper())

    # ----- receipts (agent intake) -----
    @app.post("/api/receipts")
    def receive(body: ReceiptIn, u: sqlite3.Row = Depends(user)):
        require(u, "agent")
        existing = conn.execute("SELECT * FROM receipts WHERE client_id = ?", (body.client_id,)).fetchone()
        if existing:
            return receipt_out(existing)
        code = body.ticket_code.upper()
        t = conn.execute("SELECT * FROM tickets WHERE code = ?", (code,)).fetchone()
        if t is None:
            raise HTTPException(404, "Không tìm thấy mã phiếu.")
        if t["status"] != "open":
            raise HTTPException(409, "Phiếu này đã nhận rồi.")
        issues = eudr.ticket_issues(conn, code, settings)
        eligible = not geo.is_blocking(issues)
        n = conn.execute("SELECT COUNT(*) FROM receipts").fetchone()[0] + 1
        rid = f"PN-{n:04d}"
        with db.tx(conn):
            conn.execute(
                "INSERT INTO receipts (id, client_id, ticket_code, agent_user, kg, moisture, eu_eligible, reasons) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    rid,
                    body.client_id,
                    code,
                    u["id"],
                    body.kg,
                    body.moisture,
                    int(eligible),
                    json.dumps([i.as_dict() for i in issues]),
                ),
            )
            conn.execute("UPDATE tickets SET status = 'received' WHERE code = ?", (code,))
            log(t["household_id"], u, "nhận hàng")
        return receipt_out(conn.execute("SELECT * FROM receipts WHERE id = ?", (rid,)).fetchone())

    @app.get("/api/receipts")
    def list_receipts(u: sqlite3.Row = Depends(user)):
        require(u, "agent", "exporter")
        q = """SELECT r.*, t.household_id, h.name AS household_name, lr.lot_id FROM receipts r
               JOIN tickets t ON t.code = r.ticket_code JOIN households h ON h.id = t.household_id
               LEFT JOIN lot_receipts lr ON lr.receipt_id = r.id"""
        rows = conn.execute(
            q + (" WHERE r.agent_user = ?" if u["role"] == "agent" else "") + " ORDER BY r.id",
            (u["id"],) if u["role"] == "agent" else (),
        ).fetchall()
        return [dict(r) | {"reasons": json.loads(r["reasons"])} for r in rows]

    # ----- lots (exporter) -----
    @app.post("/api/lots")
    def create_lot(body: LotIn, u: sqlite3.Row = Depends(user)):
        require(u, "exporter")
        for rid in body.receipt_ids:
            r = conn.execute("SELECT eu_eligible FROM receipts WHERE id = ?", (rid,)).fetchone()
            if r is None:
                raise HTTPException(404, f"Không tìm thấy phiếu {rid}.")
            if not r["eu_eligible"]:
                raise HTTPException(422, f"Phiếu {rid} thuộc dòng thường, không đưa vào lô EU.")
            if conn.execute("SELECT 1 FROM lot_receipts WHERE receipt_id = ?", (rid,)).fetchone():
                raise HTTPException(409, f"Phiếu {rid} đã nằm trong lô khác.")
        n = conn.execute("SELECT COUNT(*) FROM lots").fetchone()[0] + 1
        lid = f"LO-{n:03d}"
        with db.tx(conn):
            conn.execute(
                "INSERT INTO lots (id, name, created_by) VALUES (?, ?, ?)", (lid, body.name, u["id"])
            )
            conn.executemany(
                "INSERT INTO lot_receipts (lot_id, receipt_id) VALUES (?, ?)",
                [(lid, r) for r in body.receipt_ids],
            )
        return eudr.lot_check(conn, lid, settings)

    @app.get("/api/lots")
    def list_lots(u: sqlite3.Row = Depends(user)):
        require(u, "exporter")
        return [
            eudr.lot_check(conn, r["id"], settings) | {"name": r["name"], "created_at": r["created_at"]}
            for r in conn.execute("SELECT * FROM lots ORDER BY id DESC").fetchall()
        ]

    @app.get("/api/lots/{lid}/check")
    def check_lot(lid: str, u: sqlite3.Row = Depends(user)):
        require(u, "exporter")
        try:
            return eudr.lot_check(conn, lid, settings)
        except KeyError:
            raise HTTPException(404, "Không tìm thấy lô.") from None

    @app.get("/api/lots/{lid}/geojson")
    def export_geojson(lid: str, u: sqlite3.Row = Depends(user)):
        require(u, "exporter")
        try:
            check = eudr.lot_check(conn, lid, settings)
        except KeyError:
            raise HTTPException(404, "Không tìm thấy lô.") from None
        if not check["ok"]:
            return JSONResponse(status_code=409, content={"detail": "Lô chưa đạt đủ 7 nhóm.", "check": check})
        fc = eudr.lot_geojson(conn, lid)
        errors = eudr.validate_eu_geojson(fc)
        if errors:
            raise HTTPException(500, f"GeoJSON không đạt chuẩn: {errors}")
        with db.tx(conn):
            for hid in {
                r["household_id"]
                for r in conn.execute(
                    f"SELECT DISTINCT p.household_id FROM plots p WHERE p.id IN ({','.join('?' * len(check['plot_ids']))})",
                    check["plot_ids"],
                ).fetchall()
            }:
                log(hid, u, f"xuất gói tọa độ lô {lid}")
        return JSONResponse(
            fc,
            media_type="application/geo+json",
            headers={"Content-Disposition": f'attachment; filename="{lid}.geojson"'},
        )

    @app.get("/api/coverage")
    def coverage(u: sqlite3.Row = Depends(user)):
        require(u, "exporter")
        hh = conn.execute("SELECT id, name FROM households ORDER BY id").fetchall()
        plots = conn.execute("SELECT * FROM plots ORDER BY id").fetchall()
        rec = conn.execute("SELECT kg, eu_eligible FROM receipts").fetchall()
        todo = [
            {
                "household": next(h["name"] for h in hh if h["id"] == p["household_id"]),
                "plot": p["id"],
                "name": p["name"],
                "issues": json.loads(p["issues"]),
            }
            for p in plots
            if json.loads(p["issues"])
        ]
        todo += [
            {
                "household": h["name"],
                "plot": None,
                "name": None,
                "issues": [{"level": "bad", "code": "NO_CONSENT", "message": "Chưa đồng ý chia sẻ dữ liệu."}],
            }
            for h in hh
            if not eudr.consent_given(conn, h["id"])
        ]
        return {
            "households": len(hh),
            "consented": sum(eudr.consent_given(conn, h["id"]) for h in hh),
            "plots": len(plots),
            "plots_ready": sum(not p["blocking"] for p in plots),
            "kg_received": sum(r["kg"] for r in rec),
            "kg_eu": sum(r["kg"] for r in rec if r["eu_eligible"]),
            "todo": todo,
        }

    if settings.web_dir.is_dir():
        app.mount("/", StaticFiles(directory=settings.web_dir, html=True), name="web")
    return app


def app_factory() -> FastAPI:  # for `uvicorn sovuon.api:app_factory --factory`
    return create_app()


def __getattr__(name: str):  # `uvicorn sovuon.api:app` creates the app on first use
    if name == "app":
        globals()["app"] = create_app()
        return globals()["app"]
    raise AttributeError(name)
