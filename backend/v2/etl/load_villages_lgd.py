"""Idempotent offline ETL loading TELANGANA.shp/dbf/prj into villages_lgd.

Usage (from backend/ using .venv-ml):
    .venv-ml/Scripts/python.exe -m v2.etl.load_villages_lgd
"""

from __future__ import annotations

import csv
import json
import math
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import shapefile
from pyproj import CRS, Transformer
from sqlalchemy.orm import Session

BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from services.weather_data import _load_rainfall_dataset  # noqa: E402
from v2.db.models import VillageLGD  # noqa: E402
from v2.db.session import get_session_factory  # noqa: E402

SHAPEFILE_DIR = BACKEND_DIR / "data" / "TELANGANA"
SHP_PATH = SHAPEFILE_DIR / "TELANGANA.shp"
PRJ_PATH = SHAPEFILE_DIR / "TELANGANA.prj"
SOIL_P3_CSV = BACKEND_DIR / "data" / "ml_p3" / "soilgrids_recovered_12districts.csv"

# Verified aliases between 33-district LGD shapefile names and P3 12-district soil CSV.
DISTRICT_SOIL_ALIASES: dict[str, str] = {
    "BHADRADRI KOTHAGUDEM": "B. KOTHAGUDEM",
    "RANGA REDDY": "RANGAREDDY",
}

SOIL_VALUE_COLUMNS = [
    "soil_bdod_0_5cm",
    "soil_bdod_5_15cm",
    "soil_clay_0_5cm",
    "soil_clay_5_15cm",
    "soil_phh2o_0_5cm",
    "soil_phh2o_5_15cm",
    "soil_sand_0_5cm",
    "soil_sand_5_15cm",
    "soil_silt_0_5cm",
    "soil_silt_5_15cm",
    "soil_soc_0_5cm",
    "soil_soc_5_15cm",
]

# Conservative Telangana WGS84 bounding box guard (with small buffer for border polygons).
TG_LAT_MIN, TG_LAT_MAX = 15.5, 20.2
TG_LON_MIN, TG_LON_MAX = 77.0, 81.6


def _load_source_crs(prj_path: Path = PRJ_PATH) -> tuple[CRS, str]:
    if not prj_path.exists():
        raise FileNotFoundError(f"Shapefile projection file missing: {prj_path}")
    wkt = prj_path.read_text(encoding="utf-8").strip()
    if not wkt:
        raise ValueError(f"Shapefile projection file is empty: {prj_path}")
    crs = CRS.from_wkt(wkt)
    if crs.is_geographic:
        raise ValueError(
            f"Expected projected CRS in {prj_path.name}, got geographic CRS {crs.name}"
        )
    return crs, crs.name or "LCC_WGS84"


def _ring_signed_area_and_centroid(points: list[tuple[float, float]]) -> tuple[float, float, float]:
    """Compute signed area and centroid of a single planar polygon ring."""
    if len(points) < 3:
        return 0.0, 0.0, 0.0
    area2 = 0.0
    cx = 0.0
    cy = 0.0
    n = len(points)
    for i in range(n - 1):
        x0, y0 = points[i]
        x1, y1 = points[i + 1]
        cross = x0 * y1 - x1 * y0
        area2 += cross
        cx += (x0 + x1) * cross
        cy += (y0 + y1) * cross
    if points[0] != points[-1]:
        x0, y0 = points[-1]
        x1, y1 = points[0]
        cross = x0 * y1 - x1 * y0
        area2 += cross
        cx += (x0 + x1) * cross
        cy += (y0 + y1) * cross
    if abs(area2) < 1e-6:
        return 0.0, 0.0, 0.0
    factor = 1.0 / (3.0 * area2)
    return 0.5 * area2, cx * factor, cy * factor


def _polygon_centroid(shape: shapefile.Shape) -> tuple[float, float]:
    """Area-weighted centroid across multi-part shapefile polygon rings."""
    parts = list(shape.parts) + [len(shape.points)]
    total_area = 0.0
    wx = 0.0
    wy = 0.0
    for idx in range(len(parts) - 1):
        ring = [(float(p[0]), float(p[1])) for p in shape.points[parts[idx] : parts[idx + 1]]]
        area, cx, cy = _ring_signed_area_and_centroid(ring)
        total_area += area
        wx += area * cx
        wy += area * cy
    if abs(total_area) > 1e-6:
        return wx / total_area, wy / total_area
    # Degenerate polygon fallback: projected bounding-box midpoint.
    xmin, ymin, xmax, ymax = shape.bbox
    return 0.5 * (xmin + xmax), 0.5 * (ymin + ymax)


