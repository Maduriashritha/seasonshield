"""Multi-year (2010-2025) sowing & crop-stage planner with strict data separation.

Ports stage-weighted 3-hazard logic from P4 agri_intelligence.py (read-only reuse,
no modifications to P4 files) and enforces:
- Missing/NaN weather values are NEVER treated as zero rainfall.
- Alternative sowing dates are evaluated over the exact same comparable-year set.
- Explicit separation of historical frequencies, optional live 7d forecast,
  and frozen ML probabilistic predictions.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import numpy as np
import pandas as pd

from models.profiles import CROP_PROFILES, normalize_crop_name
from services.crop_varieties import get_crop_varieties
from services.historical_weather import fetch_open_meteo_forecast
from v2.monsoon_onset import load_nasa_power_dataset, resolve_nearest_reference_district

# Agronomic stage vulnerability profiles (illustrative reference weights)
STAGE_PROFILES: dict[str, list[dict[str, Any]]] = {
    "Rice": [
        {"stage": "Transplanting / Establishment", "das": 15, "drought_w": 0.9, "waterlog_w": 0.3, "heat_w": 0.4, "action": "Maintain shallow standing water (2-5 cm) during establishment; inspect bund integrity."},
        {"stage": "Active Tillering", "das": 40, "drought_w": 0.7, "waterlog_w": 0.5, "heat_w": 0.5, "action": "Monitor soil moisture and plan supplemental irrigation if dry spell persists."},
        {"stage": "Panicle Initiation / Flowering", "das": 75, "drought_w": 1.0, "waterlog_w": 0.8, "heat_w": 1.0, "action": "Critical moisture stage: avoid water stress and clear drainage channels before heavy rain."},
        {"stage": "Grain Filling", "das": 100, "drought_w": 0.8, "waterlog_w": 0.6, "heat_w": 0.7, "action": "Maintain uniform moisture; drain excess water if heavy rain coincides with ripening."},
    ],
    "Cotton": [
        {"stage": "Emergence / Seedling", "das": 20, "drought_w": 0.8, "waterlog_w": 0.9, "heat_w": 0.5, "action": "Protect seedlings from waterlogging with furrows; gap-fill if dry spell delays emergence."},
        {"stage": "Square Formation", "das": 55, "drought_w": 0.7, "waterlog_w": 0.8, "heat_w": 0.6, "action": "Keep inter-row drainage open and conserve moisture with shallow inter-cultivation."},
        {"stage": "Flowering / Boll Set", "das": 90, "drought_w": 0.95, "waterlog_w": 0.9, "heat_w": 0.85, "action": "Critical boll-set stage: prepare supplemental irrigation or emergency drainage."},
        {"stage": "Boll Development", "das": 125, "drought_w": 0.7, "waterlog_w": 0.75, "heat_w": 0.6, "action": "Avoid standing water around root zone and monitor heat stress."},
    ],
    "Maize": [
        {"stage": "Emergence", "das": 15, "drought_w": 0.7, "waterlog_w": 0.9, "heat_w": 0.5, "action": "Ensure ridge-and-furrow drainage; maize seedlings are sensitive to waterlogging."},
        {"stage": "Knee-High / Vegetative", "das": 40, "drought_w": 0.65, "waterlog_w": 0.75, "heat_w": 0.55, "action": "Apply moisture-conservation mulching if rainfall trails median."},
        {"stage": "Tasseling / Silking", "das": 65, "drought_w": 1.0, "waterlog_w": 0.8, "heat_w": 1.0, "action": "Peak vulnerability: prioritize supplemental irrigation during dry/heat spells."},
        {"stage": "Grain Fill", "das": 85, "drought_w": 0.8, "waterlog_w": 0.5, "heat_w": 0.7, "action": "Maintain root-zone moisture through soft-dough stage."},
    ],
    "Groundnut": [
        {"stage": "Establishment", "das": 15, "drought_w": 0.7, "waterlog_w": 0.8, "heat_w": 0.5, "action": "Ensure well-drained seedbed; check stand density after sowing."},
        {"stage": "Flowering / Pegging", "das": 45, "drought_w": 0.95, "waterlog_w": 0.95, "heat_w": 0.8, "action": "Keep topsoil friable for peg penetration; avoid crusting or standing water."},
        {"stage": "Pod Development", "das": 70, "drought_w": 0.9, "waterlog_w": 0.9, "heat_w": 0.65, "action": "Schedule supplemental irrigation if >= 7 dry days occur during pod filling."},
        {"stage": "Maturity", "das": 95, "drought_w": 0.4, "waterlog_w": 0.85, "heat_w": 0.4, "action": "Drain excess rain promptly to reduce pod rot risk near harvest."},
    ],
    "Red gram": [
        {"stage": "Establishment", "das": 25, "drought_w": 0.5, "waterlog_w": 1.0, "heat_w": 0.4, "action": "Ensure strong surface drainage; red gram is highly sensitive to early waterlogging."},
        {"stage": "Vegetative Branching", "das": 60, "drought_w": 0.55, "waterlog_w": 0.9, "heat_w": 0.5, "action": "Maintain ridges/furrows and monitor root-zone aeration after heavy rain."},
        {"stage": "Flowering", "das": 100, "drought_w": 0.9, "waterlog_w": 0.85, "heat_w": 0.85, "action": "Critical stage: protect flowers from prolonged dry or hot spells where water permits."},
        {"stage": "Pod Filling", "das": 130, "drought_w": 0.8, "waterlog_w": 0.7, "heat_w": 0.7, "action": "Apply moisture conservation or one life-saving irrigation if available."},
    ],
}

WINDOW_HALF_DAYS = 5
MIN_VALID_WINDOW_DAYS = 7
DRY_SPELL_STREAK_DAYS = 7
DRY_DAY_MM = 2.5
HEAVY_RAIN_DAY_MM = 64.5
HEAVY_RAIN_WIN_MM = 120.0
HEAT_TMAX_C = 36.0
DEFAULT_SOWING_SHIFTS_DAYS = [-14, -7, 0, 7, 14, 21]


def compute_soil_drainage_profile(
    soil_status: str,
    soil_profile: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Derive interpretable drainage/retention modifiers strictly from verified soil data."""
    measurements = (soil_profile or {}).get("measurements") or {}
    clay = measurements.get("soil_clay_0_5cm")
    sand = measurements.get("soil_sand_0_5cm")
    ph = measurements.get("soil_phh2o_0_5cm")

    if soil_status in ("UNKNOWN_URBAN_MASKED", "UNAVAILABLE_NOT_SAMPLED") or clay is None or sand is None:
        return {
            "soil_available": False,
            "soil_status": soil_status,
            "drainage_class": soil_status if soil_status in ("UNKNOWN_URBAN_MASKED", "UNAVAILABLE_NOT_SAMPLED") else "UNAVAILABLE",
            "waterlog_modifier": 1.0,
            "dry_spell_modifier": 1.0,
            "note": "No verified rural SoilGrids proxy available; neutral 1.0 modifiers applied.",
        }

    clay_f = float(clay)
    sand_f = float(sand)
    if clay_f >= 35.0:
        drainage = "SLOW_CLAY_RICH"
        waterlog_mod = 1.15
        dry_mod = 0.90
    elif sand_f >= 42.0:
        drainage = "FAST_SANDY_LOAM"
        waterlog_mod = 0.85
        dry_mod = 1.12
    else:
        drainage = "MODERATE_LOAM"
        waterlog_mod = 1.00
        dry_mod = 1.00

    return {
        "soil_available": True,
        "soil_status": soil_status,
        "clay_pct_0_5cm": clay_f,
        "sand_pct_0_5cm": sand_f,
        "ph_0_5cm": float(ph) if ph is not None else None,
        "drainage_class": drainage,
        "waterlog_modifier": waterlog_mod,
        "dry_spell_modifier": dry_mod,
        "sampled_village": (soil_profile or {}).get("sampled_village"),
        "note": "Derived from 250 m district rural SoilGrids v2 proxy; NOT a plot soil test.",
    }


