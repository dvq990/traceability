"""HTTP API and the static web app.

Roles: a farmer sees and edits only their own household; an agent (đại lý, HTX) registers households, records
data on their behalf and receives coffee, and sees only the households it registered; the exporter is the data
controller: it builds purchase lots, processing batches and export shipments, answers data requests, and is
the only role that sends plot coordinates abroad.
"""

from __future__ import annotations

import datetime as dt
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

from . import config, db, eudr, geo, privacy, shipping

SEASON_RE = re.compile(r"^\d{4}/\d{2}$")
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


# ---------- security ----------


def hash_pin(pin: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), salt, 200_000)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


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


def _season(v: str) -> str:
    if not SEASON_RE.match(v):
        raise ValueError("season must look like 2026/27")
    return v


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
    notice_sha256: str = ""
    method: Literal["app", "paper", "call"] = "app"
    evidence_ref: str | None = None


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
        return _season(v)


class TicketIn(BaseModel):
    client_id: str
    household_id: str | None = None
    plot_ids: list[str] = Field(min_length=1)
    season: str
    kg: float = Field(gt=0)

    @field_validator("season")
    @classmethod
    def season_format(cls, v: str) -> str:
        return _season(v)


class ReceiptIn(BaseModel):
    client_id: str
    ticket_code: str
    kg: float = Field(gt=0)
    moisture: float | None = Field(default=None, ge=0, le=100)


class LotIn(BaseModel):
    name: str
    receipt_ids: list[str] = Field(min_length=1)


class RequestIn(BaseModel):
    client_id: str
    kind: Literal["correct", "restrict", "object", "delete"]
    detail: str | None = None


class RespondIn(BaseModel):
    note: str = Field(min_length=1)


class CompleteIn(BaseModel):
    outcome: str | None = None
    refuse: bool = False


class OutputIn(BaseModel):
    grade: str = Field(min_length=1)
    kg: float = Field(gt=0)


class BatchIn(BaseModel):
    name: str = Field(min_length=1)
    lot_ids: list[str] = Field(min_length=1)
    input_kg: float = Field(gt=0)
    byproduct_kg: float = Field(default=0, ge=0)
    outputs: list[OutputIn] = Field(min_length=1)


class ItemIn(BaseModel):
    output_id: int
    kg: float = Field(gt=0)


class ShipmentIn(BaseModel):
    contract_no: str
    importer_name: str
    importer_address: str
    importer_email: str
    importer_country: str
    hs_code: str = "0901 11"
    description: str
    container_no: str | None = None
    seal_no: str | None = None
    etd: str | None = None
    items: list[ItemIn] = Field(min_length=1)


class DdsIn(BaseModel):
    reference: str = Field(min_length=3)
    verification: str | None = None


# ---------- app ----------


