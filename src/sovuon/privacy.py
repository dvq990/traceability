"""Personal data protection: the notice households agree to, request deadlines, export, erasure and retention.

Legal frame (Vietnam): Law on Personal Data Protection 91/2025/QH15 and Decree 356/2025/ND-CP, both in force
from 1 January 2026. Deadlines for data subject requests follow Article 5 of the Decree; location obtained
through a positioning service is sensitive personal data under Article 4(1)(h). See docs/phap-ly-du-lieu.md.

python -m sovuon.privacy --purge     # erase households whose retention has ended (run daily)
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sqlite3

from . import config, db
from .config import Settings

NOTICE_VERSION = "v2-2026-12"

# Decree 356/2025, Article 5: answer within 2 working days, then carry out within these many days
RESPOND_WORKING_DAYS = 2
COMPLETE_DAYS = {"access": 10, "correct": 10, "withdraw": 15, "restrict": 15, "object": 15, "delete": 20}
KIND_LABEL = {
    "access": "Xem, tải dữ liệu",
    "correct": "Sửa dữ liệu",
    "withdraw": "Rút lại đồng ý",
    "restrict": "Hạn chế xử lý",
    "object": "Phản đối xử lý",
    "delete": "Xóa dữ liệu",
}
SUBJECT_THRESHOLD = 100_000  # Decree 356, Art. 41: no small-business exemption from this many data subjects
EU_DATA_CATEGORIES = "tọa độ thửa (điểm hoặc đa giác), diện tích, xã, tỉnh, mã quốc gia"


def notice(settings: Settings) -> dict:
    """The privacy notice. Its sha256 is stored with every consent so the exact wording can be proven later."""
    y = settings.retention_years
    sections = [
        (
            "Ai giữ dữ liệu của bạn",
            f"{settings.company_name}, {settings.company_address}. Email {settings.company_email}, điện thoại "
            f"{settings.company_phone}. Đại lý, hợp tác xã nơi bạn bán cà phê ghi nhận dữ liệu thay mặt công ty, "
            f"theo thỏa thuận xử lý dữ liệu với công ty. Dữ liệu được lưu tại {settings.storage_location}.",
        ),
        (
            "Dữ liệu nào",
            "Họ tên chủ hộ, số điện thoại, xã, tỉnh; vị trí thửa (một điểm hoặc đường ranh giới) và diện tích; "
            "loại và số giấy tờ đất; thời gian thu hoạch và sản lượng ước; khối lượng bán, ngày bán, đại lý mua. "
            "Không thu số căn cước, không chụp giấy tờ tùy thân.",
        ),
        (
            "Về vị trí",
            "Ứng dụng chỉ bật định vị của điện thoại khi bạn bấm lấy vị trí ở vườn, và chỉ lưu vị trí của thửa đất, "
            "không theo dõi bạn đi đâu. Vị trí xác định qua dịch vụ định vị là dữ liệu cá nhân nhạy cảm theo "
            "Nghị định 356/2025/NĐ-CP, và được bảo vệ ở mức đó.",
        ),
        (
            "Để làm gì",
            "Chứng minh cà phê không trồng trên đất mất rừng sau ngày 31/12/2020 và được sản xuất hợp pháp, theo "
            "Quy định chống phá rừng của Liên minh châu Âu (EUDR); ghi nhận thu mua và truy xuất nguồn gốc lô hàng. "
            "Không dùng để quảng cáo. Không bán dữ liệu.",
        ),
        (
            "Ai nhận",
            "Đại lý, hợp tác xã nơi bạn bán; công ty. Nhà nhập khẩu ở Liên minh châu Âu mua lô hàng có cà phê của "
            f"bạn, và Hệ thống thông tin EUDR của Liên minh châu Âu, nhận {EU_DATA_CATEGORIES} của thửa. Họ không "
            "nhận tên, số điện thoại hay giấy tờ đất của bạn. Đây là chuyển dữ liệu ra nước ngoài; công ty lập hồ "
            "sơ đánh giá tác động theo quy định và ghi lại từng lần gửi. Cơ quan nhà nước có thẩm quyền khi có yêu "
            "cầu theo luật.",
        ),
        (
            "Lưu bao lâu",
            f"Trong thời gian bạn bán hàng cho công ty, và {y} năm kể từ ngày lô hàng có cà phê của bạn được xuất "
            "đi, vì nhà nhập khẩu phải giữ hồ sơ này 5 năm. Hết thời hạn, dữ liệu được xóa hoặc khử nhận dạng.",
        ),
        (
            "Quyền của bạn",
            "Biết về việc xử lý; xem và tải dữ liệu của mình; yêu cầu sửa; rút lại đồng ý bất cứ lúc nào; yêu cầu "
            "hạn chế xử lý hoặc phản đối; yêu cầu xóa; khiếu nại, khởi kiện. Bạn gửi yêu cầu ngay trong ứng dụng, "
            "qua đại lý, hoặc qua email, điện thoại ở trên. Công ty trả lời trong 2 ngày làm việc; xem, sửa xong "
            "trong 10 ngày; rút đồng ý, hạn chế, phản đối trong 15 ngày; xóa trong 20 ngày. Dữ liệu đã nằm trong "
            f"lô hàng đã xuất được giữ đến hết {y} năm để thực hiện hợp đồng mua bán; trong thời gian đó chỉ lưu, "
            "không dùng thêm, rồi xóa.",
        ),
        (
            "Nếu bạn không đồng ý",
            "Bạn vẫn bán cà phê bình thường, nhưng cà phê không vào dòng hàng xuất sang châu Âu. Rút lại đồng ý "
            "không ảnh hưởng tới những việc đã làm trước khi rút.",
        ),
        (
            "Bảo mật",
            "Chỉ người có nhiệm vụ mới xem được dữ liệu của hộ. Mọi lần đại lý xem phiếu, nhận hàng và công ty gửi "
            "tọa độ đi đều được ghi lại, bạn xem được trong mục Hồ sơ. Nếu dữ liệu vị trí bị lộ, công ty báo cho "
            "bạn trong 72 giờ kể từ khi phát hiện.",
        ),
    ]
    text = "\n\n".join(f"{h}\n{b}" for h, b in sections)
    return {
        "version": NOTICE_VERSION,
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
        "sections": [{"heading": h, "body": b} for h, b in sections],
        "text": text,
    }


# ---------- deadlines ----------


def add_working_days(start: dt.date, n: int) -> dt.date:
    """Skips Saturdays and Sundays. Public holidays (Tết, 30/4…) are not modelled: count them by hand."""
    d = start
    while n:
        d += dt.timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


def deadlines(kind: str, on: dt.date) -> tuple[str, str]:
    return (
        add_working_days(on, RESPOND_WORKING_DAYS).isoformat(),
        (on + dt.timedelta(days=COMPLETE_DAYS[kind])).isoformat(),
    )


def new_request_id(conn: sqlite3.Connection) -> str:
    n = conn.execute("SELECT COUNT(*) FROM data_requests").fetchone()[0] + 1
    return f"YC-{n:04d}"


def record_request(
    conn: sqlite3.Connection,
    household_id: str,
    kind: str,
    user_id: int,
    detail: str | None = None,
    client_id: str | None = None,
    done_outcome: str | None = None,
    today: dt.date | None = None,
) -> str:
    """Store a request. When the app fulfils it on the spot (download, withdraw) pass done_outcome."""
    today = today or dt.date.today()
    respond_by, due_by = deadlines(kind, today)
    rid = new_request_id(conn)
    done = done_outcome is not None
    conn.execute(
        """INSERT INTO data_requests (id, client_id, household_id, kind, detail, status, respond_by, due_by,
           responded_at, completed_at, outcome, created_by, handled_by)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            rid,
            client_id,
            household_id,
            kind,
            detail,
            "done" if done else "open",
            respond_by,
            due_by,
            dt.datetime.now().isoformat(timespec="seconds") if done else None,
            dt.datetime.now().isoformat(timespec="seconds") if done else None,
            done_outcome,
            user_id,
            user_id if done else None,
        ),
    )
    return rid