def _evaluate_stage_window(
    rain: np.ndarray,
    tmax: np.ndarray,
    dates: list[date],
) -> dict[str, bool] | None:
    """Evaluate 3 hazards for one historical stage window with strict missing-value checks.

    Returns None if fewer than MIN_VALID_WINDOW_DAYS have finite precipitation AND temperature.
    Missing days break dry-spell streaks (never treated as zero rainfall).
    """
    valid_mask = np.isfinite(rain) & np.isfinite(tmax)
    if int(valid_mask.sum()) < MIN_VALID_WINDOW_DAYS:
        return None

    # Dry spell: >= DRY_SPELL_STREAK_DAYS consecutive calendar days with valid rain < 2.5 mm
    has_dry = False
    streak = 0
    prev_d: date | None = None
    for d, r in zip(dates, rain):
        if prev_d is not None and (d - prev_d).days != 1:
            streak = 0
        if not np.isfinite(r):
            streak = 0
        elif r < DRY_DAY_MM:
            streak += 1
            if streak >= DRY_SPELL_STREAK_DAYS:
                has_dry = True
        else:
            streak = 0
        prev_d = d

    valid_rain = rain[np.isfinite(rain)]
    valid_tmax = tmax[np.isfinite(tmax)]
    has_wet = bool((valid_rain >= HEAVY_RAIN_DAY_MM).any() or valid_rain.sum() >= HEAVY_RAIN_WIN_MM)
    has_heat = bool((valid_tmax >= HEAT_TMAX_C).any())
    return {"dry": has_dry, "wet": has_wet, "heat": has_heat}


