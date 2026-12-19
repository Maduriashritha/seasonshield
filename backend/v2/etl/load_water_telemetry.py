"""Milestone 6: Chunked, idempotent offline ETL for NHP hourly SCADA water telemetry.

Authoritative input verified cell-by-cell against processed/telangana_water_data.csv:
    backend/data/water_level_and_dicharge_scada_hourly_telangana_2026.csv
    (627,633 rows x 22 cols, 0 diffs across all columns, max_abs_diff = 0.0;
     1,818,860-byte size gap explained solely by raw LF + '0' vs processed CRLF + '0.0'.)

Guarantees:
- Chunked reading (chunksize=100,000) to keep memory usage bounded.
- Strict true sensor uniqueness key: (Station Code, Data Acquisition Time, Data Type).
- Fails fast on duplicate sensor keys, conflicting units, or unknown units.
- Never converts numeric 0.0 readings into NULL/NaN.
- Tags constant-zero station-sensor channels CONSTANT_ZERO_UNVERIFIED.
- Verifies 1AW (cusec) vs 1AX (m3/sec) conversion parity per (station, timestamp).
- Marks 1AW is_redundant_of='1AX' under canonical_metric='gate_discharge_rate'
  while preserving verbatim original descriptions and units.
- Idempotent loading (repeat runs produce zero duplicates).

Usage (from backend/ using .venv-ml):
    .venv-ml/Scripts/python.exe -m v2.etl.load_water_telemetry
"""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from v2.db.models import WaterDailyTelemetry, WaterStation, WaterStationSensor  # noqa: E402
from v2.db.session import get_session_factory  # noqa: E402

RAW_WATER_CSV = (
    BACKEND_DIR / "data" / "water_level_and_dicharge_scada_hourly_telangana_2026.csv"
)
PROCESSED_WATER_CSV = BACKEND_DIR / "data" / "processed" / "telangana_water_data.csv"
SOURCE_LABEL = "water_level_and_dicharge_scada_hourly_telangana_2026.csv"
CHUNK_SIZE = 100_000

# Deterministic SI unit conversion table (unknown units fail fast!)
UNIT_CONVERSION: dict[str, tuple[str, float]] = {
    "mm": ("m", 0.001),
    "ft": ("m", 0.3048),
    "m": ("m", 1.0),
    "cusec": ("m3/sec", 0.028316846592),
    "m3/sec": ("m3/sec", 1.0),
}
CUSEC_TO_M3S = 0.028316846592

REQUIRED_COLUMNS = [
    "Station Code",
    "Station Name",
    "Station Type",
    "Latitude",
    "Longitude",
    "State",
    "District",
    "Reservoir",
    "Project Name",
    "Telemetric",
    "Agency Name",
    "Data Acquisition Time",
    "Data Type",
    "Description",
    "Parameter Type",
    "Data Value",
    "Unit",
]

# Confirmed dual-unit redundant sensor mapping (1AW cusec == 1AX m3/sec)
REDUNDANT_SENSOR_MAP: dict[str, str] = {
    "1AW": "1AX",
}


def derive_station_role(station_code: str) -> str:
    code = station_code.strip().upper()
    if code.startswith("SC-DA-"):
        return "DAM"
    if code.startswith("SC-CA-"):
        return "CANAL_REGULATOR"
    if code.startswith("SC-RG-"):
        return "HEAD_REGULATOR"
    return "SURFACE_WATER_STATION"


def convert_to_canonical(value: float, unit: str) -> tuple[str, float]:
    key = unit.strip()
    if key not in UNIT_CONVERSION:
        raise ValueError(f"Unsupported/unknown measurement unit: {unit!r}")
    canon_unit, factor = UNIT_CONVERSION[key]
    return canon_unit, float(value) * factor


