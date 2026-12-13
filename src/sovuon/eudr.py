"""EUDR rules on top of the stored records: sale-ticket checks, the 7 information groups of a lot, and the
GeoJSON package that the EU importer uploads with its due diligence statement.

GeoJSON follows the EUDR Information System description: WGS 84, [longitude, latitude], Point or Polygon,
polygons closed with at least four positions and no self-crossing, at most 6 decimals, optional properties
ProducerCountry (ISO2), ProductionPlace and Area (hectares, a number, for points). ProducerName is optional
and deliberately left out: the farmer's name stays with the company.
"""

from __future__ import annotations

import json
import sqlite3

from .config import Settings
from .geo import Issue

EU_PROPERTIES = {"ProducerName", "ProducerCountry", "ProductionPlace", "Area"}
MAX_PACKAGE_BYTES = 25 * 1024 * 1024


def vn(n: float) -> str:
    """Vietnamese number format: 10.740 rather than 10,740."""
    return f"{n:,.0f}".replace(",", ".")


def consent_given(conn: sqlite3.Connection, household_id: str) -> bool:
    row = conn.execute(
        "SELECT given FROM consents WHERE household_id = ? ORDER BY id DESC LIMIT 1", (household_id,)
    ).fetchone()
    return bool(row and row["given"])


def is_restricted(conn: sqlite3.Connection, household_id: str) -> bool:
    row = conn.execute("SELECT restricted FROM households WHERE id = ?", (household_id,)).fetchone()
    return bool(row and row["restricted"])


def ticket_plots(conn: sqlite3.Connection, code: str) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT p.* FROM ticket_plots tp JOIN plots p ON p.id = tp.plot_id WHERE tp.code = ? ORDER BY p.id",
        (code,),
    ).fetchall()


def sold_kg(conn: sqlite3.Connection, plot_id: str, season: str, exclude_code: str | None = None) -> float:
    """Coffee already sold from a plot this season. A ticket over several plots counts equally for each."""
    row = conn.execute(
        """
        SELECT COALESCE(SUM(t.kg * 1.0 / n.cnt), 0) AS kg
        FROM tickets t
        JOIN ticket_plots tp ON tp.code = t.code
        JOIN (SELECT code, COUNT(*) AS cnt FROM ticket_plots GROUP BY code) n ON n.code = t.code
        WHERE tp.plot_id = ? AND t.season = ? AND t.code IS NOT ?
        """,
        (plot_id, season, exclude_code),
    ).fetchone()
    return float(row["kg"])


def plot_capacity_kg(plot: sqlite3.Row, settings: Settings) -> float:
    area = plot["area_ha"] if plot["geom_type"] == "Polygon" and plot["area_ha"] else plot["declared_ha"]
    return float(area) * settings.yield_kg_per_ha


def ticket_issues(conn: sqlite3.Connection, code: str, settings: Settings) -> list[Issue]:
    t = conn.execute("SELECT * FROM tickets WHERE code = ?", (code,)).fetchone()
    if t is None:
        return [Issue("bad", "TICKET_NOT_FOUND", "Không tìm thấy phiếu.")]
    issues: list[Issue] = []
    if is_restricted(conn, t["household_id"]):
        issues.append(
            Issue(
                "bad",
                "RESTRICTED",
                "Hộ đã yêu cầu hạn chế xử lý hoặc xóa dữ liệu: không dùng cho hàng đi EU.",
            )
        )
    if not consent_given(conn, t["household_id"]):
        issues.append(
            Issue("bad", "NO_CONSENT", "Hộ chưa đồng ý chia sẻ dữ liệu: chưa dùng được cho hàng đi EU.")
        )
    plots = ticket_plots(conn, code)
    for p in plots:
        if p["blocking"]:
            bad = [i["message"] for i in json.loads(p["issues"]) if i["level"] == "bad"]
            issues.append(Issue("bad", "PLOT_NOT_READY", f"Thửa {p['id']} còn lỗi: {' '.join(bad)}"))
        has_harvest = conn.execute(
            "SELECT 1 FROM harvests WHERE plot_id = ? AND season = ?", (p["id"], t["season"])
        ).fetchone()
        if not has_harvest:
            issues.append(
                Issue("warn", "NO_HARVEST_RECORD", f"Thửa {p['id']} chưa ghi đợt hái vụ {t['season']}.")
            )
    capacity = sum(plot_capacity_kg(p, settings) for p in plots)
    previous = sum(sold_kg(conn, p["id"], t["season"], exclude_code=code) for p in plots)
    if previous + t["kg"] > capacity:
        issues.append(
            Issue(
                "warn",
                "OVER_YIELD",
                f"Tổng đã bán vụ này {vn(previous + t['kg'])} kg vượt mức hợp lý {vn(capacity)} kg của các thửa: "
                "cần hỏi nguồn hàng.",
            )
        )
    return issues


