"""Plot geometry checks.

Every check returns an Issue with a stable code (for software and support staff) and a plain Vietnamese
message (for the farmer or the agent standing in the field). "bad" blocks the plot from EU-bound coffee;
"warn" is shown but does not block.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from pyproj import Geod
from shapely.geometry import Point, Polygon, shape
from shapely.validation import explain_validity

from .config import Settings

GEOD = Geod(ellps="WGS84")
VN_BBOX = (102.1, 8.2, 109.5, 23.4)  # lon_min, lat_min, lon_max, lat_max


@dataclass(frozen=True)
class Issue:
    level: str  # "bad" | "warn"
    code: str
    message: str

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class Neighbour:
    plot_id: str
    household_id: str
    geom: Point | Polygon


def decimals(x: float) -> int:
    text = repr(float(x))
    if "e" in text or "." not in text:
        return 0
    return len(text.split(".")[1])


def build_geometry(geom_type: str, coordinates: Sequence) -> Point | Polygon:
    """Point: [lon, lat]. Polygon: a single outer ring of [lon, lat] pairs, closed or not."""
    if geom_type == "Point":
        lon, lat = coordinates
        return Point(float(lon), float(lat))
    if geom_type == "Polygon":
        ring = [(float(lon), float(lat)) for lon, lat in coordinates]
        if len(ring) >= 2 and ring[0] == ring[-1]:
            ring = ring[:-1]
        if len(ring) < 3:
            raise ValueError("polygon needs at least 3 distinct corners")
        return Polygon(ring)
    raise ValueError(f"unsupported geometry type {geom_type!r}")


def area_ha(geom: Point | Polygon) -> float:
    if isinstance(geom, Polygon):
        return abs(GEOD.geometry_area_perimeter(geom)[0]) / 10_000
    return 0.0


def distance_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    return GEOD.inv(a[0], a[1], b[0], b[1])[2]


def load_forest_layer(path: Path) -> tuple[list[Polygon], str]:
    """Polygons of forest lost after 31/12/2020. The bundled file is a sample for the demo area."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    polys = [shape(f["geometry"]) for f in data.get("features", [])]
    version = data.get("name") or Path(path).name
    return polys, version


def check_plot(
    geom_type: str,
    coordinates: Sequence | None,
    declared_ha: float,
    gps_accuracy_m: float | None,
    land_doc_type: str | None,
    land_doc_no: str | None,
    household_id: str,
    neighbours: Iterable[Neighbour],
    forest: Sequence[Polygon],
    settings: Settings,
    source: str = "gps",
) -> tuple[list[Issue], float]:
    issues: list[Issue] = []

    def add(level: str, code: str, msg: str) -> None:
        issues.append(Issue(level, code, msg))

    if not land_doc_type or not land_doc_no:
        add("warn", "LAND_DOCUMENT_MISSING", "Chưa có giấy tờ quyền sử dụng đất hoặc hợp đồng thuê.")
    if not coordinates:
        add("bad", "NO_GEOMETRY", "Chưa có vị trí thửa.")
        return issues, 0.0

    try:
        geom = build_geometry(geom_type, coordinates)
    except ValueError:
        add("bad", "TOO_FEW_VERTICES", "Cần ít nhất 3 góc khác nhau.")
        return issues, 0.0

    pts = list(geom.exterior.coords)[:-1] if isinstance(geom, Polygon) else [(geom.x, geom.y)]
    # A phone GPS reading carries full precision; few decimals mean the numbers were copied from paper.
    if not source.startswith("gps") and any(decimals(lon) < 5 or decimals(lat) < 5 for lon, lat in pts):
        add(
            "bad",
            "PRECISION_LOW",
            "Tọa độ thiếu số sau dấu phẩy, sai lệch có thể tới vài chục mét. Đo lại tại vườn.",
        )
    lon_min, lat_min, lon_max, lat_max = VN_BBOX
    if any(not (lon_min <= lon <= lon_max and lat_min <= lat <= lat_max) for lon, lat in pts):
        add("bad", "OUTSIDE_VN", "Vị trí nằm ngoài Việt Nam: có thể bị đảo kinh độ và vĩ độ.")
    if gps_accuracy_m is not None and gps_accuracy_m > settings.gps_accuracy_max_m:
        add("warn", "GPS_ACCURACY", f"GPS sai số {gps_accuracy_m:.0f} m. Đứng yên thêm nửa phút rồi lấy lại.")

    area = area_ha(geom)
    if isinstance(geom, Point) and declared_ha >= settings.polygon_required_ha:
        add("bad", "POLYGON_REQUIRED", "Thửa từ 4 ha trở lên phải đi quanh vườn để vẽ đa giác.")
    if isinstance(geom, Polygon):
        if not geom.is_valid:
            reason = explain_validity(geom)
            if "Self-intersection" in reason or "Ring Self-intersection" in reason:
                add(
                    "bad",
                    "SELF_INTERSECTION",
                    "Ranh giới tự cắt nhau, thường do bấm góc sai thứ tự. Vẽ lại theo một chiều.",
                )
            else:
                add("bad", "INVALID_POLYGON", f"Đa giác không hợp lệ ({reason}).")
        if any(distance_m(pts[i], pts[i - 1]) < 1 for i in range(1, len(pts))):
            add("warn", "DUPLICATE_VERTEX", "Có hai góc trùng nhau.")
        if declared_ha > 0 and abs(area - declared_ha) / declared_ha > settings.area_tolerance:
            add(
                "warn",
                "AREA_MISMATCH",
                f"Diện tích vẽ {area:.2f} ha lệch nhiều so với khai {declared_ha:.2f} ha.",
            )

    for n in neighbours:
        if n.household_id == household_id:
            continue
        if (
            isinstance(geom, Polygon)
            and isinstance(n.geom, Polygon)
            and geom.is_valid
            and geom.intersects(n.geom)
        ):
            if geom.intersection(n.geom).area > 0:
                add("warn", "OVERLAP", f"Chồng lấn với thửa {n.plot_id} của hộ khác.")
        if isinstance(geom, Point) and isinstance(n.geom, Point):
            if distance_m((geom.x, geom.y), (n.geom.x, n.geom.y)) < settings.duplicate_point_m:
                add("warn", "DUPLICATE_POINT", f"Gần như trùng điểm với thửa {n.plot_id} của hộ khác.")

    footprint = geom if isinstance(geom, Polygon) and geom.is_valid else geom
    if any(footprint.intersects(f) for f in forest):
        add("bad", "DEFORESTATION", "Thửa nằm trên vùng mất rừng sau 31/12/2020. Không đưa vào hàng đi EU.")

    return issues, area


def is_blocking(issues: Iterable[Issue | dict]) -> bool:
    return any((i.level if isinstance(i, Issue) else i["level"]) == "bad" for i in issues)