def create_app(settings: config.Settings | None = None) -> FastAPI:
    settings = settings or config.load()
    conn = db.connect(settings.db_path)
    db.init(conn)
    forest, forest_version = geo.load_forest_layer(settings.forest_layer)

    app = FastAPI(title="Sổ Vườn", version="0.2.0")
    app.state.conn, app.state.settings = conn, settings
    app.state.forest, app.state.forest_version = forest, forest_version

    def user(authorization: str | None = Header(default=None)) -> sqlite3.Row:
        token = (authorization or "").removeprefix("Bearer ").strip()
        row = conn.execute(
            "SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id "
            "WHERE s.token_hash = ? AND s.expires_at > datetime('now') AND u.active = 1",
            (token_hash(token),),
        ).fetchone()
        if row is None:
            raise HTTPException(401, "Cần đăng nhập.")
        return row

    def require(u: sqlite3.Row, *roles: str) -> None:
        if u["role"] not in roles:
            raise HTTPException(403, "Tài khoản này không làm được việc đó.")

    def scope(u: sqlite3.Row) -> set[str] | None:
        """Households this user may see. None means all (the exporter, as data controller)."""
        if u["role"] == "exporter":
            return None
        if u["role"] == "farmer":
            return {u["household_id"]}
        return {r["id"] for r in conn.execute("SELECT id FROM households WHERE created_by = ?", (u["id"],))}

    def can_read(u: sqlite3.Row, household_id: str) -> None:
        s = scope(u)
        if s is not None and household_id not in s:
            raise HTTPException(
                403,
                "Chỉ xem được dữ liệu của hộ mình."
                if u["role"] == "farmer"
                else "Hộ này không do đại lý của bạn đăng ký.",
            )

    def household_for(u: sqlite3.Row, requested: str | None) -> str:
        """Farmers always act on their own household; agents must name one they registered."""
        if u["role"] == "farmer":
            return u["household_id"]
        if u["role"] == "agent" and requested:
            if conn.execute("SELECT 1 FROM households WHERE id = ?", (requested,)).fetchone() is None:
                raise HTTPException(404, "Không tìm thấy hộ.")
            can_read(u, requested)
            return requested
        raise HTTPException(400, "Thiếu mã hộ.")

    def writable(household_id: str) -> None:
        if eudr.is_restricted(conn, household_id):
            raise HTTPException(409, "Hộ đã yêu cầu hạn chế xử lý hoặc xóa dữ liệu: chỉ lưu, không ghi thêm.")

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
            except (ValueError, IndexError, TypeError):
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

    def request_out(r: sqlite3.Row) -> dict:
        today = dt.date.today().isoformat()
        hh = conn.execute("SELECT name FROM households WHERE id = ?", (r["household_id"],)).fetchone()
        return dict(r) | {
            "label": privacy.KIND_LABEL[r["kind"]],
            "household_name": hh["name"] if hh else None,
            "late_reply": r["status"] == "open" and r["respond_by"] < today,
            "overdue": r["status"] in ("open", "responded") and r["due_by"] < today,
        }

    def household_out(h: sqlite3.Row) -> dict:
        latest = conn.execute(
            "SELECT given, notice_version, method, at FROM consents WHERE household_id = ? ORDER BY id DESC LIMIT 1",
            (h["id"],),
        ).fetchone()
        return {
            "id": h["id"],
            "name": h["name"],
            "phone": h["phone"],
            "commune": h["commune"],
            "province": h["province"],
            "consent": bool(latest and latest["given"]),
            "consent_record": dict(latest) if latest else None,
            "restricted": bool(h["restricted"]),
            "delete_after": h["delete_after"],
            "deidentified": bool(h["deidentified_at"]),
            "plots": conn.execute("SELECT COUNT(*) FROM plots WHERE household_id = ?", (h["id"],)).fetchone()[
                0
            ],
        }

    # ----- session -----
    @app.post("/api/login")
    def login(body: Login):
        u = conn.execute("SELECT * FROM users WHERE phone = ?", (body.phone.replace(" ", ""),)).fetchone()
        if u is None or not u["active"]:
            raise HTTPException(401, "Sai số điện thoại hoặc mã PIN.")
        locked = (
            u["locked_until"]
            and conn.execute("SELECT ? > datetime('now')", (u["locked_until"],)).fetchone()[0]
        )
        if locked:
            raise HTTPException(429, f"Nhập sai nhiều lần. Thử lại sau {settings.lock_minutes} phút.")
        if not hmac.compare_digest(hash_pin(body.pin, u["pin_salt"]), u["pin_hash"]):
            with db.tx(conn):
                if u["failed_logins"] + 1 >= settings.max_failed_logins:
                    conn.execute(
                        "UPDATE users SET failed_logins = 0, locked_until = datetime('now', ?) WHERE id = ?",
                        (f"+{settings.lock_minutes} minutes", u["id"]),
                    )
                else:
                    conn.execute(
                        "UPDATE users SET failed_logins = failed_logins + 1 WHERE id = ?", (u["id"],)
                    )
            raise HTTPException(401, "Sai số điện thoại hoặc mã PIN.")
        token = secrets.token_urlsafe(32)
        with db.tx(conn):
            conn.execute("DELETE FROM sessions WHERE expires_at <= datetime('now')")
            conn.execute("UPDATE users SET failed_logins = 0, locked_until = NULL WHERE id = ?", (u["id"],))
            conn.execute(
                "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?, ?, datetime('now', ?))",
                (token_hash(token), u["id"], f"+{settings.session_days} days"),
            )
        return {
            "token": token,
            "user": {
                "id": u["id"],
                "role": u["role"],
                "name": u["display_name"],
                "household_id": u["household_id"],
            },
        }

    @app.post("/api/logout")
    def logout(authorization: str | None = Header(default=None)):
        token = (authorization or "").removeprefix("Bearer ").strip()
        with db.tx(conn):
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash(token),))
        return {"ok": True}

    @app.get("/api/me")
    def me(u: sqlite3.Row = Depends(user)):
        out = {"id": u["id"], "role": u["role"], "name": u["display_name"], "household_id": u["household_id"]}
        if u["household_id"]:
            h = conn.execute("SELECT * FROM households WHERE id = ?", (u["household_id"],)).fetchone()
            out["household"] = household_out(h)
        return out

    @app.get("/api/health")
    def health():
        return {"ok": True, "forest_layer": forest_version}

    # ----- privacy -----
    @app.get("/api/privacy/notice")
    def privacy_notice():
        return privacy.notice(settings)

    @app.get("/api/privacy/register")
    def privacy_register(u: sqlite3.Row = Depends(user)):
        require(u, "exporter")
        return privacy.register(conn, settings)

    # ----- households and consent -----
    @app.get("/api/households")
    def households(u: sqlite3.Row = Depends(user)):
        s = scope(u)
        rows = conn.execute("SELECT * FROM households WHERE deidentified_at IS NULL ORDER BY id").fetchall()
        return [household_out(r) for r in rows if s is None or r["id"] in s]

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
        current = privacy.notice(settings)
        if body.given and body.notice_sha256 != current["sha256"]:
            raise HTTPException(409, "Nội dung thông báo đã thay đổi. Đọc lại bản mới rồi đồng ý.")
        method = "app" if u["role"] == "farmer" else body.method
        if u["role"] == "agent" and (method == "app" or not (body.evidence_ref or "").strip()):
            raise HTTPException(
                422, "Đại lý ghi nhận thay phải có phiếu giấy hộ đã ký (hoặc cuộc gọi ghi âm): nhập số phiếu."
            )
        with db.tx(conn):
            conn.execute(
                """INSERT INTO consents (household_id, given, notice_version, notice_sha256, method, evidence_ref,
                   recorded_by) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    hid,
                    int(body.given),
                    current["version"],
                    current["sha256"],
                    method,
                    body.evidence_ref,
                    u["id"],
                ),
            )
            h = conn.execute("SELECT * FROM households WHERE id = ?", (hid,)).fetchone()
            if body.given and h["restricted"] and not h["delete_after"]:
                conn.execute("UPDATE households SET restricted = 0 WHERE id = ?", (hid,))
            if not body.given:
                privacy.record_request(
                    conn,
                    hid,
                    "withdraw",
                    u["id"],
                    done_outcome="Rút lại ngay trong ứng dụng; có hiệu lực tức thì.",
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

    # ----- data subject requests -----
    @app.get("/api/households/{hid}/export")
    def export_my_data(hid: str, u: sqlite3.Row = Depends(user)):
        require(u, "farmer", "exporter")
        can_read(u, hid)
        with db.tx(conn):
            privacy.record_request(
                conn, hid, "access", u["id"], done_outcome="Đã tải về ngay trong ứng dụng."
            )
            if u["role"] != "farmer":
                log(hid, u, "xuất toàn bộ dữ liệu của hộ theo yêu cầu")
        data = privacy.export_household(conn, hid, settings)
        return JSONResponse(
            data, headers={"Content-Disposition": f'attachment; filename="du-lieu-{hid}.json"'}
        )

    @app.post("/api/households/{hid}/requests")
    def create_request(hid: str, body: RequestIn, u: sqlite3.Row = Depends(user)):
        require(u, "farmer", "agent")
        can_read(u, hid)
        existing = conn.execute(
            "SELECT * FROM data_requests WHERE client_id = ?", (body.client_id,)
        ).fetchone()
        if existing:
            return request_out(existing)
        if body.kind == "correct" and not (body.detail or "").strip():
            raise HTTPException(422, "Ghi rõ cần sửa thông tin nào.")
        with db.tx(conn):
            rid = privacy.record_request(conn, hid, body.kind, u["id"], body.detail, body.client_id)
        return request_out(conn.execute("SELECT * FROM data_requests WHERE id = ?", (rid,)).fetchone())

    @app.get("/api/households/{hid}/requests")
    def household_requests(hid: str, u: sqlite3.Row = Depends(user)):
        can_read(u, hid)
        return [
            request_out(r)
            for r in conn.execute(
                "SELECT * FROM data_requests WHERE household_id = ? ORDER BY id DESC", (hid,)
            )
        ]

    @app.get("/api/requests")
    def all_requests(u: sqlite3.Row = Depends(user)):
        require(u, "exporter")
        return [request_out(r) for r in conn.execute("SELECT * FROM data_requests ORDER BY id DESC")]

    def get_request(rid: str) -> sqlite3.Row:
        r = conn.execute("SELECT * FROM data_requests WHERE id = ?", (rid,)).fetchone()
        if r is None:
            raise HTTPException(404, "Không tìm thấy yêu cầu.")
        if r["status"] in ("done", "refused"):
            raise HTTPException(409, "Yêu cầu này đã xử lý xong.")
        return r

    @app.post("/api/requests/{rid}/respond")
    def respond_request(rid: str, body: RespondIn, u: sqlite3.Row = Depends(user)):
        require(u, "exporter")
        r = get_request(rid)
        with db.tx(conn):
            conn.execute(
                "UPDATE data_requests SET status = 'responded', responded_at = datetime('now'), outcome = ?, "
                "handled_by = ? WHERE id = ?",
                (body.note, u["id"], rid),
            )
            log(r["household_id"], u, f"trả lời yêu cầu {rid}")
        return request_out(conn.execute("SELECT * FROM data_requests WHERE id = ?", (rid,)).fetchone())

    @app.post("/api/requests/{rid}/complete")
    def complete_request(rid: str, body: CompleteIn, u: sqlite3.Row = Depends(user)):
        require(u, "exporter")
        r = get_request(rid)
        hid = r["household_id"]
        if body.refuse:
            if not (body.outcome or "").strip():
                raise HTTPException(422, "Ghi lý do từ chối để báo cho hộ.")
            status, outcome = "refused", body.outcome
        elif r["kind"] == "delete":
            status, outcome = "done", privacy.handle_delete(conn, hid, settings.retention_years)
        elif r["kind"] in ("restrict", "object"):
            conn.execute("UPDATE households SET restricted = 1 WHERE id = ?", (hid,))
            status, outcome = "done", "Đã hạn chế: dữ liệu của hộ chỉ được lưu, không dùng cho lô hàng mới."
        else:
            if not (body.outcome or "").strip():
                raise HTTPException(422, "Ghi rõ đã sửa gì.")
            status, outcome = "done", body.outcome
        if body.outcome and not body.refuse and r["kind"] != "correct":
            outcome = f"{outcome} {body.outcome}"
        with db.tx(conn):
            conn.execute(
                "UPDATE data_requests SET status = ?, completed_at = datetime('now'), "
                "responded_at = COALESCE(responded_at, datetime('now')), outcome = ?, handled_by = ? WHERE id = ?",
                (status, outcome, u["id"], rid),
            )
            log(hid, u, f"xử lý xong yêu cầu {rid}")
        return request_out(conn.execute("SELECT * FROM data_requests WHERE id = ?", (rid,)).fetchone())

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
        writable(hid)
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
        if hid:
            can_read(u, hid)
            rows = conn.execute("SELECT * FROM plots WHERE household_id = ? ORDER BY id", (hid,)).fetchall()
        else:
            s = scope(u)
            rows = [
                r
                for r in conn.execute("SELECT * FROM plots ORDER BY id")
                if s is None or r["household_id"] in s
            ]
        return [plot_out(r) for r in rows]

    # ----- harvests -----
    @app.post("/api/harvests")
    def create_harvest(body: HarvestIn, u: sqlite3.Row = Depends(user)):
        require(u, "farmer", "agent")
        existing = conn.execute("SELECT * FROM harvests WHERE client_id = ?", (body.client_id,)).fetchone()
        if existing:
            return dict(existing)
        plot = conn.execute("SELECT * FROM plots WHERE id = ?", (body.plot_id,)).fetchone()
        if plot is None:
            raise HTTPException(404, "Không tìm thấy thửa.")
        can_read(u, plot["household_id"])
        writable(plot["household_id"])
        if body.date_from > body.date_to:
            raise HTTPException(422, "Ngày bắt đầu hái phải trước ngày kết thúc.")
        with db.tx(conn):
            conn.execute(
                "INSERT INTO harvests (client_id, plot_id, season, date_from, date_to, est_kg) VALUES (?, ?, ?, ?, ?, ?)",
                (body.client_id, body.plot_id, body.season, body.date_from, body.date_to, body.est_kg),
            )
        return dict(conn.execute("SELECT * FROM harvests WHERE client_id = ?", (body.client_id,)).fetchone())

    @app.get("/api/harvests")
    def list_harvests(household_id: str | None = None, u: sqlite3.Row = Depends(user)):
        hid = u["household_id"] if u["role"] == "farmer" else household_id
        if not hid:
            raise HTTPException(400, "Thiếu mã hộ.")
        can_read(u, hid)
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
        writable(hid)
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
        if hid:
            can_read(u, hid)
        q, args = "SELECT code, household_id FROM tickets WHERE 1=1", []
        if hid:
            q, args = q + " AND household_id = ?", [*args, hid]
        if status:
            q, args = q + " AND status = ?", [*args, status]
        s = scope(u)
        return [
            ticket_out(r["code"])
            for r in conn.execute(q + " ORDER BY created_at DESC", args).fetchall()
            if s is None or r["household_id"] in s
        ]

    @app.get("/api/tickets/{code}")
    def get_ticket(code: str, u: sqlite3.Row = Depends(user)):
        """Any agent may open a ticket by its exact code: the farmer hands it over to sell. Logged."""
        t = conn.execute("SELECT household_id FROM tickets WHERE code = ?", (code.upper(),)).fetchone()
        if t is None:
            raise HTTPException(404, "Không tìm thấy mã phiếu.")
        if u["role"] == "farmer":
            can_read(u, t["household_id"])
        else:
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

    # ----- purchase lots (exporter) -----
    @app.post("/api/lots")
    def create_lot(body: LotIn, u: sqlite3.Row = Depends(user)):
        require(u, "exporter")
        for rid in body.receipt_ids:
            r = conn.execute(
                "SELECT r.eu_eligible, t.household_id FROM receipts r JOIN tickets t ON t.code = r.ticket_code "
                "WHERE r.id = ?",
                (rid,),
            ).fetchone()
            if r is None:
                raise HTTPException(404, f"Không tìm thấy phiếu {rid}.")
            if not r["eu_eligible"]:
                raise HTTPException(422, f"Phiếu {rid} thuộc dòng thường, không đưa vào lô EU.")
            if eudr.is_restricted(conn, r["household_id"]):
                raise HTTPException(422, f"Phiếu {rid}: hộ đã yêu cầu hạn chế xử lý, không đưa vào lô mới.")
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
        out = []
        for r in conn.execute("SELECT * FROM lots ORDER BY id DESC").fetchall():
            b = conn.execute("SELECT batch_id FROM batch_lots WHERE lot_id = ?", (r["id"],)).fetchone()
            out.append(
                eudr.lot_check(conn, r["id"], settings)
                | {"name": r["name"], "created_at": r["created_at"], "batch_id": b["batch_id"] if b else None}
            )
        return out

    @app.get("/api/lots/{lid}/check")
    def check_lot(lid: str, u: sqlite3.Row = Depends(user)):
        require(u, "exporter")
        try:
            return eudr.lot_check(conn, lid, settings)
        except KeyError:
            raise HTTPException(404, "Không tìm thấy lô.") from None

    # ----- processing batches (exporter) -----
    @app.post("/api/batches")
    def create_batch(body: BatchIn, u: sqlite3.Row = Depends(user)):
        require(u, "exporter")
        outputs = [(o.grade.strip(), o.kg) for o in body.outputs]
        try:
            warnings = shipping.validate_batch(
                conn, body.lot_ids, body.input_kg, outputs, body.byproduct_kg, settings
            )
        except shipping.Rejected as e:
            raise HTTPException(422, str(e)) from None
        n = conn.execute("SELECT COUNT(*) FROM batches").fetchone()[0] + 1
        bid = f"CB-{n:03d}"
        with db.tx(conn):
            conn.execute(
                "INSERT INTO batches (id, name, input_kg, byproduct_kg, created_by) VALUES (?, ?, ?, ?, ?)",
                (bid, body.name, body.input_kg, body.byproduct_kg, u["id"]),
            )
            conn.executemany(
                "INSERT INTO batch_lots (batch_id, lot_id) VALUES (?, ?)",
                [(bid, lid) for lid in body.lot_ids],
            )
            conn.executemany(
                "INSERT INTO batch_outputs (batch_id, grade, kg) VALUES (?, ?, ?)",
                [(bid, g, kg) for g, kg in outputs],
            )
        return shipping.batch_out(conn, bid, settings) | {"warnings": warnings}

    @app.get("/api/batches")
    def list_batches(u: sqlite3.Row = Depends(user)):
        require(u, "exporter")
        return [
            shipping.batch_out(conn, r["id"], settings)
            for r in conn.execute("SELECT id FROM batches ORDER BY id DESC")
        ]

    # ----- export shipments (exporter) -----
    def shipment_or_404(sid: str) -> sqlite3.Row:
        s = conn.execute("SELECT * FROM shipments WHERE id = ?", (sid,)).fetchone()
        if s is None:
            raise HTTPException(404, "Không tìm thấy lô xuất.")
        return s

    @app.post("/api/shipments")
    def create_shipment(body: ShipmentIn, u: sqlite3.Row = Depends(user)):
        require(u, "exporter")
        fields = body.model_dump(exclude={"items"})
        fields["importer_country"] = (fields["importer_country"] or "").strip().upper()
        items = [(i.output_id, i.kg) for i in body.items]
        try:
            shipping.validate_shipment(conn, fields, items)
        except shipping.Rejected as e:
            raise HTTPException(422, str(e)) from None
        n = conn.execute("SELECT COUNT(*) FROM shipments").fetchone()[0] + 1
        sid = f"XK-{n:03d}"
        cols = list(fields)
        with db.tx(conn):
            conn.execute(
                f"INSERT INTO shipments (id, created_by, {', '.join(cols)}) VALUES (?, ?, {', '.join('?' * len(cols))})",
                (sid, u["id"], *[fields[c] for c in cols]),
            )
            conn.executemany(
                "INSERT INTO shipment_items (shipment_id, output_id, kg) VALUES (?, ?, ?)",
                [(sid, o, kg) for o, kg in items],
            )
        return shipping.shipment_out(conn, sid, settings)

    @app.get("/api/shipments")
    def list_shipments(u: sqlite3.Row = Depends(user)):
        require(u, "exporter")
        return [
            shipping.shipment_out(conn, r["id"], settings)
            for r in conn.execute("SELECT id FROM shipments ORDER BY id DESC")
        ]

    @app.get("/api/shipments/{sid}")
    def get_shipment(sid: str, u: sqlite3.Row = Depends(user)):
        require(u, "exporter")
        shipment_or_404(sid)
        return shipping.shipment_out(conn, sid, settings)

    @app.post("/api/shipments/{sid}/geojson")
    def send_geojson(sid: str, u: sqlite3.Row = Depends(user)):
        """Builds the plot package for the importer and records it as a transfer of personal data abroad."""
        require(u, "exporter")
        s = shipment_or_404(sid)
        check = shipping.shipment_check(conn, sid, settings)
        if not check["ok"]:
            return JSONResponse(
                status_code=409, content={"detail": "Lô xuất chưa đạt đủ 7 nhóm.", "check": check}
            )
        fc = shipping.shipment_geojson(conn, sid)
        errors = eudr.validate_eu_geojson(fc)
        if errors:
            raise HTTPException(500, f"GeoJSON không đạt chuẩn: {errors}")
        body = json.dumps(fc, ensure_ascii=False, separators=(",", ":"))
        digest = hashlib.sha256(body.encode()).hexdigest()
        with db.tx(conn):
            conn.execute(
                """INSERT INTO transfers (shipment_id, recipient_name, recipient_country, purpose, data_categories,
                   legal_basis, households, plots, sha256, user_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    sid,
                    s["importer_name"],
                    s["importer_country"],
                    "Thẩm định EUDR của nhà nhập khẩu, nộp vào Hệ thống thông tin EUDR",
                    privacy.EU_DATA_CATEGORIES,
                    f"Đồng ý của chủ thể dữ liệu (Điều 9 Luật 91/2025), thông báo {privacy.NOTICE_VERSION}",
                    len(check["households"]),
                    len(check["plot_ids"]),
                    digest,
                    u["id"],
                ),
            )
            for hid in check["households"]:
                log(
                    hid,
                    u,
                    f"gửi tọa độ thửa cho {s['importer_name']} ({s['importer_country']}), lô xuất {sid}",
                )
        return JSONResponse(
            fc,
            media_type="application/geo+json",
            headers={"Content-Disposition": f'attachment; filename="{sid}.geojson"', "X-Sha256": digest},
        )

    @app.get("/api/shipments/{sid}/dossier")
    def shipment_dossier(sid: str, u: sqlite3.Row = Depends(user)):
        require(u, "exporter")
        shipment_or_404(sid)
        last = conn.execute(
            "SELECT sha256 FROM transfers WHERE shipment_id = ? ORDER BY id DESC LIMIT 1", (sid,)
        ).fetchone()
        return JSONResponse(
            shipping.dossier(conn, sid, settings, last["sha256"] if last else None),
            headers={"Content-Disposition": f'attachment; filename="{sid}-ho-so.json"'},
        )

    @app.get("/api/shipments/{sid}/trace")
    def shipment_trace(sid: str, u: sqlite3.Row = Depends(user)):
        require(u, "exporter")
        shipment_or_404(sid)
        return shipping.trace(conn, sid)

    @app.post("/api/shipments/{sid}/dds")
    def set_dds(sid: str, body: DdsIn, u: sqlite3.Row = Depends(user)):
        require(u, "exporter")
        shipment_or_404(sid)
        with db.tx(conn):
            conn.execute(
                "UPDATE shipments SET dds_reference = ?, dds_verification = ? WHERE id = ?",
                (body.reference.strip(), (body.verification or "").strip() or None, sid),
            )
        return shipping.shipment_out(conn, sid, settings)

    @app.post("/api/shipments/{sid}/ship")
    def mark_shipped(sid: str, u: sqlite3.Row = Depends(user)):
        require(u, "exporter")
        s = shipment_or_404(sid)
        if s["status"] == "shipped":
            raise HTTPException(409, "Lô này đã xuất.")
        if not shipping.shipment_check(conn, sid, settings)["ok"]:
            raise HTTPException(409, "Lô xuất chưa đạt đủ 7 nhóm.")
        today = dt.date.today()
        with db.tx(conn):
            conn.execute(
                "UPDATE shipments SET status = 'shipped', shipped_at = ?, retain_until = ? WHERE id = ?",
                (today.isoformat(), shipping.plus_years(today, settings.retention_years).isoformat(), sid),
            )
        return shipping.shipment_out(conn, sid, settings)

    # ----- coverage -----
    @app.get("/api/coverage")
    def coverage(u: sqlite3.Row = Depends(user)):
        require(u, "exporter")
        hh = conn.execute("SELECT * FROM households WHERE deidentified_at IS NULL ORDER BY id").fetchall()
        ids = {h["id"] for h in hh}
        plots = [
            p for p in conn.execute("SELECT * FROM plots ORDER BY id").fetchall() if p["household_id"] in ids
        ]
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
                "issues": [
                    {"level": "bad", "code": "RESTRICTED", "message": "Hộ đã yêu cầu hạn chế xử lý: chỉ lưu."}
                    if h["restricted"]
                    else {"level": "bad", "code": "NO_CONSENT", "message": "Chưa đồng ý chia sẻ dữ liệu."}
                ],
            }
            for h in hh
            if h["restricted"] or not eudr.consent_given(conn, h["id"])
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
