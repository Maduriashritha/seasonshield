"""Delayed monsoon onset detection using a transparent rainfall-based heuristic.

IMPORTANT:
- This module implements an explicit rainfall-based agronomic heuristic,
  NOT official India Meteorological Department (IMD) synoptic onset declaration.
- Missing, NaN, sentinel (<= -900), or negative rainfall values are NEVER
  coerced to zero; incomplete 3-day windows are skipped and missing days break
  dry-spell streaks.
- Historical backtesting always excludes the target year from the baseline.
"""

from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache
from math import isfinite
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from services.weather_data import MAX_GRID_DISTANCE_KM, calculate_distance, validate_coordinates

BACKEND_DIR = Path(__file__).resolve().parent.parent
NASA_POWER_CSV = BACKEND_DIR / "data" / "ml" / "nasa_power_telangana_12districts_2010_2025.csv"

# Heuristic defaults (explicitly documented, not official IMD criteria)
DEFAULT_WINDOW_DAYS = 3
DEFAULT_CUM_RAIN_MM = 30.0
DEFAULT_MIN_RAINY_DAYS = 2
DEFAULT_RAINY_DAY_MM = 2.5
DEFAULT_FALSE_ONSET_DRY_STREAK = 10
DEFAULT_FALSE_ONSET_LOOKAHEAD = 14
SEASON_START_MM_DD = (6, 1)
SEASON_END_MM_DD = (8, 31)

EARLY_THRESHOLD_DAYS = -7
MOD_DELAY_THRESHOLD_DAYS = 7
SEV_DELAY_THRESHOLD_DAYS = 15

METHOD_LABEL = "RAINFALL_HEURISTIC_NOT_OFFICIAL_IMD"


@lru_cache(maxsize=1)
def load_nasa_power_dataset(csv_path: str | None = None) -> pd.DataFrame:
    """Load and sanitize the 2010-2025 NASA POWER 12-district dataset once."""
    path = Path(csv_path) if csv_path else NASA_POWER_CSV
    if not path.exists():
        raise FileNotFoundError(f"Historical NASA POWER dataset missing: {path}")

    df = pd.read_csv(path)
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.dropna(subset=["district", "latitude", "longitude", "date"]).copy()
    df["district"] = df["district"].astype(str).str.strip().str.upper()

    for col in ["nasa_precip_mm", "nasa_tmax_c", "nasa_tmin_c", "nasa_rh2m_pct", "nasa_solar_mj_m2"]:
        if col in df.columns:
            series = pd.to_numeric(df[col], errors="coerce")
            # Never replace sentinels/missing with 0; mask strictly as NaN.
            series = series.where(series > -900.0, np.nan)
            if col == "nasa_precip_mm":
                series = series.where(series >= 0.0, np.nan)
            df[col] = series

    return df.sort_values(["district", "date"]).reset_index(drop=True)


def get_reference_points(df: pd.DataFrame | None = None) -> pd.DataFrame:
    """Return the 12 NASA POWER representative district coordinates."""
    data = df if df is not None else load_nasa_power_dataset()
    return (
        data[["district", "zone", "latitude", "longitude"]]
        .drop_duplicates(subset=["district"])
        .sort_values("district")
        .reset_index(drop=True)
    )