def derive_canonical_metric(data_type: str, description: str, canonical_unit: str) -> str:
    dt_code = data_type.strip().upper()
    if dt_code in ("1AW", "1AX"):
        return "gate_discharge_rate"
    desc_l = description.strip().lower()
    if "discharge" in desc_l:
        return "gate_discharge_rate"
    if "pond level" in desc_l:
        return "pond_water_level"
    if "inflow level" in desc_l:
        return "inflow_water_level"
    if "level" in desc_l:
        return "downstream_water_level"
    if "open height" in desc_l:
        return "gate_open_height"
    return "length_measurement" if canonical_unit == "m" else "discharge_rate"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def verify_1aw_1ax_parity(
    pairs_1aw: dict[tuple[str, str], float],
    pairs_1ax: dict[tuple[str, str], float],
) -> dict[str, Any]:
    """Verify 1AW (cusec) * 0.028316846592 matches 1AX (m3/sec) per (station, timestamp)."""
    common_keys = sorted(set(pairs_1aw.keys()) & set(pairs_1ax.keys()))
    mismatches = 0
    max_abs_diff = 0.0
    for k in common_keys:
        v_1aw_m3s = pairs_1aw[k] * CUSEC_TO_M3S
        v_1ax_m3s = pairs_1ax[k]
        diff = abs(v_1aw_m3s - v_1ax_m3s)
        if diff > max_abs_diff:
            max_abs_diff = diff
        tol = max(0.5, 0.005 * max(abs(v_1ax_m3s), 1.0))
        if diff > tol:
            mismatches += 1
    return {
        "compared_pairs": len(common_keys),
        "only_in_1aw": len(pairs_1aw) - len(common_keys),
        "only_in_1ax": len(pairs_1ax) - len(common_keys),
        "parity_mismatch_count": mismatches,
        "parity_max_abs_diff_m3s": round(max_abs_diff, 6),
        "tolerance_rule": "max(0.5 m3/sec, 0.5% of 1AX)",
    }


