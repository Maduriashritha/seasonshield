"""Milestone 1 API routes ONLY: /auth/*, /geo/*, /farms."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from models.profiles import normalize_crop_name
from services.recommendation_engine import VALID_WATER_SOURCES
from services.weather_data import _find_nearest_grid_cell
from v2.auth import (
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from v2.db.models import Farm, User, VillageLGD
from v2.db.session import get_db
from v2.schemas import (
    FarmCreateRequest,
    FarmListResponse,
    FarmOut,
    LoginRequest,
    RegisterRequest,
    TokenResponse,
    UserOut,
    VillageDetailResponse,
    VillageListResponse,
)
from v2.village_intelligence import (
    build_spatial_provenance,
    get_village_detail,
    resolve_village_for_farm,
    search_villages,
)

router = APIRouter()


def _farm_to_out(farm: Farm, village: VillageLGD) -> FarmOut:
    soil_override = json.loads(farm.soil_override_json) if farm.soil_override_json else None
    return FarmOut(
        id=farm.id,
        name=farm.name,
        village_object_id=village.id,
        village_lgd_code=village.lgd_code,
        village_name=village.name,
        mandal=village.mandal,
        district=village.district,
        latitude=farm.lat,
        longitude=farm.lon,
        acreage=farm.acreage,
        crop=farm.crop,
        variety=farm.variety,
        sowing_date=farm.sowing_date,
        water_source=farm.water_source,
        nearest_grid_key=farm.nearest_grid_key,
        soil_override=soil_override,
        active=farm.active,
        created_at=farm.created_at,
        updated_at=farm.updated_at,
        spatial_provenance=build_spatial_provenance(village.soil_status, "FARM"),
    )


# ---------------------------------------------------------------------------
# /auth/*
# ---------------------------------------------------------------------------

@router.post(
    "/auth/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["v2 Auth"],
)
def register_user(payload: RegisterRequest, db: Session = Depends(get_db)):
    existing = db.execute(select(User).where(User.email == payload.email)).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )
    user = User(
        email=payload.email,
        display_name=payload.display_name,
        password_hash=hash_password(payload.password),
        preferred_lang=payload.preferred_lang.strip(),
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    token, expires_in = create_access_token(user.id)
    return TokenResponse(
        access_token=token,
        expires_in=expires_in,
        user=UserOut.model_validate(user),
    )


@router.post(
    "/auth/token",
    response_model=TokenResponse,
    tags=["v2 Auth"],
)
def login_for_token(payload: LoginRequest, db: Session = Depends(get_db)):
    user = db.execute(select(User).where(User.email == payload.email)).scalar_one_or_none()
    if user is None or not user.is_active or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token, expires_in = create_access_token(user.id)
    return TokenResponse(
        access_token=token,
        expires_in=expires_in,
        user=UserOut.model_validate(user),
    )


# ---------------------------------------------------------------------------
# /geo/*
# ---------------------------------------------------------------------------

@router.get(
    "/geo/villages",
    response_model=VillageListResponse,
    tags=["v2 Geo"],
)
def list_villages(
    district: str | None = Query(default=None, max_length=120),
    mandal: str | None = Query(default=None, max_length=120),
    q: str | None = Query(default=None, max_length=120),
    category: str = Query(default="RURAL", max_length=20),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    total, villages = search_villages(
        db=db,
        district=district,
        mandal=mandal,
        q=q,
        category=category,
        limit=limit,
        offset=offset,
    )
    return VillageListResponse(
        total=total,
        limit=limit,
        offset=offset,
        villages=villages,
        spatial_provenance={
            "user_entity_level": "VILLAGE",
            "geometry_source": "LGD_TELANGANA_SHAPEFILE (LCC_WGS84 -> EPSG:4326)",
            "weather_source_resolution": "0.25_deg_grid (~25 km) / NASA_POWER (~50 km)",
            "ml_training_support": "12_DISTRICT_REPRESENTATIVE_POINTS",
            "field_level_calibrated": False,
        },
    )


@router.get(
    "/geo/villages/{lgd_code}",
    response_model=VillageDetailResponse,
    tags=["v2 Geo"],
)
def village_detail(
    lgd_code: str,
    object_id: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db),
):
    detail = get_village_detail(db=db, lgd_code=lgd_code, object_id=object_id)
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Village LGD code '{lgd_code}' not found.",
        )
    return detail


# ---------------------------------------------------------------------------
# /farms
# ---------------------------------------------------------------------------

@router.post(
    "/farms",
    response_model=FarmOut,
    status_code=status.HTTP_201_CREATED,
    tags=["v2 Farms"],
)
def create_farm(
    payload: FarmCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Farm name cannot be blank.")

    try:
        canonical_crop = normalize_crop_name(payload.crop)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    water_key = payload.water_source.strip().lower()
    if water_key not in VALID_WATER_SOURCES:
        raise HTTPException(
            status_code=400,
            detail="Unsupported water source. Choose from: " + ", ".join(VALID_WATER_SOURCES),
        )

    try:
        grid_lat, grid_lon, _dist_km, _series = _find_nearest_grid_cell(
            payload.latitude, payload.longitude
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=503, detail="Weather reference dataset is temporarily unavailable."
        ) from exc

    try:
        village = resolve_village_for_farm(
            db=db,
            lgd_code=payload.village_lgd_code,
            object_id=payload.village_object_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    farm = Farm(
        user_id=current_user.id,
        name=name,
        village_id=village.id,
        village_lgd_code=village.lgd_code,
        lat=payload.latitude,
        lon=payload.longitude,
        acreage=payload.acreage,
        crop=canonical_crop,
        variety=payload.variety.strip() if payload.variety and payload.variety.strip() else None,
        sowing_date=payload.sowing_date,
        water_source=payload.water_source.strip(),
        nearest_grid_key=f"{grid_lat:.2f},{grid_lon:.2f}",
        soil_override_json=(
            json.dumps(payload.soil_override, sort_keys=True)
            if payload.soil_override is not None
            else None
        ),
        active=True,
    )
    db.add(farm)
    db.commit()
    db.refresh(farm)
    return _farm_to_out(farm, village)


@router.get(
    "/farms",
    response_model=FarmListResponse,
    tags=["v2 Farms"],
)
def list_farms(
    include_archived: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    stmt = (
        select(Farm, VillageLGD)
        .join(VillageLGD, Farm.village_id == VillageLGD.id)
        .where(Farm.user_id == current_user.id)
    )
    if not include_archived:
        stmt = stmt.where(Farm.active.is_(True))
    rows = db.execute(stmt.order_by(Farm.created_at.desc())).all()
    farms_out = [_farm_to_out(farm, village) for farm, village in rows]
    return FarmListResponse(
        total=len(farms_out),
        farms=farms_out,
        spatial_provenance={
            "user_entity_level": "FARM",
            "geometry_source": "LGD_TELANGANA_SHAPEFILE (LCC_WGS84 -> EPSG:4326)",
            "weather_source_resolution": "0.25_deg_grid (~25 km) / NASA_POWER (~50 km)",
            "ml_training_support": "12_DISTRICT_REPRESENTATIVE_POINTS",
            "field_level_calibrated": False,
        },
    )


@router.get(
    "/farms/{farm_id}",
    response_model=FarmOut,
    tags=["v2 Farms"],
)
def get_farm(
    farm_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = db.execute(
        select(Farm, VillageLGD)
        .join(VillageLGD, Farm.village_id == VillageLGD.id)
        .where(Farm.id == farm_id)
    ).first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Farm not found.",
        )
    farm, village = row
    if farm.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this farm.",
        )
    return _farm_to_out(farm, village)
