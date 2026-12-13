"""Settings read from environment variables, with defaults that work for a local demo."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
REPO_DIR = PACKAGE_DIR.parents[1]


@dataclass(frozen=True)
class Settings:
    db_path: str
    web_dir: Path
    forest_layer: Path
    yield_kg_per_ha: (
        float  # plausible green-coffee yield per hectare per season; above it, ask where it came from
    )
    gps_accuracy_max_m: float
    polygon_required_ha: float  # EUDR: plots of 4 ha or more need a polygon
    area_tolerance: float  # drawn vs declared area
    duplicate_point_m: float
    # the data controller named in the privacy notice and as the supplier in the shipment dossier
    company_name: str
    company_address: str
    company_email: str
    company_phone: str
    storage_location: str
    retention_years: int  # EUDR: information kept 5 years
    session_days: int
    max_failed_logins: int
    lock_minutes: int
    min_recovery: float  # processing: (graded output + by-products) / input; below it, ask about the loss


def load() -> Settings:
    env = os.environ.get
    return Settings(
        db_path=env("SOVUON_DB", "sovuon.db"),
        web_dir=Path(env("SOVUON_WEB", str(REPO_DIR / "web"))),
        forest_layer=Path(
            env("SOVUON_FOREST_LAYER", str(PACKAGE_DIR / "data" / "forest_loss_sample.geojson"))
        ),
        yield_kg_per_ha=float(env("SOVUON_YIELD_KG_HA", "4000")),
        gps_accuracy_max_m=float(env("SOVUON_GPS_ACCURACY_MAX_M", "15")),
        polygon_required_ha=4.0,
        area_tolerance=0.3,
        duplicate_point_m=10.0,
        company_name=env("SOVUON_COMPANY_NAME", "Công ty XNK mẫu"),
        company_address=env("SOVUON_COMPANY_ADDRESS", "Số 1 đường Mẫu, phường Mẫu, tỉnh Đắk Lắk, Việt Nam"),
        company_email=env("SOVUON_COMPANY_EMAIL", "dulieu@example.com"),
        company_phone=env("SOVUON_COMPANY_PHONE", "0262 000 000"),
        storage_location=env("SOVUON_STORAGE_LOCATION", "máy chủ của công ty đặt tại Việt Nam"),
        retention_years=int(env("SOVUON_RETENTION_YEARS", "5")),
        session_days=int(env("SOVUON_SESSION_DAYS", "30")),
        max_failed_logins=5,
        lock_minutes=15,
        min_recovery=float(env("SOVUON_MIN_RECOVERY", "0.95")),
    )
