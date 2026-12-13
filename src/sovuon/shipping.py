"""Processing and export for the producer-exporter: purchase lots go into a processing batch, graded output is
allocated to export shipments, and each shipment carries its own 7-group check, GeoJSON package and dossier.

Segregation, not mass balance: EUDR does not accept mixing compliant coffee with coffee of unknown origin.
So a batch takes only purchase lots that pass all 7 groups, it cannot weigh in more than was bought, its
output cannot exceed its input, and a shipment cannot take more than the batch produced. A shipment declares
every plot behind every batch it draws from.
"""

from __future__ import annotations

import datetime as dt
import re
import sqlite3

from . import eudr
from .config import Settings

WEIGH_TOLERANCE = 0.005  # factory scale vs purchase scales
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class Rejected(ValueError):
    """A rule was broken; the message is for the user."""


# ---------- batches ----------


def lot_kg(conn: sqlite3.Connection, lot_id: str) -> float:
    return float(
        conn.execute(
            "SELECT COALESCE(SUM(r.kg), 0) FROM lot_receipts lr JOIN receipts r ON r.id = lr.receipt_id "
            "WHERE lr.lot_id = ?",
            (lot_id,),
        ).fetchone()[0]
    )


def validate_batch(
    conn: sqlite3.Connection,
    lot_ids: list[str],
    input_kg: float,
    outputs: list[tuple[str, float]],
    byproduct_kg: float,
    settings: Settings,
) -> list[str]:
    """Raises Rejected for a broken rule; returns warnings that do not block."""
    if not lot_ids:
        raise Rejected("Chọn ít nhất một lô nguyên liệu.")
    bought = 0.0
    for lid in lot_ids:
        try:
            check = eudr.lot_check(conn, lid, settings)
        except KeyError:
            raise Rejected(f"Không tìm thấy lô {lid}.") from None
        if not check["ok"]:
            raise Rejected(f"Lô {lid} chưa đạt đủ 7 nhóm: không đưa vào chế biến hàng đi EU.")
        if conn.execute("SELECT 1 FROM batch_lots WHERE lot_id = ?", (lid,)).fetchone():
            raise Rejected(f"Lô {lid} đã vào một mẻ chế biến khác.")
        bought += lot_kg(conn, lid)
    if input_kg <= 0:
        raise Rejected("Nhập khối lượng cân vào chế biến.")
    if input_kg > bought * (1 + WEIGH_TOLERANCE):
        raise Rejected(
            f"Cân vào {eudr.vn(input_kg)} kg nhiều hơn {eudr.vn(bought)} kg đã mua trong các lô: "
            "có hàng ngoài lẫn vào. Không được trộn."
        )
    if not outputs:
        raise Rejected("Nhập ít nhất một loại hàng ra.")
    out_kg = sum(kg for _, kg in outputs)
    if out_kg + byproduct_kg > input_kg:
        raise Rejected(
            f"Hàng ra {eudr.vn(out_kg + byproduct_kg)} kg nhiều hơn hàng vào {eudr.vn(input_kg)} kg."
        )
    warnings = []
    recovery = (out_kg + byproduct_kg) / input_kg
    if recovery < settings.min_recovery:
        warnings.append(
            f"Hao hụt {round((1 - recovery) * 100, 1)}% cao hơn mức thường "
            f"({round((1 - settings.min_recovery) * 100, 1)}%): kiểm tra cân và độ ẩm."
        )
    if input_kg < bought * (1 - 0.03):
        warnings.append(
            f"Cân vào ít hơn {eudr.vn(bought - input_kg)} kg so với cân mua: ghi lý do (độ ẩm, tạp chất)."
        )
    return warnings


def allocated_kg(conn: sqlite3.Connection, output_id: int) -> float:
    return float(
        conn.execute(
            "SELECT COALESCE(SUM(kg), 0) FROM shipment_items WHERE output_id = ?", (output_id,)
        ).fetchone()[0]
    )