def _load_p3_soil_lookup(soil_csv: Path = SOIL_P3_CSV) -> dict[str, tuple[str, str | None]]:
    """Map normalized district name -> (soil_status, soil_profile_json)."""
    lookup: dict[str, tuple[str, str | None]] = {}
    if not soil_csv.exists():
        return lookup
    with soil_csv.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            dist = (row.get("district") or "").strip().upper()
            sampling_status = (row.get("sampling_status") or "").strip().upper()
            if dist == "HYDERABAD" or sampling_status == "UNRECOVERED_MASKED":
                lookup[dist] = ("UNKNOWN_URBAN_MASKED", None)
                continue
            values: dict[str, float | None] = {}
            for col in SOIL_VALUE_COLUMNS:
                raw = (row.get(col) or "").strip()
                values[col] = float(raw) if raw else None
            if all(v is None for v in values.values()):
                lookup[dist] = ("UNKNOWN_URBAN_MASKED", None)
                continue
            profile = {
                "source": "ISRIC_SOILGRIDS_V2_P3_RECOVERY",
                "proxy_level": "DISTRICT_RURAL_PROXY",
                "sampled_district": dist,
                "sampled_village": (row.get("sampled_village") or "").strip() or None,
                "sampled_mandal": (row.get("sampled_mandal") or "").strip() or None,
                "sampling_status": sampling_status,
                "dist_from_hq_km": float(row["dist_from_hq_km"])
                if (row.get("dist_from_hq_km") or "").strip()
                else None,
                "note": (
                    "250 m modeled district rural proxy point; NOT a village-specific "
                    "or lab-tested farm soil sample."
                ),
                "measurements": values,
            }
            lookup[dist] = ("DISTRICT_RURAL_PROXY", json.dumps(profile, sort_keys=True))
    return lookup