def _years_valid_for_sowing(
    sub_df: pd.DataFrame,
    crop: str,
    sowing_mm_dd: tuple[int, int],
    years: list[int],
    window_half_days: int = WINDOW_HALF_DAYS,
) -> set[int]:
    """Return years where ALL critical stages of the crop have sufficient valid weather data."""
    valid_years: set[int] = set()
    mm, dd = sowing_mm_dd
    by_date = {
        dt_val.date(): (float(r) if pd.notna(r) else float("nan"), float(t) if pd.notna(t) else float("nan"))
        for dt_val, r, t in zip(sub_df["date"], sub_df["nasa_precip_mm"], sub_df["nasa_tmax_c"])
    }
    for yr in years:
        try:
            sow_dt = date(yr, mm, dd)
        except ValueError:
            continue
        all_ok = True
        for sp in STAGE_PROFILES[crop]:
            center = sow_dt + timedelta(days=sp["das"])
            valid_cnt = 0
            for offset in range(-window_half_days, window_half_days + 1):
                d = center + timedelta(days=offset)
                pair = by_date.get(d)
                if pair is not None and np.isfinite(pair[0]) and np.isfinite(pair[1]):
                    valid_cnt += 1
            if valid_cnt < MIN_VALID_WINDOW_DAYS:
                all_ok = False
                break
        if all_ok:
            valid_years.add(yr)
    return valid_years


def evaluate_sowing_date_on_years(
    sub_df: pd.DataFrame,
    crop: str,
    sowing_date: date,
    comparable_years: list[int],
    soil_info: dict[str, Any],
    window_half_days: int = WINDOW_HALF_DAYS,
) -> dict[str, Any]:
    """Compute stage-level historical hazard frequencies on exact comparable_years."""
    mm, dd = sowing_date.month, sowing_date.day
    by_date = {
        dt_val.date(): (float(r) if pd.notna(r) else float("nan"), float(t) if pd.notna(t) else float("nan"))
        for dt_val, r, t in zip(sub_df["date"], sub_df["nasa_precip_mm"], sub_df["nasa_tmax_c"])
    }

    stages_out: list[dict[str, Any]] = []
    excluded_year_count = 0
    for sp in STAGE_PROFILES[crop]:
        dry_hits = wet_hits = heat_hits = covered = 0
        for yr in comparable_years:
            try:
                sow_dt = date(yr, mm, dd)
            except ValueError:
                excluded_year_count += 1
                continue
            center = sow_dt + timedelta(days=sp["das"])
            win_dates = [center + timedelta(days=o) for o in range(-window_half_days, window_half_days + 1)]
            rain_arr = np.array([by_date.get(d, (np.nan, np.nan))[0] for d in win_dates], dtype=float)
            tmax_arr = np.array([by_date.get(d, (np.nan, np.nan))[1] for d in win_dates], dtype=float)
            res = _evaluate_stage_window(rain_arr, tmax_arr, win_dates)
            if res is None:
                excluded_year_count += 1
                continue
            covered += 1
            dry_hits += int(res["dry"])
            wet_hits += int(res["wet"])
            heat_hits += int(res["heat"])

        denom = max(covered, 1)
        dry_freq = dry_hits / denom
        wet_freq = wet_hits / denom
        heat_freq = heat_hits / denom
        composite = min(
            1.0,
            dry_freq * sp["drought_w"] * soil_info["dry_spell_modifier"]
            + wet_freq * sp["waterlog_w"] * soil_info["waterlog_modifier"]
            + 0.5 * heat_freq * sp["heat_w"],
        )
        projected_dt = sowing_date + timedelta(days=sp["das"])
        stages_out.append(
            {
                "stage": sp["stage"],
                "das": sp["das"],
                "projected_date": projected_dt.isoformat(),
                "action": sp["action"],
                "years_evaluated": covered,
                "dry_spell_freq": round(dry_freq, 3),
                "excess_rain_freq": round(wet_freq, 3),
                "heat_stress_freq": round(heat_freq, 3),
                "stage_hazard_index": round(composite, 3),
                "weights": {
                    "drought_w": sp["drought_w"],
                    "waterlog_w": sp["waterlog_w"],
                    "heat_w": sp["heat_w"],
                },
            }
        )

    mean_dry = float(np.mean([s["dry_spell_freq"] for s in stages_out]))
    mean_wet = float(np.mean([s["excess_rain_freq"] for s in stages_out]))
    mean_heat = float(np.mean([s["heat_stress_freq"] for s in stages_out]))
    mean_composite = float(np.mean([s["stage_hazard_index"] for s in stages_out]))

    return {
        "sowing_date": sowing_date.isoformat(),
        "sowing_mm_dd": f"{mm:02d}-{dd:02d}",
        "data_type": "HISTORICAL_OBSERVED_FREQUENCY_2010_2025",
        "comparable_years_count": len(comparable_years),
        "mean_dry_spell_freq": round(mean_dry, 3),
        "mean_excess_rain_freq": round(mean_wet, 3),
        "mean_heat_stress_freq": round(mean_heat, 3),
        "mean_hazard_index": round(mean_composite, 3),
        "excluded_stage_year_obs": excluded_year_count,
        "stages": stages_out,
    }