def resolve_nearest_reference_district(
    latitude: float,
    longitude: float,
    df: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """Map coordinates to the nearest NASA POWER reference district (disclosing distance)."""
    lat, lon = validate_coordinates(latitude, longitude)
    refs = get_reference_points(df)

    best_row = None
    best_dist = float("inf")
    for row in refs.itertuples(index=False):
        d = calculate_distance(lat, lon, float(row.latitude), float(row.longitude))
        if d < best_dist:
            best_dist = d
            best_row = row

    if best_row is None or not isfinite(best_dist):
        raise ValueError("Unable to resolve nearest reference district.")

    # Telangana coverage guard using slightly generous buffer for border points
    # (12 points are sparser than 0.25-deg IMD grid; actual max TG distance ~100-130 km).
    if best_dist > max(MAX_GRID_DISTANCE_KM * 3.0, 150.0):
        raise ValueError(
            f"Location ({lat:.4f}, {lon:.4f}) is {best_dist:.1f} km from the nearest "
            "supported Telangana NASA POWER reference district."
        )

    return {
        "reference_district": str(best_row.district),
        "reference_zone": str(best_row.zone),
        "reference_lat": float(best_row.latitude),
        "reference_lon": float(best_row.longitude),
        "reference_distance_km": round(best_dist, 2),
        "exact_district_match": best_dist <= 5.0,
    }


def _has_following_dry_spell(
    daily_precip: dict[date, float],
    trigger_date: date,
    rainy_day_mm: float = DEFAULT_RAINY_DAY_MM,
    dry_streak_required: int = DEFAULT_FALSE_ONSET_DRY_STREAK,
    lookahead_days: int = DEFAULT_FALSE_ONSET_LOOKAHEAD,
) -> tuple[bool, int]:
    """Check whether trigger_date is followed by a long valid dry streak.

    Missing dates or NaN precipitation values BREAK the streak (never assumed 0).
    Returns (is_false_onset, missing_days_in_lookahead).
    """
    streak = 0
    missing = 0
    for offset in range(1, lookahead_days + 1):
        d = trigger_date + timedelta(days=offset)
        val = daily_precip.get(d, float("nan"))
        if not isfinite(val):
            streak = 0
            missing += 1
            continue
        if val < rainy_day_mm:
            streak += 1
            if streak >= dry_streak_required:
                return True, missing
        else:
            streak = 0
    return False, missing


def detect_onset_for_series(
    daily_precip: dict[date, float],
    year: int,
    as_of_date: date | None = None,
    window_days: int = DEFAULT_WINDOW_DAYS,
    cum_rain_mm: float = DEFAULT_CUM_RAIN_MM,
    min_rainy_days: int = DEFAULT_MIN_RAINY_DAYS,
    rainy_day_mm: float = DEFAULT_RAINY_DAY_MM,
    false_onset_dry_streak: int = DEFAULT_FALSE_ONSET_DRY_STREAK,
    false_onset_lookahead: int = DEFAULT_FALSE_ONSET_LOOKAHEAD,
) -> dict[str, Any]:
    """Detect monsoon onset in one year strictly up to as_of_date (no future leakage)."""
    season_start = date(year, SEASON_START_MM_DD[0], SEASON_START_MM_DD[1])
    season_end = date(year, SEASON_END_MM_DD[0], SEASON_END_MM_DD[1])
    effective_end = min(season_end, as_of_date) if as_of_date is not None else season_end

    if effective_end < season_start:
        return {
            "year": year,
            "first_trigger_date": None,
            "sustained_onset_date": None,
            "is_false_onset": False,
            "false_onset_dates": [],
            "onset_doy": None,
            "days_observed": 0,
            "valid_days": 0,
            "missing_days": 0,
            "lookahead_truncated": False,
            "effective_end_date": effective_end.isoformat(),
        }

    # Count coverage inside [season_start, effective_end]
    days_observed = (effective_end - season_start).days + 1
    valid_days = 0
    missing_days = 0
    d_iter = season_start
    while d_iter <= effective_end:
        v = daily_precip.get(d_iter, float("nan"))
        if isfinite(v):
            valid_days += 1
        else:
            missing_days += 1
        d_iter += timedelta(days=1)

    first_trigger: date | None = None
    sustained_onset: date | None = None
    false_onset_dates: list[str] = []
    lookahead_truncated = False

    # Slide strictly inside observed dates up to effective_end
    cand = season_start + timedelta(days=window_days - 1)
    while cand <= effective_end:
        vals = [
            daily_precip.get(cand - timedelta(days=k), float("nan"))
            for k in range(window_days)
        ]
        # Missing/NaN in trigger window -> skip (never coerce to 0)
        if not all(isfinite(v) for v in vals):
            cand += timedelta(days=1)
            continue

        total_rain = sum(vals)
        rainy_days = sum(1 for v in vals if v >= rainy_day_mm)
        if total_rain >= cum_rain_mm and rainy_days >= min_rainy_days:
            if first_trigger is None:
                first_trigger = cand
            # Only inspect lookahead inside observed range (<= effective_end)
            lookahead_end = cand + timedelta(days=false_onset_lookahead)
            if lookahead_end > effective_end:
                lookahead_truncated = True
                # Cannot rule out false onset yet if truncated; treat as sustained candidate
                # only if enough lookahead exists or season ended.
                if as_of_date is not None and as_of_date < season_end:
                    # Wait for full lookahead before confirming false vs sustained
                    truncated_precip = {
                        k: v for k, v in daily_precip.items() if k <= effective_end
                    }
                    is_false, _ = _has_following_dry_spell(
                        truncated_precip,
                        cand,
                        rainy_day_mm=rainy_day_mm,
                        dry_streak_required=false_onset_dry_streak,
                        lookahead_days=false_onset_lookahead,
                    )
                else:
                    is_false, _ = _has_following_dry_spell(
                        daily_precip,
                        cand,
                        rainy_day_mm=rainy_day_mm,
                        dry_streak_required=false_onset_dry_streak,
                        lookahead_days=false_onset_lookahead,
                    )
            else:
                is_false, _ = _has_following_dry_spell(
                    daily_precip,
                    cand,
                    rainy_day_mm=rainy_day_mm,
                    dry_streak_required=false_onset_dry_streak,
                    lookahead_days=false_onset_lookahead,
                )

            if is_false:
                false_onset_dates.append(cand.isoformat())
                cand += timedelta(days=1)
                continue
            sustained_onset = cand
            break
        cand += timedelta(days=1)

    return {
        "year": year,
        "first_trigger_date": first_trigger.isoformat() if first_trigger else None,
        "sustained_onset_date": sustained_onset.isoformat() if sustained_onset else None,
        "is_false_onset": len(false_onset_dates) > 0,
        "false_onset_dates": false_onset_dates,
        "onset_doy": sustained_onset.timetuple().tm_yday if sustained_onset else None,
        "days_observed": days_observed,
        "valid_days": valid_days,
        "missing_days": missing_days,
        "lookahead_truncated": lookahead_truncated,
        "effective_end_date": effective_end.isoformat(),
    }


def _doy_to_date(year: int, doy: int) -> date:
    doy_clamped = max(1, min(365, int(doy)))
    return date(year, 1, 1) + timedelta(days=doy_clamped - 1)


def _classify_onset(
    year: int,
    target_result: dict[str, Any],
    median_doy: float | None,
    as_of_date: date | None,
) -> tuple[str, int | None, str]:
    """Classify onset considering both as_of_date and historical median DOY."""
    if median_doy is None:
        if target_result["sustained_onset_date"] is None:
            return "NOT_YET_DETECTED", None, "Insufficient baseline years to classify delay."
        return "NORMAL", 0, "Sustained onset detected; baseline unavailable for delay comparison."

    median_int = int(round(median_doy))
    median_dt = _doy_to_date(year, median_int)

    if target_result["sustained_onset_date"] is not None:
        onset_dt = date.fromisoformat(target_result["sustained_onset_date"])
        delay_days = (onset_dt - median_dt).days
        if delay_days <= EARLY_THRESHOLD_DAYS:
            return "EARLY", delay_days, f"Sustained onset {abs(delay_days)}d earlier than median."
        if delay_days >= SEV_DELAY_THRESHOLD_DAYS:
            return "SEVERELY_DELAYED", delay_days, f"Sustained onset {delay_days}d later than median."
        if delay_days >= MOD_DELAY_THRESHOLD_DAYS:
            return "MODERATELY_DELAYED", delay_days, f"Sustained onset {delay_days}d later than median."
        return "NORMAL", delay_days, f"Sustained onset within normal window ({delay_days:+d}d vs median)."

    # No sustained onset detected yet -> use as_of_date relative to median onset!
    ref_date = as_of_date or date(year, SEASON_END_MM_DD[0], SEASON_END_MM_DD[1])
    days_past_median = (ref_date - median_dt).days

    if ref_date < median_dt + timedelta(days=MOD_DELAY_THRESHOLD_DAYS):
        return (
            "NOT_YET_DETECTED",
            days_past_median if days_past_median > 0 else None,
            f"No sustained onset detected as of {ref_date.isoformat()}; median onset is {median_dt.isoformat()}.",
        )
    if days_past_median >= SEV_DELAY_THRESHOLD_DAYS:
        return (
            "SEVERELY_DELAYED",
            days_past_median,
            f"No sustained onset detected as of {ref_date.isoformat()}, already {days_past_median}d past median ({median_dt.isoformat()}).",
        )
    return (
        "MODERATELY_DELAYED",
        days_past_median,
        f"No sustained onset detected as of {ref_date.isoformat()}, already {days_past_median}d past median ({median_dt.isoformat()}).",
    )


def _district_daily_precip(df: pd.DataFrame, district: str) -> dict[date, float]:
    sub = df[df["district"] == district.strip().upper()]
    out: dict[date, float] = {}
    for dt_val, p_val in zip(sub["date"], sub["nasa_precip_mm"]):
        d = dt_val.date()
        out[d] = float(p_val) if pd.notna(p_val) else float("nan")
    return out


def analyze_monsoon_onset(
    latitude: float,
    longitude: float,
    year: int = 2025,
    as_of_date: date | None = None,
    baseline_start: int = 2010,
    baseline_end: int = 2025,
    exclude_target_from_baseline: bool = True,
    df: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """Compute onset detection + leave-target-year-out baseline stats for a location."""
    data = df if df is not None else load_nasa_power_dataset()
    ref = resolve_nearest_reference_district(latitude, longitude, data)
    district = ref["reference_district"]
    daily_precip = _district_daily_precip(data, district)

    if baseline_start > baseline_end:
        raise ValueError("baseline_start must be <= baseline_end.")

    available_years = sorted(
        int(y) for y in data[data["district"] == district]["date"].dt.year.unique()
    )
    if year not in available_years:
        raise ValueError(
            f"Year {year} is not available in historical NASA POWER dataset "
            f"({available_years[0]}-{available_years[-1]})."
        )

    baseline_years = [
        y
        for y in available_years
        if baseline_start <= y <= baseline_end
        and not (exclude_target_from_baseline and y == year)
    ]

    baseline_doys: list[int] = []
    baseline_details: list[dict[str, Any]] = []
    for by in baseline_years:
        res = detect_onset_for_series(daily_precip, by, as_of_date=None)
        if res["onset_doy"] is not None:
            baseline_doys.append(int(res["onset_doy"]))
        baseline_details.append(
            {
                "year": by,
                "sustained_onset_date": res["sustained_onset_date"],
                "first_trigger_date": res["first_trigger_date"],
                "is_false_onset": res["is_false_onset"],
            }
        )

    median_doy = float(np.median(baseline_doys)) if baseline_doys else None
    p25_doy = float(np.percentile(baseline_doys, 25)) if baseline_doys else None
    p75_doy = float(np.percentile(baseline_doys, 75)) if baseline_doys else None
    median_date = _doy_to_date(year, int(round(median_doy))).isoformat() if median_doy is not None else None

    effective_as_of = as_of_date
    if effective_as_of is not None and effective_as_of.year != year:
        if effective_as_of.year < year:
            effective_as_of = date(year, 5, 31)
        else:
            effective_as_of = date(year, SEASON_END_MM_DD[0], SEASON_END_MM_DD[1])

    target = detect_onset_for_series(daily_precip, year, as_of_date=effective_as_of)
    status_label, delay_days, status_note = _classify_onset(
        year=year,
        target_result=target,
        median_doy=median_doy,
        as_of_date=effective_as_of,
    )

    if len(baseline_doys) >= 10 and target["missing_days"] == 0 and not target["lookahead_truncated"]:
        confidence = "HIGH"
    elif len(baseline_doys) >= 5 and target["missing_days"] <= 5:
        confidence = "MODERATE"
    else:
        confidence = "LOW"

    data_type = (
        "PARTIAL_SEASON_IN_PROGRESS"
        if (effective_as_of is not None and effective_as_of < date(year, 8, 31))
        else "HISTORICAL_NASA_POWER_16YR"
    )

    return {
        "method": METHOD_LABEL,
        "data_type": data_type,
        "year": year,
        "as_of_date": effective_as_of.isoformat() if effective_as_of else date(year, 8, 31).isoformat(),
        "onset_detected": target["sustained_onset_date"] is not None,
        "onset_date": target["sustained_onset_date"],
        "sustained_onset_date": target["sustained_onset_date"],
        "first_trigger_date": target["first_trigger_date"],
        "is_false_onset": target["is_false_onset"],
        "false_onset_dates": target["false_onset_dates"],
        "median_onset_date": median_date,
        "median_onset_doy": round(median_doy, 1) if median_doy is not None else None,
        "baseline_iqr_doy": (
            [round(p25_doy, 1), round(p75_doy, 1)]
            if p25_doy is not None and p75_doy is not None
            else None
        ),
        "delay_days": delay_days,
        "status": status_label,
        "status_note": status_note,
        "confidence_label": confidence,
        "baseline_years_count": len(baseline_doys),
        "excluded_target_year": year if exclude_target_from_baseline else None,
        "missing_days_in_window": target["missing_days"],
        "valid_days_in_window": target["valid_days"],
        "lookahead_truncated": target["lookahead_truncated"],
        "criteria_used": {
            "window_days": DEFAULT_WINDOW_DAYS,
            "cumulative_rainfall_mm": DEFAULT_CUM_RAIN_MM,
            "min_rainy_days": DEFAULT_MIN_RAINY_DAYS,
            "rainy_day_threshold_mm": DEFAULT_RAINY_DAY_MM,
            "false_onset_dry_streak_days": DEFAULT_FALSE_ONSET_DRY_STREAK,
            "false_onset_lookahead_days": DEFAULT_FALSE_ONSET_LOOKAHEAD,
            "early_threshold_days": EARLY_THRESHOLD_DAYS,
            "moderately_delayed_threshold_days": MOD_DELAY_THRESHOLD_DAYS,
            "severely_delayed_threshold_days": SEV_DELAY_THRESHOLD_DAYS,
            "missing_value_policy": "NEVER_COERCE_TO_ZERO_SKIP_INCOMPLETE_WINDOWS",
        },
        "reference_point": ref,
        "baseline_summary": baseline_details,
        "spatial_provenance": {
            "user_entity_level": "POINT",
            "weather_source_resolution": "NASA_POWER_12_DISTRICT_REPRESENTATIVE_POINTS (~50 km)",
            "nearest_reference_district": district,
            "reference_distance_km": ref["reference_distance_km"],
            "ml_training_support": "12_DISTRICT_REPRESENTATIVE_POINTS",
            "field_level_calibrated": False,
        },
    }
