"""Milestone 6: Stage-1 Water Intelligence domain service (historical NHP snapshot only).

Strict honesty guarantees:
- data_type = HISTORICAL_NHP_SCADA_SNAPSHOT_2026
- is_live_telemetry = False
- groundwater_available = False (gwl CSV has 0 data rows)
- reservoir_capacity_available = False, canal_schedule_available = False, allocation_available = False
- field_level_calibrated = False
- Keeps district_station_coverage_available, nearby_station_available, and
  within_coverage_radius STRICTLY SEPARATE.
- Never implies a nearby station measures or guarantees a farm's water supply.
- Never mixes different data_type sensors or incompatible units in one trend.
"""

from __future__ import annotations

import math
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.weather_data import calculate_distance
from v2.db.models import Farm, VillageLGD, WaterDailyTelemetry, WaterStation, WaterStationSensor
from v2.village_intelligence import build_spatial_provenance

DATA_TYPE_LABEL = "HISTORICAL_NHP_SCADA_SNAPSHOT_2026"
TOTAL_TELANGANA_DISTRICTS = 33
PROXIMITY_RADIUS_KM = 50.0
MIN_TREND_DAYS = 7
LEVEL_DEADBAND_M = 0.05
DISCHARGE_DEADBAND_M3S = 1.0


def _water_provenance(user_entity_level: str = "REGION", soil_status: str = "UNAVAILABLE_NOT_SAMPLED") -> dict[str, Any]:
    base = build_spatial_provenance(soil_status, user_entity_level).model_dump()
    base["water_source_resolution"] = "5_NHP_SURFACE_WATER_STATIONS_3_DISTRICTS"
    base["is_live_telemetry"] = False
    base["field_level_calibrated"] = False
    return base


def _station_to_dict(st: WaterStation) -> dict[str, Any]:
    return {
        "station_code": st.station_code,
        "station_name": st.station_name,
        "station_role": st.station_role,
        "source_reservoir_flag": st.source_reservoir_flag,
        "source_reservoir_flag_note": (
            "Raw NHP CSV marks Reservoir='No' on all rows including dams; "
            "station_role is derived from station_code prefix."
        ),
        "district": st.district,
        "state": st.state,
        "lat": st.lat,
        "lon": st.lon,
        "agency_name": st.agency_name,
        "project_name": st.project_name,
        "telemetric": st.telemetric,
        "first_observation_utc": st.first_ts_utc.isoformat(),
        "last_observation_utc": st.last_ts_utc.isoformat(),
        "unique_timestamps": st.unique_timestamps,
        "total_source_rows": st.total_source_rows,
        "active_sensor_count": st.active_sensor_count,
        "constant_zero_sensor_count": st.constant_zero_sensor_count,
        "is_live_telemetry": False,
        "source_file": st.source_file,
    }


def _sensor_to_dict(s: WaterStationSensor) -> dict[str, Any]:
    return {
        "station_code": s.station_code,
        "data_type": s.data_type,
        "description": s.description,
        "parameter_type": s.parameter_type,
        "original_unit": s.original_unit,
        "canonical_unit": s.canonical_unit,
        "canonical_metric": s.canonical_metric,
        "is_redundant_of": s.is_redundant_of,
        "row_count": s.row_count,
        "nonzero_count": s.nonzero_count,
        "zero_fraction": s.zero_fraction,
        "raw_min": s.raw_min,
        "raw_max": s.raw_max,
        "data_quality_flag": s.data_quality_flag,
    }


def compute_trend_summary(
    daily_rows: list[WaterDailyTelemetry],
    canonical_unit: str,
    trend_days: int = 14,
) -> tuple[dict[str, Any] | None, str | None]:
    """Compute deterministic trend strictly for ONE sensor series over last trend_days dates."""
    valid = [
        r for r in daily_rows
        if r.canonical_avg is not None and math.isfinite(float(r.canonical_avg))
    ]
    valid.sort(key=lambda r: r.obs_date)
    if trend_days > 0:
        valid = valid[-trend_days:]

    if len(valid) < MIN_TREND_DAYS:
        return None, f"INSUFFICIENT_OBSERVATION_DAYS (<{MIN_TREND_DAYS})"

    first = valid[0]
    last = valid[-1]
    first_val = round(float(first.canonical_avg), 4)
    last_val = round(float(last.canonical_avg), 4)
    delta = round(last_val - first_val, 4)
    span_days = (last.obs_date - first.obs_date).days + 1
    slope = round(delta / max(span_days - 1, 1), 4)
    eps = LEVEL_DEADBAND_M if canonical_unit == "m" else DISCHARGE_DEADBAND_M3S

    if delta > eps:
        direction = "RISING"
    elif delta < -eps:
        direction = "FALLING"
    else:
        direction = "STABLE"

    return (
        {
            "first_date": first.obs_date.isoformat(),
            "last_date": last.obs_date.isoformat(),
            "sample_days_count": len(valid),
            "calendar_span_days": span_days,
            "first_value": first_val,
            "last_value": last_val,
            "delta": delta,
            "slope_per_day": slope,
            "deadband": eps,
            "direction": direction,
            "unit": canonical_unit,
            "is_live_telemetry": False,
            "note": (
                "Descriptive change across historical daily averages only; "
                "NOT reservoir % storage or future water forecast."
            ),
        },
        None,
    )