def batch_out(conn: sqlite3.Connection, batch_id: str, settings: Settings) -> dict:
    b = conn.execute("SELECT * FROM batches WHERE id = ?", (batch_id,)).fetchone()
    lots = [
        r["lot_id"] for r in conn.execute("SELECT lot_id FROM batch_lots WHERE batch_id = ?", (batch_id,))
    ]
    outputs = [
        dict(o) | {"available_kg": o["kg"] - allocated_kg(conn, o["id"])}
        for o in conn.execute("SELECT * FROM batch_outputs WHERE batch_id = ? ORDER BY id", (batch_id,))
    ]
    out_kg = sum(o["kg"] for o in outputs)
    return {
        "id": b["id"],
        "name": b["name"],
        "lots": lots,
        "bought_kg": sum(lot_kg(conn, lid) for lid in lots),
        "input_kg": b["input_kg"],
        "byproduct_kg": b["byproduct_kg"],
        "output_kg": out_kg,
        "recovery": round((out_kg + b["byproduct_kg"]) / b["input_kg"], 4),
        "outputs": outputs,
        "created_at": b["created_at"],
    }


# ---------- shipments ----------


def validate_shipment(conn: sqlite3.Connection, fields: dict, items: list[tuple[int, float]]) -> None:
    for key, label in (
        ("contract_no", "số hợp đồng"),
        ("importer_name", "tên nhà nhập khẩu"),
        ("importer_address", "địa chỉ nhà nhập khẩu"),
        ("description", "mô tả hàng"),
    ):
        if not (fields.get(key) or "").strip():
            raise Rejected(f"Thiếu {label}.")
    if not EMAIL_RE.match(fields.get("importer_email") or ""):
        raise Rejected("Email nhà nhập khẩu chưa đúng.")
    if not re.fullmatch(r"[A-Z]{2}", fields.get("importer_country") or ""):
        raise Rejected("Quốc gia nhà nhập khẩu ghi bằng mã 2 chữ cái, ví dụ DE, IT, BE.")
    if not items:
        raise Rejected("Chọn hàng từ ít nhất một mẻ chế biến.")
    for output_id, kg in items:
        o = conn.execute("SELECT * FROM batch_outputs WHERE id = ?", (output_id,)).fetchone()
        if o is None:
            raise Rejected(f"Không tìm thấy hàng ra số {output_id}.")
        left = o["kg"] - allocated_kg(conn, output_id)
        if kg > left + 1e-9:
            raise Rejected(
                f"Mẻ {o['batch_id']} loại {o['grade']} chỉ còn {eudr.vn(left)} kg, không xuất được "
                f"{eudr.vn(kg)} kg."
            )


def shipment_lots(conn: sqlite3.Connection, shipment_id: str) -> list[str]:
    return [
        r["lot_id"]
        for r in conn.execute(
            """SELECT DISTINCT bl.lot_id FROM shipment_items si JOIN batch_outputs bo ON bo.id = si.output_id
               JOIN batch_lots bl ON bl.batch_id = bo.batch_id WHERE si.shipment_id = ? ORDER BY bl.lot_id""",
            (shipment_id,),
        )
    ]


def shipment_plots(conn: sqlite3.Connection, shipment_id: str) -> list[sqlite3.Row]:
    seen: dict[str, sqlite3.Row] = {}
    for lid in shipment_lots(conn, shipment_id):
        for p in eudr.lot_rows(conn, lid)[2]:
            seen.setdefault(p["id"], p)
    return list(seen.values())


def harvest_period(conn: sqlite3.Connection, shipment_id: str) -> tuple[str | None, str | None]:
    lo = hi = None
    for lid in shipment_lots(conn, shipment_id):
        _, tickets, _ = eudr.lot_rows(conn, lid)
        for t in tickets:
            for r in conn.execute(
                """SELECT MIN(h.date_from) AS a, MAX(h.date_to) AS b FROM harvests h
                   JOIN ticket_plots tp ON tp.plot_id = h.plot_id WHERE tp.code = ? AND h.season = ?""",
                (t["code"], t["season"]),
            ):
                if r["a"]:
                    lo = min(lo or r["a"], r["a"])
                    hi = max(hi or r["b"], r["b"])
    return lo, hi


