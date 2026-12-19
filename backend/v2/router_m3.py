"""Milestone 3 additive API routes ONLY (leaves v1, M1, and M2 routers untouched).

Routes (mounted under /api/v2):
- GET  /farms/{farm_id}/scenarios/analogs
- POST /farms/{farm_id}/scenarios/simulate
- POST /farms/{farm_id}/cost-benefit
- GET  /economics/market-snapshot-info
"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from v2.auth import get_current_user
from v2.cost_benefit_engine import calculate_cost_benefit, get_market_snapshot_metadata
from v2.db.models import Farm, User, VillageLGD
from v2.db.session import get_db
from v2.scenario_simulator import analyze_historical_analogs, run_scenario_simulation
from v2.schemas_m3 import CostBenefitRequest, SimulateScenarioRequest
from v2.village_intelligence import build_spatial_provenance

router_m3 = APIRouter()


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


@router_m3.get("/farms/{farm_id}/scenarios/analogs", tags=["v2 Milestone 3"])
def get_farm_weather_analogs(
    farm_id: str,
    analog_regime: str = Query(default="all", max_length=32),
    baseline_start: int = Query(default=2010, ge=2010, le=2025),
    baseline_end: int = Query(default=2025, ge=2010, le=2025),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    farm, village = _get_owned_farm(db, farm_id, current_user)
    try:
        res = analyze_historical_analogs(
            latitude=farm.lat,
            longitude=farm.lon,
            analog_regime=analog_regime,
            baseline_start=baseline_start,
            baseline_end=baseline_end,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=503, detail="Historical weather dataset is temporarily unavailable."
        ) from exc

    res["farm_id"] = farm.id
    res["spatial_provenance"] = build_spatial_provenance(village.soil_status, "FARM").model_dump()
    res["spatial_provenance"]["nearest_reference_district"] = res["reference_point"]["reference_district"]
    res["spatial_provenance"]["reference_distance_km"] = res["reference_point"]["reference_distance_km"]
    return res


@router_m3.post("/farms/{farm_id}/scenarios/simulate", tags=["v2 Milestone 3"])
def simulate_farm_scenario(
    farm_id: str,
    body: SimulateScenarioRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    farm, village = _get_owned_farm(db, farm_id, current_user)
    soil_profile = json.loads(village.soil_profile_json) if village.soil_profile_json else None
    try:
        res = run_scenario_simulation(
            latitude=farm.lat,
            longitude=farm.lon,
            crop=farm.crop,
            sowing_date=farm.sowing_date,
            water_source=farm.water_source,
            soil_status=village.soil_status,
            soil_profile=soil_profile,
            scenario_preset=body.scenario_preset,
            custom_perturbation=(
                body.custom_perturbation.model_dump()
                if body.custom_perturbation is not None
                else None
            ),
            analog_years=body.analog_years,
            candidate_sowing_dates=body.candidate_sowing_dates,
            compare_varieties=body.compare_varieties,
            irrigation_strategies=body.irrigation_strategies,
            weight_preset=body.weight_preset,
            seed=body.seed,
            dry_run=body.dry_run,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=503, detail="Historical weather dataset is temporarily unavailable."
        ) from exc

    res["farm_id"] = farm.id
    res["spatial_provenance"] = build_spatial_provenance(village.soil_status, "FARM").model_dump()
    res["spatial_provenance"]["nearest_reference_district"] = res["reference_point"]["reference_district"]
    res["spatial_provenance"]["reference_distance_km"] = res["reference_point"]["reference_distance_km"]
    return res


@router_m3.post("/farms/{farm_id}/cost-benefit", tags=["v2 Milestone 3"])
def estimate_farm_cost_benefit(
    farm_id: str,
    body: CostBenefitRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    farm, village = _get_owned_farm(db, farm_id, current_user)
    try:
        res = calculate_cost_benefit(
            acreage=body.acreage if body.acreage is not None else farm.acreage,
            inputs_inr_per_acre=body.inputs_inr_per_acre.model_dump(),
            irrigation_cost_per_event_inr=body.irrigation_cost_per_event_inr,
            planned_irrigation_events=body.planned_irrigation_events,
            price_per_quintal_inr=body.price_per_quintal_inr,
            price_source=body.price_source,
            yield_range_qtl_per_acre=body.yield_range_qtl_per_acre.model_dump(),
            mitigation_actions_inr=(
                [m.model_dump() for m in body.mitigation_actions_inr]
                if body.mitigation_actions_inr
                else None
            ),
            dry_run=body.dry_run,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    res["farm_id"] = farm.id
    res["crop"] = farm.crop
    res["spatial_provenance"] = build_spatial_provenance(village.soil_status, "FARM").model_dump()
    return res


@router_m3.get("/economics/market-snapshot-info", tags=["v2 Milestone 3"])
def market_snapshot_info(
    commodity: str | None = Query(default=None, max_length=120),
):
    return get_market_snapshot_metadata(commodity=commodity)