def get_water_coverage_summary(db: Session) -> dict[str, Any]:
    stations = db.execute(select(WaterStation).order_by(WaterStation.station_code)).scalars().all()
    covered_districts = sorted({s.district.upper() for s in stations})
    first_ts = min((s.first_ts_utc.isoformat() for s in stations), default=None)
    last_ts = max((s.last_ts_utc.isoformat() for s in stations), default=None)
    return {
        "data_type": DATA_TYPE_LABEL,
        "covered_districts": covered_districts,
        "covered_districts_count": len(covered_districts),
        "total_telangana_districts": TOTAL_TELANGANA_DISTRICTS,
        "uncovered_districts_count": TOTAL_TELANGANA_DISTRICTS - len(covered_districts),
        "stations_count": len(stations),
        "groundwater_available": False,
        "groundwater_source_rows": 0,
        "reservoir_capacity_available": False,
        "canal_schedule_available": False,
        "allocation_available": False,
        "is_live_telemetry": False,
        "snapshot_date_range": {"first_ts_utc": first_ts, "last_ts_utc": last_ts},
        "limitations": [
            f"Only {len(covered_districts)}/{TOTAL_TELANGANA_DISTRICTS} Telangana districts have NHP surface-water stations.",
            "Groundwater CSV (gwl_manual_quarterly_telangana_gw_ts_2026_2030.csv) contains 0 data rows.",
            "Telemetry is a static 2026 snapshot, NOT live real-time water availability.",
            "No live-storage curves (TMC), FRL/MDDL, canal release schedules, or village water allocation data exist.",
        ],
        "spatial_provenance": _water_provenance("STATE"),
    }


def list_water_stations(db: Session, district: str | None = None) -> dict[str, Any]:
    stmt = select(WaterStation).order_by(WaterStation.station_code)
    if district and district.strip():
        stmt = stmt.where(WaterStation.district == district.strip().upper())
    rows = db.execute(stmt).scalars().all()
    return {
        "data_type": DATA_TYPE_LABEL,
        "district_filter": district.strip().upper() if district and district.strip() else None,
        "coverage_available": len(rows) > 0,
        "total": len(rows),
        "stations": [_station_to_dict(r) for r in rows],
        "is_live_telemetry": False,
        "spatial_provenance": _water_provenance("DISTRICT" if district else "STATE"),
    }


def list_station_sensors(
    db: Session,
    station_code: str,
    active_only: bool = True,
    include_redundant: bool = False,
) -> dict[str, Any] | None:
    st = db.get(WaterStation, station_code.strip().upper())
    if st is None:
        return None
    stmt = select(WaterStationSensor).where(WaterStationSensor.station_code == st.station_code)
    if active_only:
        stmt = stmt.where(WaterStationSensor.data_quality_flag == "ACTIVE")
    if not include_redundant:
        stmt = stmt.where(WaterStationSensor.is_redundant_of.is_(None))
    sensors = db.execute(stmt.order_by(WaterStationSensor.data_type)).scalars().all()
    return {
        "data_type": DATA_TYPE_LABEL,
        "station_code": st.station_code,
        "station_name": st.station_name,
        "active_only": active_only,
        "include_redundant": include_redundant,
        "total": len(sensors),
        "sensors": [_sensor_to_dict(s) for s in sensors],
        "is_live_telemetry": False,
    }