def _resolve_variety_info(crop: str, variety_name: str | None) -> dict[str, Any] | None:
    try:
        res = get_crop_varieties(crop=crop)
    except Exception:
        return None
    varieties = res.get("varieties", []) if isinstance(res, dict) else []
    if not variety_name:
        return None
    target = variety_name.strip().lower()
    for v in varieties:
        if target in str(v.get("variety_name", "")).lower():
            return {
                "variety_name": v.get("variety_name"),
                "duration_days_min": v.get("duration_days_min"),
                "duration_days_max": v.get("duration_days_max"),
                "source_confidence": v.get("confidence"),
            }
    return {"variety_name": variety_name, "verified_match": False}


def _build_default_candidates(sowing_date: date, extra: list[date] | None = None) -> list[date]:
    candidates: list[date] = []
    if extra:
        candidates.extend(extra)
        if sowing_date not in candidates:
            candidates.append(sowing_date)
    else:
        for shift in DEFAULT_SOWING_SHIFTS_DAYS:
            cand = sowing_date + timedelta(days=shift)
            if cand.month == 2 and cand.day == 29:
                continue
            candidates.append(cand)
    # Deduplicate preserving chronological order
    unique = sorted({c for c in candidates if not (c.month == 2 and c.day == 29)})
    return unique


def _optional_live_forecast_summary(latitude: float, longitude: float) -> dict[str, Any]:
    try:
        fc = fetch_open_meteo_forecast(latitude, longitude, forecast_days=7)
        if not fc or not fc.get("success", False):
            return {
                "available": False,
                "data_type": "LIVE_FORECAST_UNAVAILABLE",
                "reason": (fc or {}).get("message", "Live forecast unavailable."),
            }
        days = fc.get("daily", []) or fc.get("forecast", [])
        total_rain = sum(float(d.get("precipitation_mm", 0.0) or 0.0) for d in days)
        max_day_rain = max((float(d.get("precipitation_mm", 0.0) or 0.0) for d in days), default=0.0)
        return {
            "available": True,
            "data_type": "LIVE_FORECAST_7D_OPEN_METEO",
            "days_count": len(days),
            "total_precip_mm": round(total_rain, 1),
            "max_daily_precip_mm": round(max_day_rain, 1),
            "heavy_rain_alert": max_day_rain >= HEAVY_RAIN_DAY_MM,
        }
    except Exception as exc:
        return {
            "available": False,
            "data_type": "LIVE_FORECAST_UNAVAILABLE",
            "reason": str(exc),
        }