def shipment_check(conn: sqlite3.Connection, shipment_id: str, settings: Settings) -> dict:
    s = conn.execute("SELECT * FROM shipments WHERE id = ?", (shipment_id,)).fetchone()
    if s is None:
        raise KeyError(shipment_id)
    lots = shipment_lots(conn, shipment_id)
    lot_checks = [eudr.lot_check(conn, lid, settings) for lid in lots]

    def from_lots(group: str) -> list[str]:
        return [
            f"{c['lot_id']}: {p}"
            for c in lot_checks
            for g in c["groups"]
            if g["group"] == group
            for p in g["problems"]
        ]

    items = conn.execute(
        """SELECT si.kg, bo.grade, bo.batch_id FROM shipment_items si JOIN batch_outputs bo ON bo.id = si.output_id
           WHERE si.shipment_id = ?""",
        (shipment_id,),
    ).fetchall()
    kg = sum(i["kg"] for i in items)
    plots = shipment_plots(conn, shipment_id)
    households = sorted({p["household_id"] for p in plots})
    lo, hi = harvest_period(conn, shipment_id)
    ident = from_lots("Định danh, đồng ý")
    if not all((s["importer_name"], s["importer_address"], s["importer_email"])):
        ident.append("thiếu tên, địa chỉ hoặc email nhà nhập khẩu")
    groups = [
        (
            "Không phá rừng, hợp pháp",
            from_lots("Không phá rừng, hợp pháp"),
            f"{len(plots)} thửa không giao vùng mất rừng, đủ giấy tờ đất",
        ),
        (
            "Mô tả sản phẩm",
            [] if s["hs_code"] and s["description"] else ["thiếu mã HS hoặc mô tả"],
            f"HS {s['hs_code']}, {s['description']}",
        ),
        (
            "Khối lượng",
            from_lots("Khối lượng") + ([] if kg > 0 else ["lô xuất chưa có hàng"]),
            f"{eudr.vn(kg)} kg tịnh từ {len({i['batch_id'] for i in items})} mẻ chế biến, {len(lots)} lô nguyên liệu",
        ),
        ("Quốc gia", from_lots("Quốc gia"), "VN"),
        (
            "Tọa độ thửa",
            from_lots("Tọa độ thửa") + ([] if plots else ["chưa có thửa nào"]),
            f"{sum(p['geom_type'] == 'Polygon' for p in plots)} đa giác, {sum(p['geom_type'] == 'Point' for p in plots)} điểm",
        ),
        (
            "Thời gian thu hoạch",
            from_lots("Thời gian thu hoạch") + ([] if lo else ["chưa có đợt hái nào"]),
            f"từ {lo} đến {hi}" if lo else "chưa có",
        ),
        (
            "Định danh, đồng ý",
            ident,
            f"bên cung cấp {settings.company_name}; bên nhận {s['importer_name']} ({s['importer_country']}); "
            f"{len(households)} hộ đã đồng ý",
        ),
    ]
    out = [{"group": g, "ok": not p, "problems": p, "summary": summary} for g, p, summary in groups]
    return {
        "shipment_id": shipment_id,
        "ok": all(g["ok"] for g in out),
        "kg": kg,
        "groups": out,
        "lots": lots,
        "plot_ids": [p["id"] for p in plots],
        "households": households,
        "harvest_from": lo,
        "harvest_to": hi,
    }