def get_station_sensor_telemetry(
    db: Session,
    station_code: str,
    data_type: str,
    start_date: date | None = None,
    end_date: date | None = None,
    canonical_unit: bool = True,
    trend_days: int = 14,
    limit: int = 180,
) -> dict[str, Any]:
    if start_date and end_date and start_date > end_date:
        raise ValueError("start_date must be <= end_date.")
    dt_code = data_type.strip().upper()
    if not dt_code:
        raise ValueError("data_type query parameter is required.")

    st = db.get(WaterStation, station_code.strip().upper())
    if st is None:
        raise LookupError(f"Water station '{station_code}' not found.")

    sensor = db.execute(
        select(WaterStationSensor).where(
            WaterStationSensor.station_code == st.station_code,
            WaterStationSensor.data_type == dt_code,
        )
    ).scalar_one_or_none()
    if sensor is None:
        raise LookupError(f"Sensor data_type '{dt_code}' not found for station '{st.station_code}'.")

    # Handle constant-zero or redundant sensors honestly without fabricating series
    if sensor.is_redundant_of is not None:
        return {
            "data_type": DATA_TYPE_LABEL,
            "station_code": st.station_code,
            "sensor_data_type": dt_code,
            "is_live_telemetry": False,
            "sensor_meta": _sensor_to_dict(sensor),
            "unit_shown": sensor.canonical_unit if canonical_unit else sensor.original_unit,
            "original_unit": sensor.original_unit,
            "canonical_unit": sensor.canonical_unit,
            "trend_summary": None,
            "trend_unavailable_reason": f"REDUNDANT_OF_{sensor.is_redundant_of}_QUERY_{sensor.is_redundant_of}_INSTEAD",
            "series": [],
            "spatial_provenance": _water_provenance("STATION"),
        }

    if sensor.data_quality_flag == "CONSTANT_ZERO_UNVERIFIED":
        return {
            "data_type": DATA_TYPE_LABEL,
            "station_code": st.station_code,
            "sensor_data_type": dt_code,
            "is_live_telemetry": False,
            "sensor_meta": _sensor_to_dict(sensor),
            "unit_shown": sensor.canonical_unit if canonical_unit else sensor.original_unit,
            "original_unit": sensor.original_unit,
            "canonical_unit": sensor.canonical_unit,
            "trend_summary": None,
            "trend_unavailable_reason": "CONSTANT_ZERO_UNVERIFIED",
            "note": (
                "All recorded observations equal 0.0 (preserved as numeric zeros, NOT marked missing "
                "without sensor-fault evidence). Excluded from default trend calculation."
            ),
            "series": [],
            "spatial_provenance": _water_provenance("STATION"),
        }

    stmt = select(WaterDailyTelemetry).where(
        WaterDailyTelemetry.station_code == st.station_code,
        WaterDailyTelemetry.data_type == dt_code,
    )
    if start_date:
        stmt = stmt.where(WaterDailyTelemetry.obs_date >= start_date)
    if end_date:
        stmt = stmt.where(WaterDailyTelemetry.obs_date <= end_date)
    rows = (
        db.execute(stmt.order_by(WaterDailyTelemetry.obs_date.asc()).limit(limit))
        .scalars()
        .all()
    )

    trend, trend_reason = compute_trend_summary(rows, sensor.canonical_unit, trend_days=trend_days)
    series = [
        {
            "obs_date": r.obs_date.isoformat(),
            "obs_count": r.obs_count,
            "nonzero_count": r.nonzero_count,
            "min": r.canonical_min if canonical_unit else r.value_min,
            "avg": r.canonical_avg if canonical_unit else r.value_avg,
            "max": r.canonical_max if canonical_unit else r.value_max,
            "original_unit": r.original_unit,
            "canonical_unit": r.canonical_unit,
            "value_avg_original": r.value_avg,
        }
        for r in rows
    ]
    return {
        "data_type": DATA_TYPE_LABEL,
        "station_code": st.station_code,
        "sensor_data_type": dt_code,
        "is_live_telemetry": False,
        "sensor_meta": _sensor_to_dict(sensor),
        "unit_shown": sensor.canonical_unit if canonical_unit else sensor.original_unit,
        "original_unit": sensor.original_unit,
        "canonical_unit": sensor.canonical_unit,
        "trend_summary": trend,
        "trend_unavailable_reason": trend_reason,
        "series": series,
        "spatial_provenance": _water_provenance("STATION"),
    }


