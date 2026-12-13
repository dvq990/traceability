from __future__ import annotations

import pytest
from shapely.geometry import Polygon

from sovuon import config, geo

S = config.load()
FOREST = [Polygon([(108.0528, 12.7041), (108.0556, 12.7046), (108.0560, 12.7012), (108.0533, 12.7006)])]


def codes(
    geom_type,
    coords,
    declared=1.0,
    acc=5.0,
    doc=("Giấy chứng nhận QSDĐ", "CS 1"),
    hh="H1",
    neighbours=(),
    source="gps",
):
    issues, area = geo.check_plot(
        geom_type, coords, declared, acc, doc[0], doc[1], hh, neighbours, FOREST, S, source=source
    )
    return {i.code for i in issues}, area


def square(lon, lat, side_m):
    dlon = side_m / (111320 * 0.9756)  # cos(12.7°)
    dlat = side_m / 110574
    return [[lon, lat], [lon + dlon, lat], [lon + dlon, lat + dlat], [lon, lat + dlat]]


def test_clean_point_has_no_issues():
    found, _ = codes("Point", [108.044613, 12.705842])
    assert found == set()


def test_low_precision_from_paper_records_is_blocked():
    found, _ = codes("Point", [108.0472, 12.7081], source="import")
    assert "PRECISION_LOW" in found


def test_gps_reading_is_not_judged_by_how_many_decimals_it_prints():
    found, _ = codes("Point", [108.0472, 12.7081], source="gps")
    assert "PRECISION_LOW" not in found


def test_swapped_longitude_latitude_is_outside_vietnam():
    found, _ = codes("Point", [12.705842, 108.044613])
    assert "OUTSIDE_VN" in found


def test_four_hectares_or_more_needs_a_polygon():
    found, _ = codes("Point", [108.044613, 12.705842], declared=4.6)
    assert "POLYGON_REQUIRED" in found
    found, _ = codes("Point", [108.044613, 12.705842], declared=3.9)
    assert "POLYGON_REQUIRED" not in found


def test_bow_tie_polygon_is_self_intersecting():
    a, b, c, d = square(108.0420, 12.6990, 120)
    found, _ = codes("Polygon", [a, c, b, d])
    assert "SELF_INTERSECTION" in found


def test_geodesic_area_of_a_100_m_square_is_about_one_hectare():
    _, area = codes("Polygon", square(108.0420, 12.6990, 100))
    assert area == pytest.approx(1.0, rel=0.02)


def test_area_mismatch_is_a_warning_not_a_block():
    found, _ = codes("Polygon", square(108.0420, 12.6990, 100), declared=2.0)
    assert "AREA_MISMATCH" in found


def test_plot_on_forest_lost_after_2020_is_blocked():
    found, _ = codes("Polygon", square(108.0535, 12.7020, 80))
    assert "DEFORESTATION" in found
    found, _ = codes("Point", [108.054500, 12.702500])
    assert "DEFORESTATION" in found


def test_overlap_only_counts_other_households():
    other = geo.Neighbour("H2-T1", "H2", geo.build_geometry("Polygon", square(108.0420, 12.6990, 100)))
    mine = geo.Neighbour("H1-T9", "H1", geo.build_geometry("Polygon", square(108.0420, 12.6990, 100)))
    found, _ = codes("Polygon", square(108.04205, 12.69905, 100), neighbours=[other])
    assert "OVERLAP" in found
    found, _ = codes("Polygon", square(108.04205, 12.69905, 100), neighbours=[mine])
    assert "OVERLAP" not in found


def test_missing_land_document_is_flagged():
    found, _ = codes("Point", [108.044613, 12.705842], doc=(None, None))
    assert "LAND_DOCUMENT_MISSING" in found