def shipment_out(conn: sqlite3.Connection, shipment_id: str, settings: Settings) -> dict:
    s = dict(conn.execute("SELECT * FROM shipments WHERE id = ?", (shipment_id,)).fetchone())
    items = [
        dict(r)
        for r in conn.execute(
            """SELECT si.output_id, si.kg, bo.grade, bo.batch_id FROM shipment_items si
               JOIN batch_outputs bo ON bo.id = si.output_id WHERE si.shipment_id = ? ORDER BY si.output_id""",
            (shipment_id,),
        )
    ]
    sent = conn.execute(
        "SELECT COUNT(*) AS n, MAX(at) AS last FROM transfers WHERE shipment_id = ?", (shipment_id,)
    ).fetchone()
    return s | {
        "items": items,
        "check": shipment_check(conn, shipment_id, settings),
        "transfers": sent["n"],
        "last_transfer": sent["last"],
    }


def shipment_geojson(conn: sqlite3.Connection, shipment_id: str) -> dict:
    return eudr.plots_geojson(conn, shipment_plots(conn, shipment_id))


def dossier(
    conn: sqlite3.Connection, shipment_id: str, settings: Settings, geojson_sha256: str | None
) -> dict:
    """The information package for the importer's due diligence statement. No farmer names or phones."""
    s = conn.execute("SELECT * FROM shipments WHERE id = ?", (shipment_id,)).fetchone()
    check = shipment_check(conn, shipment_id, settings)
    return {
        "shipment": shipment_id,
        "prepared_at": dt.datetime.now().isoformat(timespec="seconds"),
        "ready": check["ok"],
        "operator_information": {
            "product": {"hs_code": s["hs_code"], "description": s["description"]},
            "net_mass_kg": check["kg"],
            "country_of_production": "VN",
            "geolocation": {
                "plots": len(check["plot_ids"]),
                "file": f"{shipment_id}.geojson",
                "sha256": geojson_sha256,
                "format": "GeoJSON, WGS 84, theo mô tả của Hệ thống thông tin EUDR",
            },
            "date_or_time_range_of_production": {"from": check["harvest_from"], "to": check["harvest_to"]},
            "supplier": {
                "name": settings.company_name,
                "address": settings.company_address,
                "email": settings.company_email,
            },
            "recipient": {
                "name": s["importer_name"],
                "address": s["importer_address"],
                "email": s["importer_email"],
                "country": s["importer_country"],
            },
            "deforestation_free_and_legal": next(
                g for g in check["groups"] if g["group"] == "Không phá rừng, hợp pháp"
            ),
        },
        "shipping": {
            "contract_no": s["contract_no"],
            "container_no": s["container_no"],
            "seal_no": s["seal_no"],
            "etd": s["etd"],
        },
        "dds": {"reference": s["dds_reference"], "verification": s["dds_verification"]},
        "seven_groups": check["groups"],
        "traceability": {
            "purchase_lots": check["lots"],
            "households": len(check["households"]),
            "note": "Danh tính từng hộ lưu tại công ty; cung cấp cho cơ quan có thẩm quyền khi có yêu cầu.",
        },
    }


def trace(conn: sqlite3.Connection, shipment_id: str) -> list[dict]:
    """Shipment → batch → purchase lot → receipts, for internal audit. Household codes, not names."""
    out = []
    for b in conn.execute(
        """SELECT DISTINCT bo.batch_id FROM shipment_items si JOIN batch_outputs bo ON bo.id = si.output_id
           WHERE si.shipment_id = ? ORDER BY bo.batch_id""",
        (shipment_id,),
    ):
        lots = []
        for lid in [
            r["lot_id"] for r in conn.execute("SELECT lot_id FROM batch_lots WHERE batch_id = ?", (b[0],))
        ]:
            receipts, tickets, plots = eudr.lot_rows(conn, lid)
            lots.append(
                {
                    "lot": lid,
                    "receipts": [
                        {"id": r["id"], "kg": r["kg"], "received_at": r["received_at"]} for r in receipts
                    ],
                    "households": sorted({t["household_id"] for t in tickets}),
                    "plots": [p["id"] for p in plots],
                }
            )
        out.append({"batch": b[0], "lots": lots})
    return out


def plus_years(day: dt.date, years: int) -> dt.date:
    try:
        return day.replace(year=day.year + years)
    except ValueError:  # 29 February
        return day.replace(year=day.year + years, day=28)