def build_season_plan(
    latitude: float,
    longitude: float,
    crop: str,
    sowing_date: date,
    soil_status: str,
    soil_profile: dict[str, Any] | None = None,
    variety: str | None = None,
    candidate_sowing_dates: list[date] | None = None,
    include_live_forecast: bool = False,
    as_of_date: date | None = None,
    df: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """Build a multi-year (2010-2025) season plan with comparable sowing-date evaluation."""
    if sowing_date.month == 2 and sowing_date.day == 29:
        raise ValueError("Feb 29 sowing date is unsupported for multi-year comparison.")

    canonical_crop = normalize_crop_name(crop)
    data = df if df is not None else load_nasa_power_dataset()
    ref = resolve_nearest_reference_district(latitude, longitude, data)
    district = ref["reference_district"]
    sub_df = data[data["district"] == district].copy()
    available_years = sorted(int(y) for y in sub_df["date"].dt.year.unique())

    soil_info = compute_soil_drainage_profile(soil_status, soil_profile)
    candidates = _build_default_candidates(sowing_date, candidate_sowing_dates)

    # Strict comparable-year intersection across ALL candidate sowing dates
    valid_sets = [
        _years_valid_for_sowing(sub_df, canonical_crop, (c.month, c.day), available_years)
        for c in candidates
    ]
    comparable_years = sorted(set.intersection(*valid_sets)) if valid_sets else []
    if not comparable_years:
        raise ValueError(
            "No common historical years contain sufficient valid weather data "
            "for all candidate sowing dates."
        )

    comparisons = [
        evaluate_sowing_date_on_years(sub_df, canonical_crop, c, comparable_years, soil_info)
        for c in candidates
    ]
    primary_eval = next(c for c in comparisons if c["sowing_date"] == sowing_date.isoformat())

    # Generate initial stage task definitions anchored to sowing_date
    ref_as_of = as_of_date or date.today()
    tasks = []
    for st in primary_eval["stages"]:
        due_dt = date.fromisoformat(st["projected_date"])
        initial_status = "due" if due_dt <= ref_as_of else "pending"
        tasks.append(
            {
                "stage_name": st["stage"],
                "das": st["das"],
                "due_date": st["projected_date"],
                "action_text": st["action"],
                "initial_status": initial_status,
            }
        )

    live_forecast = (
        _optional_live_forecast_summary(latitude, longitude)
        if include_live_forecast
        else {"available": False, "data_type": "NOT_REQUESTED"}
    )

    best_candidate = min(
        comparisons,
        key=lambda c: (c["mean_hazard_index"], c["sowing_date"]),
    )

    return {
        "crop": canonical_crop,
        "crop_duration_days_default": CROP_PROFILES[canonical_crop]["duration_days"],
        "variety": _resolve_variety_info(canonical_crop, variety),
        "sowing_date": sowing_date.isoformat(),
        "data_type": "HISTORICAL_OBSERVED_FREQUENCY_2010_2025",
        "comparable_years": comparable_years,
        "comparable_years_count": len(comparable_years),
        "weather_note": (
            "Heat stress uses Tmax >= 36.0 C only across 2010-2025 NASA POWER "
            "(VPD excluded from the 16-year baseline for cross-year consistency)."
        ),
        "soil_drainage": soil_info,
        "reference_point": ref,
        "stages": primary_eval["stages"],
        "summary_hazards": {
            "mean_dry_spell_freq": primary_eval["mean_dry_spell_freq"],
            "mean_excess_rain_freq": primary_eval["mean_excess_rain_freq"],
            "mean_heat_stress_freq": primary_eval["mean_heat_stress_freq"],
            "mean_hazard_index": primary_eval["mean_hazard_index"],
        },
        "sowing_comparison": [
            {
                "sowing_date": c["sowing_date"],
                "sowing_mm_dd": c["sowing_mm_dd"],
                "comparable_years_count": c["comparable_years_count"],
                "mean_dry_spell_freq": c["mean_dry_spell_freq"],
                "mean_excess_rain_freq": c["mean_excess_rain_freq"],
                "mean_heat_stress_freq": c["mean_heat_stress_freq"],
                "mean_hazard_index": c["mean_hazard_index"],
            }
            for c in comparisons
        ],
        "lowest_historical_hazard_sowing": best_candidate["sowing_date"],
        "tasks": tasks,
        "live_forecast_7d": live_forecast,
        "limitations": [
            "Historical hazard frequencies are descriptive 2010-2025 climatology, NOT deterministic future forecasts.",
            "NASA POWER represents ~50 km grid scale across 12 representative districts; NOT field-level weather.",
            "No crop-yield loss predictions are claimed due to absent ground-truth yield data.",
        ],
    }