def _nearest_imd_batch(
    lats: np.ndarray, lons: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Vectorized Haversine match to the frozen IMD 0.25-deg rainfall grid."""
    grid_lats, grid_lons, grid_lats_rad, grid_lons_rad, _ = _load_rainfall_dataset()
    lats_rad = np.radians(lats)[:, None]
    lons_rad = np.radians(lons)[:, None]
    dlat = grid_lats_rad[None, :] - lats_rad
    dlon = grid_lons_rad[None, :] - lons_rad
    a = np.sin(dlat / 2.0) ** 2 + np.cos(lats_rad) * np.cos(grid_lats_rad[None, :]) * (
        np.sin(dlon / 2.0) ** 2
    )
    a = np.clip(a, 0.0, 1.0)
    dist_km = 6371.0 * 2.0 * np.arctan2(np.sqrt(a), np.sqrt(1.0 - a))
    idx = np.argmin(dist_km, axis=1)
    return grid_lats[idx], grid_lons[idx], dist_km[np.arange(len(lats)), idx]


def _resolve_soil(
    district_name: str, soil_lookup: dict[str, tuple[str, str | None]]
) -> tuple[str, str | None]:
    key = district_name.strip().upper()
    alias_key = DISTRICT_SOIL_ALIASES.get(key, key)
    if alias_key in soil_lookup:
        return soil_lookup[alias_key]
    return ("UNAVAILABLE_NOT_SAMPLED", None)


def load_villages_into_db(
    session: Session,
    shp_path: Path = SHP_PATH,
    prj_path: Path = PRJ_PATH,
    soil_csv: Path = SOIL_P3_CSV,
) -> dict[str, Any]:
    """Parse TELANGANA shapefile, transform CRS to WGS84, and idempotently upsert rows."""
    if not shp_path.exists():
        raise FileNotFoundError(f"Telangana shapefile missing: {shp_path}")

    src_crs, crs_name = _load_source_crs(prj_path)
    transformer = Transformer.from_crs(src_crs, CRS.from_epsg(4326), always_xy=True)
    soil_lookup = _load_p3_soil_lookup(soil_csv)

    sf = shapefile.Reader(str(shp_path))
    field_names = [f[0] for f in sf.fields[1:]]

    raw_rows: list[dict[str, Any]] = []
    cxs: list[float] = []
    cys: list[float] = []
    minxs: list[float] = []
    minys: list[float] = []
    maxxs: list[float] = []
    maxys: list[float] = []

    for shape_rec in sf.iterShapeRecords():
        rec = dict(zip(field_names, shape_rec.record))
        cx, cy = _polygon_centroid(shape_rec.shape)
        xmin, ymin, xmax, ymax = (float(v) for v in shape_rec.shape.bbox)
        raw_rows.append(rec)
        cxs.append(cx)
        cys.append(cy)
        minxs.append(xmin)
        minys.append(ymin)
        maxxs.append(xmax)
        maxys.append(ymax)

    lons_arr, lats_arr = transformer.transform(np.asarray(cxs), np.asarray(cys))
    # Transform all 4 bbox corners accurately for curved LCC meridians.
    bl_lon, bl_lat = transformer.transform(np.asarray(minxs), np.asarray(minys))
    br_lon, br_lat = transformer.transform(np.asarray(maxxs), np.asarray(minys))
    tl_lon, tl_lat = transformer.transform(np.asarray(minxs), np.asarray(maxys))
    tr_lon, tr_lat = transformer.transform(np.asarray(maxxs), np.asarray(maxys))

    min_lons = np.minimum.reduce([bl_lon, br_lon, tl_lon, tr_lon])
    max_lons = np.maximum.reduce([bl_lon, br_lon, tl_lon, tr_lon])
    min_lats = np.minimum.reduce([bl_lat, br_lat, tl_lat, tr_lat])
    max_lats = np.maximum.reduce([bl_lat, br_lat, tl_lat, tr_lat])

    imd_lats, imd_lons, imd_dists = _nearest_imd_batch(
        np.asarray(lats_arr, dtype=np.float64),
        np.asarray(lons_arr, dtype=np.float64),
    )

    now = datetime.now(timezone.utc)
    existing_ids = {row[0] for row in session.query(VillageLGD.id).all()}
    to_insert: list[dict[str, Any]] = []
    to_update: list[dict[str, Any]] = []

    category_counts: Counter[str] = Counter()
    soil_status_counts: Counter[str] = Counter()
    districts: set[str] = set()
    mandals: set[tuple[str, str]] = set()
    lgd_codes: set[str] = set()

    for i, rec in enumerate(raw_rows):
        object_id = int(rec["OBJECTID"])
        lat = float(lats_arr[i])
        lon = float(lons_arr[i])
        if not (math.isfinite(lat) and math.isfinite(lon)):
            raise ValueError(f"Non-finite transformed coordinates for OBJECTID={object_id}")
        if not (TG_LAT_MIN <= lat <= TG_LAT_MAX and TG_LON_MIN <= lon <= TG_LON_MAX):
            raise ValueError(
                f"Transformed coordinates out of Telangana bounds for OBJECTID={object_id}: "
                f"({lat:.5f}, {lon:.5f})"
            )

        district = str(rec["DISTRICT"] or "").strip()
        mandal = str(rec["Sub_dist"] or "").strip()
        category = str(rec["Vill_cat"] or "").strip().upper()
        lgd_code = str(rec["Vill_LGD"] or "").strip()
        soil_status, soil_json = _resolve_soil(district, soil_lookup)
        raw_area = rec.get("Shape_Area")
        area_sq_km = round(float(raw_area) / 1_000_000.0, 4) if raw_area is not None else None

        payload = {
            "id": object_id,
            "lgd_code": lgd_code,
            "name": str(rec["Vill_name"] or "").strip(),
            "mandal": mandal,
            "subdis_lgd": str(rec["Subdis_LGD"] or "").strip(),
            "subdis_type": str(rec["Subdis_Typ"] or "MANDAL").strip(),
            "district": district,
            "dist_lgd": str(rec["Dist_LGD"] or "").strip(),
            "state_lgd": str(rec["STATE_LGD"] or "36").strip(),
            "category": category,
            "lat": round(lat, 6),
            "lon": round(lon, 6),
            "bbox_min_lat": round(float(min_lats[i]), 6),
            "bbox_min_lon": round(float(min_lons[i]), 6),
            "bbox_max_lat": round(float(max_lats[i]), 6),
            "bbox_max_lon": round(float(max_lons[i]), 6),
            "area_sq_km": area_sq_km,
            "nearest_imd_lat": float(imd_lats[i]),
            "nearest_imd_lon": float(imd_lons[i]),
            "nearest_imd_dist_km": round(float(imd_dists[i]), 2),
            "soil_status": soil_status,
            "soil_profile_json": soil_json,
            "source_crs_name": crs_name,
            "etl_loaded_at": now,
        }

        if object_id in existing_ids:
            to_update.append(payload)
        else:
            to_insert.append(payload)

        category_counts[category] += 1
        soil_status_counts[soil_status] += 1
        districts.add(district)
        mandals.add((district, mandal))
        lgd_codes.add(lgd_code)

    if to_insert:
        session.bulk_insert_mappings(VillageLGD, to_insert)
    if to_update:
        session.bulk_update_mappings(VillageLGD, to_update)
    session.commit()

    return {
        "source_crs_name": crs_name,
        "source_crs_wkt_verified": True,
        "target_crs": "EPSG:4326",
        "total_polygons": len(raw_rows),
        "inserted": len(to_insert),
        "updated": len(to_update),
        "unique_lgd_codes": len(lgd_codes),
        "districts": len(districts),
        "mandals": len(mandals),
        "categories": dict(sorted(category_counts.items())),
        "soil_statuses": dict(sorted(soil_status_counts.items())),
        "lat_range": [round(float(np.min(lats_arr)), 6), round(float(np.max(lats_arr)), 6)],
        "lon_range": [round(float(np.min(lons_arr)), 6), round(float(np.max(lons_arr)), 6)],
        "max_nearest_imd_dist_km": round(float(np.max(imd_dists)), 2),
    }


def main() -> None:
    session_factory = get_session_factory()
    with session_factory() as session:
        summary = load_villages_into_db(session)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