# ---------- what is tied to a shipment, and until when ----------


def household_shipments(conn: sqlite3.Connection, household_id: str) -> list[sqlite3.Row]:
    """Shipments whose coffee includes this household's receipts (through lot and processing batch)."""
    return conn.execute(
        """SELECT DISTINCT s.* FROM shipments s
           JOIN shipment_items si ON si.shipment_id = s.id
           JOIN batch_outputs bo ON bo.id = si.output_id
           JOIN batch_lots bl ON bl.batch_id = bo.batch_id
           JOIN lot_receipts lr ON lr.lot_id = bl.lot_id
           JOIN receipts r ON r.id = lr.receipt_id
           JOIN tickets t ON t.code = r.ticket_code
           WHERE t.household_id = ?""",
        (household_id,),
    ).fetchall()


def in_eu_lots(conn: sqlite3.Connection, household_id: str) -> bool:
    return (
        conn.execute(
            """SELECT 1 FROM lot_receipts lr JOIN receipts r ON r.id = lr.receipt_id
               JOIN tickets t ON t.code = r.ticket_code WHERE t.household_id = ? LIMIT 1""",
            (household_id,),
        ).fetchone()
        is not None
    )


def keep_until(conn: sqlite3.Connection, household_id: str) -> tuple[bool, str | None]:
    """(must keep, until). until is None while a shipment with this coffee has not left yet."""
    if not in_eu_lots(conn, household_id):
        return False, None
    ships = household_shipments(conn, household_id)
    if not ships or any(s["status"] != "shipped" for s in ships):
        return True, None
    return True, max(s["retain_until"] for s in ships)