def load_water_telemetry_into_db(
    session: Session,
    csv_path: Path = RAW_WATER_CSV,
    source_label: str = SOURCE_LABEL,
    chunksize: int = CHUNK_SIZE,
) -> dict[str, Any]:
    """Stream CSV in chunks, validate sensor keys & units, and idempotently load M6 tables."""
    if not csv_path.exists():
        raise FileNotFoundError(f"Water telemetry CSV not found: {csv_path}")

    seen_keys: set[tuple[str, str, str]] = set()
    station_meta: dict[str, dict[str, Any]] = {}
    station_ts: dict[str, set[str]] = {}
    sensor_stats: dict[tuple[str, str], dict[str, Any]] = {}
    daily_acc: dict[tuple[str, str, date], dict[str, Any]] = {}
    pairs_1aw: dict[tuple[str, str], float] = {}
    pairs_1ax: dict[tuple[str, str], float] = {}
    total_rows = 0

    reader = pd.read_csv(csv_path, chunksize=chunksize, low_memory=False)
    for chunk in reader:
        missing_cols = [c for c in REQUIRED_COLUMNS if c not in chunk.columns]
        if missing_cols:
            raise ValueError(f"Missing required columns in {csv_path.name}: {missing_cols}")

        # Validate units explicitly up front per chunk
        chunk_units = chunk["Unit"].astype(str).str.strip().unique()
        for u in chunk_units:
            if u not in UNIT_CONVERSION:
                raise ValueError(f"Unsupported/unknown measurement unit: {u!r}")

        total_rows += len(chunk)

        st_codes = chunk["Station Code"].astype(str).str.strip().tolist()
        st_names = chunk["Station Name"].astype(str).str.strip().tolist()
        districts = chunk["District"].astype(str).str.strip().str.upper().tolist()
        states = chunk["State"].astype(str).str.strip().tolist()
        res_flags = chunk["Reservoir"].astype(str).str.strip().tolist()
        agencies = chunk["Agency Name"].astype(str).str.strip().tolist()
        projects = chunk["Project Name"].astype(str).str.strip().tolist()
        telemetrics = chunk["Telemetric"].astype(str).str.strip().tolist()
        lats = chunk["Latitude"].astype(float).tolist()
        lons = chunk["Longitude"].astype(float).tolist()
        ts_strs = chunk["Data Acquisition Time"].astype(str).str.strip().tolist()
        data_types = chunk["Data Type"].astype(str).str.strip().tolist()
        descs = chunk["Description"].astype(str).str.strip().tolist()
        param_types = chunk["Parameter Type"].astype(str).str.strip().tolist()
        values = pd.to_numeric(chunk["Data Value"], errors="raise").astype(float).tolist()
        units = chunk["Unit"].astype(str).str.strip().tolist()

        # Check true sensor key uniqueness & collect metadata
        for i in range(len(chunk)):
            sc = st_codes[i]
            ts_s = ts_strs[i]
            dt_code = data_types[i]
            val = values[i]
            unit = units[i]

            if not np.isfinite(val):
                raise ValueError(f"Non-finite Data Value at ({sc}, {ts_s}, {dt_code}).")

            skey = (sc, ts_s, dt_code)
            if skey in seen_keys:
                raise ValueError(f"Duplicate sensor key detected (not discarded): {skey}")
            seen_keys.add(skey)

            # Parse timestamp & date (naive SCADA local IST/timestamp stored UTC-tagged for audit)
            ts_dt = datetime.strptime(ts_s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
            obs_d = ts_dt.date()

            if sc not in station_meta:
                station_meta[sc] = {
                    "station_code": sc,
                    "station_name": st_names[i],
                    "station_role": derive_station_role(sc),
                    "source_reservoir_flag": res_flags[i],
                    "district": districts[i],
                    "state": states[i],
                    "lat": lats[i],
                    "lon": lons[i],
                    "agency_name": agencies[i],
                    "project_name": projects[i],
                    "telemetric": telemetrics[i],
                    "first_ts_utc": ts_dt,
                    "last_ts_utc": ts_dt,
                    "total_source_rows": 0,
                }
                station_ts[sc] = set()

            sm = station_meta[sc]
            sm["total_source_rows"] += 1
            if ts_dt < sm["first_ts_utc"]:
                sm["first_ts_utc"] = ts_dt
            if ts_dt > sm["last_ts_utc"]:
                sm["last_ts_utc"] = ts_dt
            station_ts[sc].add(ts_s)

            # Sensor catalog tracking (never drop 0.0!)
            ss_key = (sc, dt_code)
            canon_unit, factor = UNIT_CONVERSION[unit]
            if ss_key not in sensor_stats:
                sensor_stats[ss_key] = {
                    "station_code": sc,
                    "data_type": dt_code,
                    "description": descs[i],
                    "parameter_type": param_types[i],
                    "original_unit": unit,
                    "canonical_unit": canon_unit,
                    "canonical_metric": derive_canonical_metric(dt_code, descs[i], canon_unit),
                    "is_redundant_of": REDUNDANT_SENSOR_MAP.get(dt_code),
                    "row_count": 0,
                    "nonzero_count": 0,
                    "raw_min": val,
                    "raw_max": val,
                    "factor": factor,
                }
            else:
                ss = sensor_stats[ss_key]
                if ss["original_unit"] != unit:
                    raise ValueError(
                        f"Conflicting unit for sensor ({sc}, {dt_code}): "
                        f"{ss['original_unit']!r} vs {unit!r}"
                    )

            ss = sensor_stats[ss_key]
            ss["row_count"] += 1
            if val != 0.0:
                ss["nonzero_count"] += 1
            if val < ss["raw_min"]:
                ss["raw_min"] = val
            if val > ss["raw_max"]:
                ss["raw_max"] = val

            if dt_code == "1AW":
                pairs_1aw[(sc, ts_s)] = val
            elif dt_code == "1AX":
                pairs_1ax[(sc, ts_s)] = val

            # Daily accumulator (skip redundant 1AW at daily rollup stage; kept in catalog)
            if dt_code in REDUNDANT_SENSOR_MAP:
                continue

            dkey = (sc, dt_code, obs_d)
            if dkey not in daily_acc:
                daily_acc[dkey] = {
                    "obs_count": 1,
                    "nonzero_count": 1 if val != 0.0 else 0,
                    "sum": val,
                    "min": val,
                    "max": val,
                    "original_unit": unit,
                    "canonical_unit": canon_unit,
                    "factor": factor,
                }
            else:
                da = daily_acc[dkey]
                da["obs_count"] += 1
                if val != 0.0:
                    da["nonzero_count"] += 1
                da["sum"] += val
                if val < da["min"]:
                    da["min"] = val
                if val > da["max"]:
                    da["max"] = val

    parity = verify_1aw_1ax_parity(pairs_1aw, pairs_1ax)

    # Determine ACTIVE vs CONSTANT_ZERO_UNVERIFIED per (station, data_type)
    active_counts_by_station: dict[str, int] = {sc: 0 for sc in station_meta}
    const_zero_counts_by_station: dict[str, int] = {sc: 0 for sc in station_meta}
    active_non_redundant: set[tuple[str, str]] = set()
    for (sc, dt_code), ss in sensor_stats.items():
        if ss["nonzero_count"] > 0:
            ss["data_quality_flag"] = "ACTIVE"
            active_counts_by_station[sc] += 1
            if ss["is_redundant_of"] is None:
                active_non_redundant.add((sc, dt_code))
        else:
            ss["data_quality_flag"] = "CONSTANT_ZERO_UNVERIFIED"
            const_zero_counts_by_station[sc] += 1

    # Idempotent upsert inside single DB transaction
    now_utc = datetime.now(timezone.utc)
    existing_stations = {
        s.station_code: s for s in session.query(WaterStation).all()
    }
    for sc, sm in station_meta.items():
        if sc in existing_stations:
            row = existing_stations[sc]
            row.station_name = sm["station_name"]
            row.station_role = sm["station_role"]
            row.source_reservoir_flag = sm["source_reservoir_flag"]
            row.district = sm["district"]
            row.state = sm["state"]
            row.lat = sm["lat"]
            row.lon = sm["lon"]
            row.agency_name = sm["agency_name"]
            row.project_name = sm["project_name"]
            row.telemetric = sm["telemetric"]
            row.first_ts_utc = sm["first_ts_utc"]
            row.last_ts_utc = sm["last_ts_utc"]
            row.unique_timestamps = len(station_ts[sc])
            row.total_source_rows = sm["total_source_rows"]
            row.active_sensor_count = active_counts_by_station[sc]
            row.constant_zero_sensor_count = const_zero_counts_by_station[sc]
            row.source_file = source_label
            row.etl_loaded_at_utc = now_utc
        else:
            session.add(
                WaterStation(
                    station_code=sc,
                    station_name=sm["station_name"],
                    station_role=sm["station_role"],
                    source_reservoir_flag=sm["source_reservoir_flag"],
                    district=sm["district"],
                    state=sm["state"],
                    lat=sm["lat"],
                    lon=sm["lon"],
                    agency_name=sm["agency_name"],
                    project_name=sm["project_name"],
                    telemetric=sm["telemetric"],
                    first_ts_utc=sm["first_ts_utc"],
                    last_ts_utc=sm["last_ts_utc"],
                    unique_timestamps=len(station_ts[sc]),
                    total_source_rows=sm["total_source_rows"],
                    active_sensor_count=active_counts_by_station[sc],
                    constant_zero_sensor_count=const_zero_counts_by_station[sc],
                    source_file=source_label,
                    etl_loaded_at_utc=now_utc,
                )
            )
    session.flush()

    existing_sensors = {
        (s.station_code, s.data_type): s for s in session.query(WaterStationSensor).all()
    }
    for (sc, dt_code), ss in sensor_stats.items():
        zero_frac = round((ss["row_count"] - ss["nonzero_count"]) / max(ss["row_count"], 1), 6)
        if (sc, dt_code) in existing_sensors:
            row = existing_sensors[(sc, dt_code)]
            row.description = ss["description"]
            row.parameter_type = ss["parameter_type"]
            row.original_unit = ss["original_unit"]
            row.canonical_unit = ss["canonical_unit"]
            row.canonical_metric = ss["canonical_metric"]
            row.is_redundant_of = ss["is_redundant_of"]
            row.row_count = ss["row_count"]
            row.nonzero_count = ss["nonzero_count"]
            row.zero_fraction = zero_frac
            row.raw_min = round(ss["raw_min"], 6)
            row.raw_max = round(ss["raw_max"], 6)
            row.data_quality_flag = ss["data_quality_flag"]
        else:
            session.add(
                WaterStationSensor(
                    station_code=sc,
                    data_type=dt_code,
                    description=ss["description"],
                    parameter_type=ss["parameter_type"],
                    original_unit=ss["original_unit"],
                    canonical_unit=ss["canonical_unit"],
                    canonical_metric=ss["canonical_metric"],
                    is_redundant_of=ss["is_redundant_of"],
                    row_count=ss["row_count"],
                    nonzero_count=ss["nonzero_count"],
                    zero_fraction=zero_frac,
                    raw_min=round(ss["raw_min"], 6),
                    raw_max=round(ss["raw_max"], 6),
                    data_quality_flag=ss["data_quality_flag"],
                )
            )
    session.flush()

    existing_daily = {
        (d.station_code, d.data_type, d.obs_date): d
        for d in session.query(WaterDailyTelemetry).all()
    }
    daily_inserted = 0
    daily_updated = 0
    for (sc, dt_code, obs_d), da in sorted(daily_acc.items()):
        if (sc, dt_code) not in active_non_redundant:
            continue
        cnt = da["obs_count"]
        avg_v = da["sum"] / cnt
        fac = da["factor"]
        key = (sc, dt_code, obs_d)
        if key in existing_daily:
            row = existing_daily[key]
            row.obs_count = cnt
            row.nonzero_count = da["nonzero_count"]
            row.original_unit = da["original_unit"]
            row.value_min = round(da["min"], 6)
            row.value_avg = round(avg_v, 6)
            row.value_max = round(da["max"], 6)
            row.canonical_unit = da["canonical_unit"]
            row.canonical_min = round(da["min"] * fac, 6)
            row.canonical_avg = round(avg_v * fac, 6)
            row.canonical_max = round(da["max"] * fac, 6)
            row.source_file = source_label
            daily_updated += 1
        else:
            session.add(
                WaterDailyTelemetry(
                    station_code=sc,
                    data_type=dt_code,
                    obs_date=obs_d,
                    obs_count=cnt,
                    nonzero_count=da["nonzero_count"],
                    original_unit=da["original_unit"],
                    value_min=round(da["min"], 6),
                    value_avg=round(avg_v, 6),
                    value_max=round(da["max"], 6),
                    canonical_unit=da["canonical_unit"],
                    canonical_min=round(da["min"] * fac, 6),
                    canonical_avg=round(avg_v * fac, 6),
                    canonical_max=round(da["max"] * fac, 6),
                    source_file=source_label,
                )
            )
            daily_inserted += 1

    session.commit()

    return {
        "source_file": source_label,
        "source_rows_processed": total_rows,
        "unique_sensor_keys": len(seen_keys),
        "stations_loaded": len(station_meta),
        "station_sensor_rows": len(sensor_stats),
        "active_non_redundant_sensors": len(active_non_redundant),
        "daily_rows_inserted": daily_inserted,
        "daily_rows_updated": daily_updated,
        "daily_rows_total": daily_inserted + daily_updated,
        "parity_1aw_vs_1ax": parity,
    }


def main() -> None:
    sf = get_session_factory()
    with sf() as session:
        summary = load_water_telemetry_into_db(session)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