def lot_rows(
    conn: sqlite3.Connection, lot_id: str
) -> tuple[list[sqlite3.Row], list[sqlite3.Row], list[sqlite3.Row]]:
    receipts = conn.execute(
        "SELECT r.* FROM lot_receipts lr JOIN receipts r ON r.id = lr.receipt_id WHERE lr.lot_id = ? ORDER BY r.id",
        (lot_id,),
    ).fetchall()
    tickets = [
        conn.execute("SELECT * FROM tickets WHERE code = ?", (r["ticket_code"],)).fetchone() for r in receipts
    ]
    plot_ids: list[str] = []
    for t in tickets:
        for p in ticket_plots(conn, t["code"]):
            if p["id"] not in plot_ids:
                plot_ids.append(p["id"])
    plots = [conn.execute("SELECT * FROM plots WHERE id = ?", (pid,)).fetchone() for pid in plot_ids]
    return receipts, tickets, plots


def lot_check(conn: sqlite3.Connection, lot_id: str, settings: Settings) -> dict:
    lot = conn.execute("SELECT * FROM lots WHERE id = ?", (lot_id,)).fetchone()
    if lot is None:
        raise KeyError(lot_id)
    receipts, tickets, plots = lot_rows(conn, lot_id)
    issues_of = {p["id"]: json.loads(p["issues"]) for p in plots}
    kg = sum(r["kg"] for r in receipts)

    def codes(pid: str) -> set[str]:
        return {i["code"] for i in issues_of[pid] if i["level"] == "bad"}

    groups = [
        (
            "Không phá rừng, hợp pháp",
            [f"{p['id']} nằm trên vùng mất rừng" for p in plots if "DEFORESTATION" in codes(p["id"])]
            + [
                f"{p['id']} thiếu giấy tờ đất" for p in plots if not (p["land_doc_type"] and p["land_doc_no"])
            ],
            f"{len(plots)} thửa không giao vùng mất rừng ({plots[0]['forest_layer'] if plots else 'chưa có lớp'}), "
            "đủ giấy tờ đất",
        ),
        (
            "Mô tả sản phẩm",
            [] if lot["hs_code"] else ["thiếu mã HS"],
            f"HS {lot['hs_code']}, {lot['description']}",
        ),
        (
            "Khối lượng",
            [
                f"{t['code']} vượt năng suất hợp lý"
                for t in tickets
                if any(i.code == "OVER_YIELD" for i in ticket_issues(conn, t["code"], settings))
            ]
            + ([] if receipts else ["lô chưa có phiếu nào"]),
            f"{vn(kg)} kg tịnh",
        ),
        ("Quốc gia", [f"{p['id']} ngoài Việt Nam" for p in plots if "OUTSIDE_VN" in codes(p["id"])], "VN"),
        (
            "Tọa độ thửa",
            [f"{p['id']} còn lỗi tọa độ" for p in plots if codes(p["id"]) - {"DEFORESTATION"}],
            f"{sum(p['geom_type'] == 'Polygon' for p in plots)} đa giác, {sum(p['geom_type'] == 'Point' for p in plots)} điểm",
        ),
        (
            "Thời gian thu hoạch",
            [
                f"{p['id']} chưa ghi đợt hái vụ {t['season']}"
                for t in tickets
                for p in ticket_plots(conn, t["code"])
                if not conn.execute(
                    "SELECT 1 FROM harvests WHERE plot_id = ? AND season = ?", (p["id"], t["season"])
                ).fetchone()
            ],
            ", ".join(sorted({t["season"] for t in tickets})) or "chưa có",
        ),
        (
            "Định danh, đồng ý",
            [
                f"hộ {t['household_id']} chưa đồng ý chia sẻ"
                for t in tickets
                if not consent_given(conn, t["household_id"])
            ]
            + [
                f"hộ {hid} đã yêu cầu hạn chế xử lý hoặc xóa: chỉ được lưu"
                for hid in sorted({t["household_id"] for t in tickets})
                if is_restricted(conn, hid)
            ],
            f"{len({t['household_id'] for t in tickets})} hộ, {len({r['agent_user'] for r in receipts})} đại lý có hồ sơ",
        ),
    ]
    out = [
        {"group": g, "ok": not problems, "problems": problems, "summary": summary}
        for g, problems, summary in groups
    ]
    return {
        "lot_id": lot_id,
        "ok": all(g["ok"] for g in out),
        "kg": kg,
        "groups": out,
        "plot_ids": [p["id"] for p in plots],
    }