# ---------- export, erase, purge ----------


def export_household(conn: sqlite3.Connection, household_id: str, settings: Settings) -> dict:
    """Everything stored about a household, for the right to access (Law 91/2025, Art. 4)."""

    def rows(sql: str, *args) -> list[dict]:
        return [dict(r) for r in conn.execute(sql, args).fetchall()]

    hh = dict(conn.execute("SELECT * FROM households WHERE id = ?", (household_id,)).fetchone())
    plots = rows("SELECT * FROM plots WHERE household_id = ?", household_id)
    for p in plots:
        p["coordinates"] = json.loads(p["coordinates"])
        p["issues"] = json.loads(p["issues"])
    must_keep, until = keep_until(conn, household_id)
    return {
        "controller": {
            "name": settings.company_name,
            "address": settings.company_address,
            "email": settings.company_email,
        },
        "exported_at": dt.datetime.now().isoformat(timespec="seconds"),
        "household": hh,
        "plots": plots,
        "harvests": rows(
            "SELECT h.* FROM harvests h JOIN plots p ON p.id = h.plot_id WHERE p.household_id = ?",
            household_id,
        ),
        "tickets": rows("SELECT * FROM tickets WHERE household_id = ?", household_id),
        "receipts": rows(
            "SELECT r.id, r.ticket_code, r.kg, r.moisture, r.eu_eligible, r.received_at FROM receipts r "
            "JOIN tickets t ON t.code = r.ticket_code WHERE t.household_id = ?",
            household_id,
        ),
        "consents": rows(
            "SELECT given, notice_version, notice_sha256, method, evidence_ref, at FROM consents "
            "WHERE household_id = ? ORDER BY id",
            household_id,
        ),
        "sent_abroad": rows(
            """SELECT DISTINCT tr.at, tr.recipient_name, tr.recipient_country, tr.purpose, tr.data_categories
               FROM transfers tr WHERE tr.shipment_id IN (
                 SELECT si.shipment_id FROM shipment_items si JOIN batch_outputs bo ON bo.id = si.output_id
                 JOIN batch_lots bl ON bl.batch_id = bo.batch_id JOIN lot_receipts lr ON lr.lot_id = bl.lot_id
                 JOIN receipts r ON r.id = lr.receipt_id JOIN tickets t ON t.code = r.ticket_code
                 WHERE t.household_id = ?)""",
            household_id,
        ),
        "access_log": rows(
            "SELECT a.at, a.action, u.display_name AS by_name FROM access_log a LEFT JOIN users u ON u.id = a.user_id "
            "WHERE a.household_id = ? ORDER BY a.id",
            household_id,
        ),
        "requests": rows("SELECT * FROM data_requests WHERE household_id = ? ORDER BY id", household_id),
        "retention": {"kept_for_shipments": must_keep, "until": until},
    }


def erase_household(conn: sqlite3.Connection, household_id: str) -> None:
    """De-identify (Law 91/2025, Art. 14): names, phones, land papers and plot geometry go; the shipment
    arithmetic (kg, dates) stays so the company's books still add up. Consents and requests stay as proof."""
    now = dt.datetime.now().isoformat(timespec="seconds")
    conn.execute(
        "UPDATE households SET name = '(đã xóa)', phone = NULL, restricted = 1, delete_after = NULL, "
        "deidentified_at = ? WHERE id = ?",
        (now, household_id),
    )
    for u in conn.execute("SELECT id FROM users WHERE household_id = ?", (household_id,)).fetchall():
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (u["id"],))
        conn.execute(
            "UPDATE users SET phone = ?, display_name = '(đã xóa)', active = 0 WHERE id = ?",
            (f"xoa-{household_id}-{u['id']}", u["id"]),
        )
    conn.execute(
        "UPDATE plots SET name = '(đã xóa)', coordinates = '[]', land_doc_type = NULL, land_doc_no = NULL "
        "WHERE household_id = ?",
        (household_id,),
    )
    open_codes = [
        r["code"]
        for r in conn.execute(
            "SELECT code FROM tickets WHERE household_id = ? AND status = 'open'", (household_id,)
        ).fetchall()
    ]
    for code in open_codes:
        conn.execute("DELETE FROM ticket_plots WHERE code = ?", (code,))
        conn.execute("DELETE FROM tickets WHERE code = ?", (code,))


