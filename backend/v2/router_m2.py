"""Milestone 2 additive API routes ONLY (leaves M1 router.py completely untouched).

Routes (mounted under /api/v2):
- GET    /weather/monsoon-onset
- GET    /farms/{farm_id}/season-plan
- POST   /farms/{farm_id}/season-plan/reassess
- GET    /farms/{farm_id}/season-plan/history
- PATCH  /farms/{farm_id}/season-plan/tasks/{task_id}
- POST   /farms/{farm_id}/optimize
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from v2.auth import get_current_user
from v2.db.models import Farm, PlanVersion, User, VillageLGD
from v2.db.session import get_db
from v2.decision_optimizer import optimize_farm_decisions
from v2.monsoon_onset import analyze_monsoon_onset
from v2.plan_versioning import (
    append_task_status_event,
    get_latest_plan_version,
    list_plan_history,
    persist_reassessment,
    serialize_plan_version,
)
from v2.schemas_m2 import (
    OptimizeRequest,
    PlanHistoryResponse,
    ReassessRequest,
    TaskStatusUpdateRequest,
)
from v2.season_planner import build_season_plan
from v2.village_intelligence import build_spatial_provenance

router_m2 = APIRouter()


def _get_owned_farm(db: Session, farm_id: str, current_user: User) -> tuple[Farm, VillageLGD]:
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
    return farm, village


def _optional_ml_signals(
    latitude: float,
    longitude: float,
    as_of_date: date,
) -> dict[str, Any]:
    """Read-only call to frozen v1 ML service (gracefully degrades if unavailable)."""
    out: dict[str, Any] = {}
    try:
        from services.ml_service import predict_weather_risk
    except Exception as exc:
        return {
            "dry_spell_14d": {"available": False, "reason": str(exc)},
            "excess_rain_14d": {"available": False, "reason": str(exc)},
        }

    for target in ("dry_spell_14d", "excess_rain_14d"):
        try:
            res = predict_weather_risk(
                latitude=latitude,
                longitude=longitude,
                target=target,
                as_of_date=as_of_date.isoformat(),
            )
            out[target] = {
                "available": bool(res.get("available", False)),
                "model_version": res.get("model_version"),
                "probability": res.get("probability"),
                "risk_band": res.get("risk_band"),
                "low_resolution_note": (
                    "P2 v2.0.0 4-tree ExtraTrees model has low probability resolution."
                    if target == "excess_rain_14d"
                    else None
                ),
            }
        except Exception as exc:
            out[target] = {"available": False, "reason": str(exc)}
    return out


def _effective_onset_year_and_date(as_of_date: date | None) -> tuple[int, date]:
    eff = as_of_date or date(2025, 8, 31)
    year = eff.year if 2010 <= eff.year <= 2025 else 2025
    return year, eff


# ---------------------------------------------------------------------------
# Public reference onset endpoint
# ---------------------------------------------------------------------------


@router_m2.get("/weather/monsoon-onset", tags=["v2 Milestone 2"])
def get_monsoon_onset(
    latitude: float,
    longitude: float,
    year: int = Query(default=2025, ge=2010, le=2025),
    as_of_date: date | None = Query(default=None),
    baseline_start: int = Query(default=2010, ge=2010, le=2025),
    baseline_end: int = Query(default=2025, ge=2010, le=2025),
):
    try:
        return analyze_monsoon_onset(
            latitude=latitude,
            longitude=longitude,
            year=year,
            as_of_date=as_of_date,
            baseline_start=baseline_start,
            baseline_end=baseline_end,
            exclude_target_from_baseline=True,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=503, detail="Historical weather dataset is temporarily unavailable."
        ) from exc


# ---------------------------------------------------------------------------
# Farm season planning, immutable versioning & task event audit
# ---------------------------------------------------------------------------


@router_m2.get("/farms/{farm_id}/season-plan", tags=["v2 Milestone 2"])
def get_season_plan(
    farm_id: str,
    version: int | None = Query(default=None, ge=1),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    farm, village = _get_owned_farm(db, farm_id, current_user)
    if version is not None:
        pv = (
            db.execute(
                select(PlanVersion).where(
                    PlanVersion.farm_id == farm.id,
                    PlanVersion.version_num == version,
                )
            )
            .scalar_one_or_none()
        )
        if pv is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Plan version {version} not found for this farm.",
            )
    else:
        pv = get_latest_plan_version(db, farm.id)
        if pv is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No season plan exists yet. POST /api/v2/farms/{farm_id}/season-plan/reassess to create version 1.",
            )

    payload = serialize_plan_version(db, pv)
    payload["spatial_provenance"] = build_spatial_provenance(village.soil_status, "FARM").model_dump()
    return payload


@router_m2.post("/farms/{farm_id}/season-plan/reassess", tags=["v2 Milestone 2"])
def reassess_season_plan(
    farm_id: str,
    body: ReassessRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    farm, village = _get_owned_farm(db, farm_id, current_user)
    soil_profile = json.loads(village.soil_profile_json) if village.soil_profile_json else None
    onset_year, eff_as_of = _effective_onset_year_and_date(body.as_of_date)

    try:
        onset = analyze_monsoon_onset(
            latitude=farm.lat,
            longitude=farm.lon,
            year=onset_year,
            as_of_date=eff_as_of if eff_as_of.year == onset_year else None,
            exclude_target_from_baseline=True,
        )
        plan = build_season_plan(
            latitude=farm.lat,
            longitude=farm.lon,
            crop=farm.crop,
            sowing_date=farm.sowing_date,
            soil_status=village.soil_status,
            soil_profile=soil_profile,
            variety=farm.variety,
            candidate_sowing_dates=body.candidate_sowing_dates,
            include_live_forecast=body.include_live_forecast,
            as_of_date=eff_as_of,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=503, detail="Historical weather dataset is temporarily unavailable."
        ) from exc

    ml_signals = (
        _optional_ml_signals(farm.lat, farm.lon, eff_as_of)
        if body.include_ml_signals
        else None
    )

    result = persist_reassessment(
        db=db,
        farm=farm,
        as_of_date=eff_as_of,
        plan_payload=plan,
        onset_payload=onset,
        ml_summary=ml_signals,
        user_reason=body.reason,
        dry_run=body.dry_run,
    )
    result["spatial_provenance"] = build_spatial_provenance(village.soil_status, "FARM").model_dump()
    return result


@router_m2.get(
    "/farms/{farm_id}/season-plan/history",
    response_model=PlanHistoryResponse,
    tags=["v2 Milestone 2"],
)
def get_season_plan_history(
    farm_id: str,
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    farm, village = _get_owned_farm(db, farm_id, current_user)
    total, versions = list_plan_history(db, farm.id, limit=limit, offset=offset)
    return PlanHistoryResponse(
        farm_id=farm.id,
        total=total,
        limit=limit,
        offset=offset,
        versions=versions,
        spatial_provenance=build_spatial_provenance(village.soil_status, "FARM").model_dump(),
    )


@router_m2.patch("/farms/{farm_id}/season-plan/tasks/{task_id}", tags=["v2 Milestone 2"])
def update_task_status_event(
    farm_id: str,
    task_id: str,
    body: TaskStatusUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    farm, village = _get_owned_farm(db, farm_id, current_user)
    try:
        res = append_task_status_event(
            db=db,
            farm_id=farm.id,
            task_id=task_id,
            user_id=current_user.id,
            new_status=body.status,
            note=body.note,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    res["spatial_provenance"] = build_spatial_provenance(village.soil_status, "FARM").model_dump()
    return res


# ---------------------------------------------------------------------------
# Transparent rule-based decision optimizer
# ---------------------------------------------------------------------------


@router_m2.post("/farms/{farm_id}/optimize", tags=["v2 Milestone 2"])
def optimize_farm(
    farm_id: str,
    body: OptimizeRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    farm, village = _get_owned_farm(db, farm_id, current_user)
    soil_profile = json.loads(village.soil_profile_json) if village.soil_profile_json else None
    onset_year, eff_as_of = _effective_onset_year_and_date(body.as_of_date)

    try:
        onset = analyze_monsoon_onset(
            latitude=farm.lat,
            longitude=farm.lon,
            year=onset_year,
            as_of_date=eff_as_of if eff_as_of.year == onset_year else None,
            exclude_target_from_baseline=True,
        )
        plan = build_season_plan(
            latitude=farm.lat,
            longitude=farm.lon,
            crop=farm.crop,
            sowing_date=farm.sowing_date,
            soil_status=village.soil_status,
            soil_profile=soil_profile,
            variety=farm.variety,
            candidate_sowing_dates=body.candidate_sowing_dates,
            include_live_forecast=body.include_live_forecast,
            as_of_date=eff_as_of,
        )
        ml_signals = (
            _optional_ml_signals(farm.lat, farm.lon, eff_as_of)
            if body.include_ml_signals
            else None
        )
        opt = optimize_farm_decisions(
            season_plan=plan,
            onset=onset,
            water_source=farm.water_source,
            weight_preset=body.weight_preset,
            ml_signals=ml_signals,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=503, detail="Historical weather dataset is temporarily unavailable."
        ) from exc

    opt["farm_id"] = farm.id
    opt["crop"] = farm.crop
    opt["sowing_date"] = farm.sowing_date.isoformat()
    opt["onset_status"] = onset["status"]
    opt["onset_delay_days"] = onset["delay_days"]
    opt["comparable_years_count"] = plan["comparable_years_count"]
    opt["spatial_provenance"] = build_spatial_provenance(village.soil_status, "FARM").model_dump()
    return opt