def get_farm_water_context(db: Session, farm: Farm, village: VillageLGD) -> dict[str, Any]:
    """Build honest farm water context keeping district coverage & proximity strictly separate."""
    stations = db.execute(select(WaterStation).order_by(WaterStation.station_code)).scalars().all()
    farm_district = village.district.strip().upper()
    covered_districts = {s.district.strip().upper() for s in stations}
    district_coverage = farm_district in covered_districts

    if not stations:
        return {
            "data_type": DATA_TYPE_LABEL,
            "farm_id": farm.id,
            "farm_district": farm_district,
            "declared_water_source": farm.water_source,
            "district_station_coverage_available": False,
            "nearby_station_available": False,
            "within_coverage_radius": False,
            "nearest_station": None,
            "co_located_stations": [],
            "distance_km": None,
            "groundwater_available": False,
            "reservoir_capacity_available": False,
            "allocation_available": False,
            "is_live_telemetry": False,
            "snapshot_trends": [],
            "advisories": [],
            "limitations": ["No water stations loaded in database."],
            "spatial_provenance": _water_provenance("FARM", village.soil_status),
        }

    # Rank by Haversine distance; tie-break co-located stations preferring DAM
    scored = []
    for st in stations:
        d_km = calculate_distance(farm.lat, farm.lon, st.lat, st.lon)
        role_prio = 0 if st.station_role == "DAM" else 1
        scored.append((d_km, role_prio, st.station_code, st))
    scored.sort(key=lambda t: (round(t[0], 2), t[1], t[2]))

    best_dist, _prio, _code, nearest = scored[0]
    best_dist_r = round(best_dist, 2)
    within_radius = best_dist_r <= PROXIMITY_RADIUS_KM
    nearby_available = within_radius

    co_located = [
        _station_to_dict(st)
        for d_km, _p, _c, st in scored
        if st.station_code != nearest.station_code and abs(d_km - best_dist) < 0.05
    ]

    snapshot_trends: list[dict[str, Any]] = []
    advisories: list[str] = []
    if nearby_available:
        # Select active non-redundant primary level/discharge sensors on nearest station
        key_sensors = (
            db.execute(
                select(WaterStationSensor)
                .where(
                    WaterStationSensor.station_code == nearest.station_code,
                    WaterStationSensor.data_quality_flag == "ACTIVE",
                    WaterStationSensor.is_redundant_of.is_(None),
                    WaterStationSensor.data_type.in_(("1AL", "1AP", "1AT", "PFI", "1AX")),
                )
                .order_by(WaterStationSensor.data_type)
            )
            .scalars()
            .all()
        )
        for sen in key_sensors:
            rows = (
                db.execute(
                    select(WaterDailyTelemetry)
                    .where(
                        WaterDailyTelemetry.station_code == nearest.station_code,
                        WaterDailyTelemetry.data_type == sen.data_type,
                    )
                    .order_by(WaterDailyTelemetry.obs_date.asc())
                )
                .scalars()
                .all()
            )
            tr, _rsn = compute_trend_summary(rows, sen.canonical_unit, trend_days=14)
            if tr is not None:
                snapshot_trends.append(
                    {
                        "sensor_data_type": sen.data_type,
                        "description": sen.description,
                        "canonical_metric": sen.canonical_metric,
                        "trend": tr,
                    }
                )

        cross_note = (
            ""
            if district_coverage
            else (
                f" (Cross-district reference: {farm_district} has NO NHP station; "
                f"nearest station is in neighbouring {nearest.district}.)"
            )
        )
        advisories.append(
            f"Nearest historical surface-water station is {nearest.station_name} "
            f"({best_dist_r:.1f} km straight-line){cross_note}. "
            "Historical 2026 snapshot only — does NOT measure, supply, or guarantee this farm's water availability."
        )

    return {
        "data_type": DATA_TYPE_LABEL,
        "farm_id": farm.id,
        "farm_district": farm_district,
        "declared_water_source": farm.water_source,
        "district_station_coverage_available": district_coverage,
        "nearby_station_available": nearby_available,
        "within_coverage_radius": within_radius,
        "proximity_radius_km": PROXIMITY_RADIUS_KM,
        "nearest_station": _station_to_dict(nearest),
        "co_located_stations": co_located,
        "distance_km": best_dist_r,
        "distance_limitation_note": (
            "Great-circle Haversine distance ignores canal command-area boundaries, "
            "river flow direction, watershed divides, elevation, and physical connectivity. "
            "A nearby station does NOT imply it supplies or measures this farm's water."
        ),
        "groundwater_available": False,
        "reservoir_capacity_available": False,
        "canal_schedule_available": False,
        "allocation_available": False,
        "is_live_telemetry": False,
        "snapshot_trends": snapshot_trends,
        "advisories": advisories,
        "limitations": [
            "Only 3/33 Telangana districts have NHP surface-water stations (KARIMNAGAR, NIRMAL, NIZAMABAD).",
            "Groundwater dataset contains 0 data rows; aquifer/borewell levels are UNAVAILABLE.",
            "Telemetry is a static 2026 snapshot ending 2026-08-19, NOT live real-time data.",
            "No reservoir live-storage curves (TMC), canal schedules, or farm allocation data exist.",
        ],
        "spatial_provenance": _water_provenance("FARM", village.soil_status),
    }