def handle_delete(conn: sqlite3.Connection, household_id: str, retention_years: int = 5) -> str:
    """Carry out a deletion request: erase now, or restrict and erase when the EUDR retention ends."""
    must_keep, until = keep_until(conn, household_id)
    if not must_keep:
        erase_household(conn, household_id)
        return "Đã xóa: tên, số điện thoại, giấy tờ đất và tọa độ thửa không còn trong hệ thống."
    conn.execute(
        "UPDATE households SET restricted = 1, delete_after = ? WHERE id = ?",
        (until or "sau-khi-xuat", household_id),
    )
    when = (
        f"ngày {until}" if until else f"{retention_years} năm sau ngày lô hàng chứa cà phê của hộ được xuất"
    )
    return (
        "Cà phê của hộ đã nằm trong lô hàng xuất EU nên dữ liệu phải giữ để thực hiện hợp đồng (khoản 2 Điều 14 "
        f"Luật 91/2025). Từ nay chỉ lưu, không dùng thêm; tự xóa vào {when}."
    )


def purge_due(conn: sqlite3.Connection, today: dt.date | None = None) -> list[str]:
    """Erase households whose scheduled deletion date has passed. Returns the households erased."""
    today = today or dt.date.today()
    done = []
    rows = conn.execute(
        "SELECT id FROM households WHERE delete_after IS NOT NULL AND deidentified_at IS NULL"
    ).fetchall()
    for r in rows:
        must_keep, until = keep_until(conn, r["id"])
        if must_keep and (until is None or until >= today.isoformat()):
            if until:
                conn.execute("UPDATE households SET delete_after = ? WHERE id = ?", (until, r["id"]))
            continue
        erase_household(conn, r["id"])
        done.append(r["id"])
    return done


def register(conn: sqlite3.Connection, settings: Settings) -> dict:
    """Record of processing: the facts a DPIA and a cross-border transfer impact assessment ask for."""
    n = notice(settings)
    subjects = conn.execute("SELECT COUNT(*) FROM households WHERE deidentified_at IS NULL").fetchone()[0]
    transfers = [
        dict(r)
        for r in conn.execute(
            "SELECT t.*, u.display_name AS by_name FROM transfers t LEFT JOIN users u ON u.id = t.user_id "
            "ORDER BY t.id DESC"
        ).fetchall()
    ]
    today = dt.date.today().isoformat()
    reqs = conn.execute("SELECT status, due_by FROM data_requests").fetchall()
    first_transfer = conn.execute("SELECT MIN(at) FROM transfers").fetchone()[0]
    return {
        "controller": settings.company_name,
        "storage_location": settings.storage_location,
        "notice_version": n["version"],
        "notice_sha256": n["sha256"],
        "data_subjects": subjects,
        "subject_threshold": SUBJECT_THRESHOLD,
        "over_threshold": subjects >= SUBJECT_THRESHOLD,
        "sensitive_data": "Vị trí thửa lấy bằng định vị điện thoại (điểm h khoản 1 Điều 4 Nghị định 356/2025)",
        "consented": conn.execute(
            """SELECT COUNT(*) FROM households h WHERE deidentified_at IS NULL AND
               (SELECT given FROM consents c WHERE c.household_id = h.id ORDER BY c.id DESC LIMIT 1) = 1"""
        ).fetchone()[0],
        "restricted": conn.execute(
            "SELECT COUNT(*) FROM households WHERE restricted = 1 AND deidentified_at IS NULL"
        ).fetchone()[0],
        "requests_open": sum(r["status"] in ("open", "responded") for r in reqs),
        "requests_overdue": sum(r["status"] in ("open", "responded") and r["due_by"] < today for r in reqs),
        "transfers": transfers,
        "first_transfer_at": first_transfer,
        "ctia_due_by": (
            (dt.date.fromisoformat(first_transfer[:10]) + dt.timedelta(days=60)).isoformat()
            if first_transfer
            else None
        ),
        "retention_years": settings.retention_years,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Sổ Vườn personal data housekeeping")
    ap.add_argument("--purge", action="store_true", help="erase households whose retention has ended")
    args = ap.parse_args()
    settings = config.load()
    conn = db.connect(settings.db_path)
    db.init(conn)
    if args.purge:
        with db.tx(conn):
            erased = purge_due(conn)
        print(f"Erased {len(erased)} household(s): {', '.join(erased) or '-'}")
    else:
        print(json.dumps(register(conn, settings), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
