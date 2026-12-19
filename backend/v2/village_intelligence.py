"""Village-level LGD intelligence lookups with mandatory spatial provenance."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from v2.db.models import VillageLGD
from v2.schemas import SpatialProvenance, VillageDetailResponse, VillageSummaryOut

SOIL_RESOLUTION_LABELS = {
    "DISTRICT_RURAL_PROXY": "250m_ISRIC_SOILGRIDS_V2 (single district rural proxy point)",
    "UNKNOWN_URBAN_MASKED": "UNAVAILABLE (urban masked; no valid ISRIC pixel in Hyderabad)",
    "UNAVAILABLE_NOT_SAMPLED": "UNAVAILABLE (district not in P3 12-district SoilGrids sample)",
}


def build_spatial_provenance(
    soil_status: str,
    user_entity_level: str = "VILLAGE",
) -> SpatialProvenance:
    """Build explicit provenance block guaranteeing field_level_calibrated=False."""
    return SpatialProvenance(
        user_entity_level=user_entity_level,
        soil_source_resolution=SOIL_RESOLUTION_LABELS.get(soil_status, "UNAVAILABLE"),
        soil_status=soil_status,
        field_level_calibrated=False,
    )


def _to_summary(row: VillageLGD) -> VillageSummaryOut:
    return VillageSummaryOut(
        object_id=row.id,
        lgd_code=row.lgd_code,
        name=row.name,
        mandal=row.mandal,
        subdis_lgd=row.subdis_lgd,
        district=row.district,
        dist_lgd=row.dist_lgd,
        category=row.category,
        lat=row.lat,
        lon=row.lon,
        nearest_grid_cell={
            "lat": row.nearest_imd_lat,
            "lon": row.nearest_imd_lon,
            "distance_km": row.nearest_imd_dist_km,
        },
        soil_status=row.soil_status,
    )


def search_villages(
    db: Session,
    district: str | None = None,
    mandal: str | None = None,
    q: str | None = None,
    category: str = "RURAL",
    limit: int = 25,
    offset: int = 0,
) -> tuple[int, list[VillageSummaryOut]]:
    """Search pre-indexed Telangana LGD villages with strict pagination bounds."""
    filters = []
    if category and category.strip().upper() != "ALL":
        filters.append(func.upper(VillageLGD.category) == category.strip().upper())
    if district and district.strip():
        filters.append(func.upper(VillageLGD.district) == district.strip().upper())
    if mandal and mandal.strip():
        filters.append(func.upper(VillageLGD.mandal) == mandal.strip().upper())
    if q and q.strip():
        term = f"%{q.strip()}%"
        filters.append(
            or_(
                VillageLGD.name.ilike(term),
                VillageLGD.mandal.ilike(term),
                VillageLGD.lgd_code.ilike(term),
            )
        )

    count_stmt = select(func.count(VillageLGD.id))
    data_stmt = select(VillageLGD)
    if filters:
        count_stmt = count_stmt.where(*filters)
        data_stmt = data_stmt.where(*filters)

    total = int(db.execute(count_stmt).scalar_one())
    rows = (
        db.execute(
            data_stmt.order_by(VillageLGD.district, VillageLGD.mandal, VillageLGD.name, VillageLGD.id)
            .limit(limit)
            .offset(offset)
        )
        .scalars()
        .all()
    )
    return total, [_to_summary(r) for r in rows]


def get_village_detail(
    db: Session,
    lgd_code: str,
    object_id: int | None = None,
) -> VillageDetailResponse | None:
    """Return village detail by Vill_LGD (and optional shapefile OBJECTID disambiguator)."""
    code = lgd_code.strip()
    matches = (
        db.execute(
            select(VillageLGD)
            .where(VillageLGD.lgd_code == code)
            .order_by(VillageLGD.id)
        )
        .scalars()
        .all()
    )
    if not matches:
        return None

    selected = matches[0]
    if object_id is not None:
        found = next((m for m in matches if m.id == object_id), None)
        if found is None:
            return None
        selected = found

    soil_profile: dict[str, Any] | None = None
    if selected.soil_profile_json:
        soil_profile = json.loads(selected.soil_profile_json)

    mandal_matches = [
        {
            "object_id": m.id,
            "name": m.name,
            "mandal": m.mandal,
            "district": m.district,
            "category": m.category,
        }
        for m in matches
    ]

    return VillageDetailResponse(
        object_id=selected.id,
        lgd_code=selected.lgd_code,
        name=selected.name,
        mandal=selected.mandal,
        subdis_lgd=selected.subdis_lgd,
        subdis_type=selected.subdis_type,
        district=selected.district,
        dist_lgd=selected.dist_lgd,
        state_lgd=selected.state_lgd,
        category=selected.category,
        lat=selected.lat,
        lon=selected.lon,
        bbox={
            "min_lat": selected.bbox_min_lat,
            "min_lon": selected.bbox_min_lon,
            "max_lat": selected.bbox_max_lat,
            "max_lon": selected.bbox_max_lon,
        },
        area_sq_km=selected.area_sq_km,
        nearest_grid_cell={
            "lat": selected.nearest_imd_lat,
            "lon": selected.nearest_imd_lon,
            "distance_km": selected.nearest_imd_dist_km,
        },
        shared_polygon_count=len(matches),
        mandal_matches=mandal_matches,
        soil_available=soil_profile is not None,
        soil_status=selected.soil_status,
        soil_profile=soil_profile,
        spatial_provenance=build_spatial_provenance(selected.soil_status, "VILLAGE"),
    )


def resolve_village_for_farm(
    db: Session,
    lgd_code: str,
    object_id: int | None = None,
) -> VillageLGD:
    """Resolve a single VillageLGD row for farm registration or raise ValueError."""
    code = lgd_code.strip()
    matches = (
        db.execute(
            select(VillageLGD)
            .where(VillageLGD.lgd_code == code)
            .order_by(VillageLGD.id)
        )
        .scalars()
        .all()
    )
    if not matches:
        raise ValueError(f"Unknown village_lgd_code: {code}")
    if object_id is not None:
        selected = next((m for m in matches if m.id == object_id), None)
        if selected is None:
            raise ValueError(
                f"village_object_id={object_id} does not match village_lgd_code={code}."
            )
        return selected
    if len(matches) > 1:
        raise ValueError(
            f"village_lgd_code={code} matches {len(matches)} polygons; "
            "provide village_object_id to disambiguate."
        )
    return matches[0]