def plots_geojson(conn: sqlite3.Connection, plots: list[sqlite3.Row]) -> dict:
    features = []
    for p in plots:
        hh = conn.execute(
            "SELECT commune, province FROM households WHERE id = ?", (p["household_id"],)
        ).fetchone()
        props: dict = {"ProducerCountry": "VN", "ProductionPlace": f"{hh['commune']}, {hh['province']}"}
        coords = json.loads(p["coordinates"])
        if p["geom_type"] == "Point":
            props["Area"] = round(float(p["declared_ha"]), 4)
            geometry = {"type": "Point", "coordinates": [round(coords[0], 6), round(coords[1], 6)]}
        else:
            ring = [[round(lon, 6), round(lat, 6)] for lon, lat in coords]
            if ring[0] != ring[-1]:
                ring.append(ring[0])
            geometry = {"type": "Polygon", "coordinates": [ring]}
        features.append({"type": "Feature", "properties": props, "geometry": geometry})
    return {"type": "FeatureCollection", "features": features}


def _dec(x: float) -> int:
    text = repr(float(x))
    return len(text.split(".")[1]) if "." in text and "e" not in text else 0


def validate_eu_geojson(fc: dict) -> list[str]:
    """Structural checks against the EUDR Information System's GeoJSON description."""
    errors: list[str] = []
    if fc.get("type") != "FeatureCollection":
        errors.append("top level must be a FeatureCollection")
    if len(json.dumps(fc).encode()) > MAX_PACKAGE_BYTES:
        errors.append("package larger than 25 MB")
    for n, f in enumerate(fc.get("features", [])):
        g, props = f.get("geometry") or {}, f.get("properties") or {}
        gtype = g.get("type")
        if gtype not in {"Point", "MultiPoint", "Polygon", "MultiPolygon"}:
            errors.append(f"feature {n}: geometry type {gtype} is not accepted")
            continue
        positions = (
            [g["coordinates"]] if gtype == "Point" else [pt for ring in g["coordinates"] for pt in ring]
        )
        if gtype == "Polygon":
            if len(g["coordinates"]) != 1:
                errors.append(f"feature {n}: polygons with holes are not processed")
            ring = g["coordinates"][0]
            if len(ring) < 4 or ring[0] != ring[-1]:
                errors.append(f"feature {n}: polygon needs at least 4 positions, first equal to last")
        for lon, lat in positions:
            if not (-180 <= lon <= 180 and -90 <= lat <= 90):
                errors.append(f"feature {n}: position out of range (is it [longitude, latitude]?)")
            if _dec(lon) > 6 or _dec(lat) > 6:
                errors.append(f"feature {n}: more than 6 decimals")
        if "Area" in props and not isinstance(props["Area"], (int, float)):
            errors.append(f"feature {n}: Area must be a number")
        pc = props.get("ProducerCountry")
        if pc is not None and not (isinstance(pc, str) and len(pc) == 2 and pc.isupper()):
            errors.append(f"feature {n}: ProducerCountry must be an ISO2 code")
        unknown = set(props) - EU_PROPERTIES
        if unknown:
            errors.append(f"feature {n}: properties {sorted(unknown)} are ignored by the EU system")
    return errors
