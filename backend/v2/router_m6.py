"""Milestone 6 additive API routes ONLY (leaves v1 and M1-M5 routers untouched).

Routes (mounted under /api/v2):
- GET /water/coverage
- GET /water/stations
- GET /water/stations/{station_code}/sensors
- GET /water/stations/{station_code}/telemetry   (data_type REQUIRED!)
- GET /farms/{farm_id}/water-context           (owner JWT)
"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from v2.auth import get_current_user
from v2.db.models import Farm, User, VillageLGD
from v2.db.session import get_db
from v2.water_intelligence import (
    get_farm_water_context,
    get_station_sensor_telemetry,
    get_water_coverage_summary,
    list_station_sensors,
    list_water_stations,
)

router_m6 = APIRouter(tags=["v2 Milestone 6 Water Intelligence"])


@router_m6.get("/water/coverage")
def water_coverage(db: Session = Depends(get_db)):
    return get_water_coverage_summary(db)


@router_m6.get("/water/stations")
def water_stations(
    district: str | None = Query(default=None, max_length=80),
    db: Session = Depends(get_db),
):
    return list_water_stations(db, district=district)


@router_m6.get("/water/stations/{station_code}/sensors")
def water_station_sensors(
    station_code: str,
    active_only: bool = Query(default=True),
    include_redundant: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    res = list_station_sensors(
        db,
        station_code=station_code,
        active_only=active_only,
        include_redundant=include_redundant,
    )
    if res is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Water station '{station_code}' not found.",
        )
    return res


@router_m6.get("/water/stations/{station_code}/telemetry")
def water_station_telemetry(
    station_code: str,
    data_type: str = Query(..., min_length=1, max_length=16),
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    canonical_unit: bool = Query(default=True),
    trend_days: int = Query(default=14, ge=7, le=90),
    limit: int = Query(default=180, ge=1, le=180),
    db: Session = Depends(get_db),
):
    try:
        return get_station_sensor_telemetry(
            db,
            station_code=station_code,
            data_type=data_type,
            start_date=start_date,
            end_date=end_date,
            canonical_unit=canonical_unit,
            trend_days=trend_days,
            limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router_m6.get("/farms/{farm_id}/water-context")
def farm_water_context(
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
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Farm not found.")
    farm, village = row
    if farm.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this farm.",
        )
    return get_farm_water_context(db, farm, village)
