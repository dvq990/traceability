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
        float  # plausible green-coffee yield per hectare per season; above it, ask where the coffee came from
    )
    gps_accuracy_max_m: float
    polygon_required_ha: float  # EUDR: plots of 4 ha or more need a polygon
    area_tolerance: float  # drawn vs declared area
    duplicate_point_m: float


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
    )
