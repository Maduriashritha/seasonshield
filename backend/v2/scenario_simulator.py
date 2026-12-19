"""Milestone 3: Multi-year historical weather analogue & what-if scenario simulator.

Strictly enforces:
- Reuses M2 NASA POWER 2010-2025 loader, onset detector, stage profiles, soil
  drainage modifiers, and decision optimizer weights read-only.
- Missing/NaN/sentinel values are NEVER coerced to zero — perturbations preserve NaN.
- All option comparisons (sowing dates, varieties, irrigation strategies, baseline
  vs perturbed scenario) use the EXACT SAME comparable_years intersection.
- Exhaustive deterministic evaluation over real 2010-2025 seasons (no Monte Carlo
  noise in core metrics; explicit seed recorded for reproducibility).
- Clearly labels historical analogues vs perturbed what-if scenarios (NOT forecasts).
- Never fabricates crop yields, Cotton variety durations, or groundwater guarantees.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import numpy as np
import pandas as pd

from models.profiles import CROP_PROFILES, normalize_crop_name
from services.crop_varieties import get_crop_varieties
from v2.decision_optimizer import SCORE_TYPE, WEIGHT_PRESETS, _weighted_score
from v2.monsoon_onset import (
    detect_onset_for_series,
    load_nasa_power_dataset,
    resolve_nearest_reference_district,
)
from v2.season_planner import (
    DRY_DAY_MM,
    DRY_SPELL_STREAK_DAYS,
    HEAVY_RAIN_DAY_MM,
    HEAT_TMAX_C,
    MIN_VALID_WINDOW_DAYS,
    STAGE_PROFILES,
    WINDOW_HALF_DAYS,
    _evaluate_stage_window,
    compute_soil_drainage_profile,
)

ENGINE_VERSION = "v2.m3"
VALID_ANALOG_REGIMES = (
    "all",
    "normal_monsoon",
    "delayed_monsoon",
    "dry_years",
    "wet_years",
    "heat_years",
)
VALID_IRRIGATION_STRATEGIES = (
    "rainfed_only",
    "life_saving_1",
    "critical_stage_2",
    "full_backup_4",
)
_RELIABLE_WATER_SOURCES = {"borewell", "canal", "well", "farm pond"}

SCENARIO_PRESETS: dict[str, dict[str, Any]] = {
    "normal_monsoon": {
        "rainfall_scale_pct": 100.0,
        "onset_delay_days": 0,
        "heat_delta_c": 0.0,
        "dry_spell_injection_days": 0,
        "dry_spell_target_das": None,
        "heavy_rain_spike_mm": 0.0,
        "heavy_rain_spike_days": 0,
        "heavy_rain_target_das": None,
        "description": "Unperturbed historical analogue baseline (100% rain, 0d shift, 0 C delta).",
    },
    "delayed_monsoon": {
        "rainfall_scale_pct": 90.0,
        "onset_delay_days": 14,
        "heat_delta_c": 0.5,
        "dry_spell_injection_days": 0,
        "dry_spell_target_das": None,
        "heavy_rain_spike_mm": 0.0,
        "heavy_rain_spike_days": 0,
        "heavy_rain_target_das": None,
        "description": "Delayed sowing/onset (+14d), 90% seasonal rain, +0.5 C daytime warming.",
    },
    "dry_spell_stress": {
        "rainfall_scale_pct": 70.0,
        "onset_delay_days": 0,
        "heat_delta_c": 1.5,
        "dry_spell_injection_days": 14,
        "dry_spell_target_das": None,  # defaults to peak drought-sensitive stage
        "heavy_rain_spike_mm": 0.0,
        "heavy_rain_spike_days": 0,
        "heavy_rain_target_das": None,
        "description": "70% rainfall, +1.5 C Tmax, and 14-day zero-rain block centered on peak critical stage.",
    },
    "excess_rainfall_stress": {
        "rainfall_scale_pct": 135.0,
        "onset_delay_days": 0,
        "heat_delta_c": 0.0,
        "dry_spell_injection_days": 0,
        "dry_spell_target_das": None,
        "heavy_rain_spike_mm": 80.0,
        "heavy_rain_spike_days": 2,
        "heavy_rain_target_das": None,  # defaults to peak waterlog-sensitive stage
        "description": "135% rainfall plus two +80 mm heavy-rain spike days at peak waterlog-sensitive stage.",
    },
}

IRRIGATION_EVENT_BUDGET: dict[str, int] = {
    "rainfed_only": 0,
    "life_saving_1": 1,
    "critical_stage_2": 2,
    "full_backup_4": 4,
}


def _distribution_stats(values: list[float]) -> dict[str, float] | None:
    finite = [float(v) for v in values if v is not None and np.isfinite(v)]
    if not finite:
        return None
    arr = np.asarray(finite, dtype=float)
    p25 = float(np.percentile(arr, 25))
    p75 = float(np.percentile(arr, 75))
    return {
        "min": round(float(np.min(arr)), 3),
        "p25": round(p25, 3),
        "median": round(float(np.median(arr)), 3),
        "p75": round(p75, 3),
        "max": round(float(np.max(arr)), 3),
        "iqr": round(p75 - p25, 3),
    }


def _longest_valid_dry_streak(rain_values: list[float], dates: list[date]) -> int:
    longest = 0
    streak = 0
    prev_d: date | None = None
    for d, r in zip(dates, rain_values):
        if prev_d is not None and (d - prev_d).days != 1:
            streak = 0
        if not np.isfinite(r):
            streak = 0
        elif r < DRY_DAY_MM:
            streak += 1
            if streak > longest:
                longest = streak
        else:
            streak = 0
        prev_d = d
    return longest


def _build_daily_maps(sub_df: pd.DataFrame) -> tuple[dict[date, float], dict[date, float]]:
    precip: dict[date, float] = {}
    tmax: dict[date, float] = {}
    for dt_val, r_val, t_val in zip(
        sub_df["date"], sub_df["nasa_precip_mm"], sub_df["nasa_tmax_c"]
    ):
        d = dt_val.date()
        precip[d] = float(r_val) if pd.notna(r_val) else float("nan")
        tmax[d] = float(t_val) if pd.notna(t_val) else float("nan")
    return precip, tmax


def _season_descriptor(
    year: int,
    precip_map: dict[date, float],
    tmax_map: dict[date, float],
    median_onset_doy: float | None,
) -> dict[str, Any]:
    jun_oct_dates: list[date] = []
    cur = date(year, 6, 1)
    end = date(year, 10, 31)
    while cur <= end:
        jun_oct_dates.append(cur)
        cur += timedelta(days=1)

    rain_vals = [precip_map.get(d, float("nan")) for d in jun_oct_dates]
    tmax_vals = [tmax_map.get(d, float("nan")) for d in jun_oct_dates]
    valid_rain = [r for r in rain_vals if np.isfinite(r)]
    valid_tmax = [t for t in tmax_vals if np.isfinite(t)]

    onset = detect_onset_for_series(precip_map, year, as_of_date=None)
    delay_days = None
    if onset["onset_doy"] is not None and median_onset_doy is not None:
        delay_days = int(onset["onset_doy"]) - int(round(median_onset_doy))

    return {
        "year": year,
        "total_precip_mm": round(float(sum(valid_rain)), 1) if valid_rain else None,
        "valid_rain_days": len(valid_rain),
        "missing_rain_days": len(jun_oct_dates) - len(valid_rain),
        "rainy_days": int(sum(1 for r in valid_rain if r >= DRY_DAY_MM)),
        "heavy_rain_days": int(sum(1 for r in valid_rain if r >= HEAVY_RAIN_DAY_MM)),
        "max_dry_spell_days": _longest_valid_dry_streak(rain_vals, jun_oct_dates),
        "hot_days_ge_36c": int(sum(1 for t in valid_tmax if t >= HEAT_TMAX_C)),
        "missing_tmax_days": len(jun_oct_dates) - len(valid_tmax),
        "sustained_onset_date": onset["sustained_onset_date"],
        "onset_doy": onset["onset_doy"],
        "is_false_onset": onset["is_false_onset"],
        "onset_delay_days": delay_days,
    }


def analyze_historical_analogs(
    latitude: float,
    longitude: float,
    analog_regime: str = "all",
    baseline_start: int = 2010,
    baseline_end: int = 2025,
    df: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """Classify 2010-2025 independent Kharif seasons into weather analogue regimes."""
    regime = analog_regime.strip().lower()
    if regime not in VALID_ANALOG_REGIMES:
        raise ValueError(
            "Unsupported analog_regime. Choose from: " + ", ".join(VALID_ANALOG_REGIMES)
        )
    if baseline_start > baseline_end:
        raise ValueError("baseline_start must be <= baseline_end.")

    data = df if df is not None else load_nasa_power_dataset()
    ref = resolve_nearest_reference_district(latitude, longitude, data)
    district = ref["reference_district"]
    sub_df = data[data["district"] == district].copy()
    avail_years = sorted(
        int(y)
        for y in sub_df["date"].dt.year.unique()
        if baseline_start <= int(y) <= baseline_end
    )
    if not avail_years:
        raise ValueError(f"No historical years available inside {baseline_start}-{baseline_end}.")

    precip_map, tmax_map = _build_daily_maps(sub_df)

    # First pass: compute onset DOY per year so leave-target-year-out median is honest
    raw_doys: dict[int, int | None] = {
        yr: detect_onset_for_series(precip_map, yr, as_of_date=None)["onset_doy"]
        for yr in avail_years
    }

    seasons: list[dict[str, Any]] = []
    for yr in avail_years:
        other_doys = [d for y, d in raw_doys.items() if y != yr and d is not None]
        med_doy = float(np.median(other_doys)) if other_doys else None
        seasons.append(_season_descriptor(yr, precip_map, tmax_map, med_doy))

    # Quartiles for dry/wet/heat regime tagging
    rain_totals = [s["total_precip_mm"] for s in seasons if s["total_precip_mm"] is not None]
    hot_counts = [s["hot_days_ge_36c"] for s in seasons]
    p25_rain = float(np.percentile(rain_totals, 25)) if rain_totals else None
    p75_rain = float(np.percentile(rain_totals, 75)) if rain_totals else None
    p75_hot = float(np.percentile(hot_counts, 75)) if hot_counts else None

    for s in seasons:
        tags: list[str] = []
        delay = s["onset_delay_days"]
        if delay is not None:
            if delay <= -7:
                tags.append("EARLY_ONSET")
            elif delay >= 7:
                tags.append("DELAYED_ONSET")
            else:
                tags.append("NORMAL_ONSET")
        if p25_rain is not None and s["total_precip_mm"] is not None and s["total_precip_mm"] <= p25_rain:
            tags.append("DRY_SEASON")
        if p75_rain is not None and s["total_precip_mm"] is not None and s["total_precip_mm"] >= p75_rain:
            tags.append("EXCESS_RAIN_SEASON")
        if p75_hot is not None and s["hot_days_ge_36c"] >= p75_hot:
            tags.append("HOT_SEASON")
        s["regime_tags"] = tags

    regime_filter = {
        "all": lambda _s: True,
        "normal_monsoon": lambda s: "NORMAL_ONSET" in s["regime_tags"],
        "delayed_monsoon": lambda s: "DELAYED_ONSET" in s["regime_tags"],
        "dry_years": lambda s: "DRY_SEASON" in s["regime_tags"],
        "wet_years": lambda s: "EXCESS_RAIN_SEASON" in s["regime_tags"],
        "heat_years": lambda s: "HOT_SEASON" in s["regime_tags"],
    }[regime]
    matched = [s for s in seasons if regime_filter(s)]

    return {
        "data_type": "HISTORICAL_ANALOG_SIMULATION_2010_2025",
        "analog_regime": regime,
        "baseline_range": [avail_years[0], avail_years[-1]],
        "total_years_evaluated": len(seasons),
        "matched_years_count": len(matched),
        "matched_years": [s["year"] for s in matched],
        "reference_point": ref,
        "distribution_summary": {
            "total_precip_mm": _distribution_stats(
                [s["total_precip_mm"] for s in matched if s["total_precip_mm"] is not None]
            ),
            "rainy_days": _distribution_stats([float(s["rainy_days"]) for s in matched]),
            "heavy_rain_days": _distribution_stats([float(s["heavy_rain_days"]) for s in matched]),
            "max_dry_spell_days": _distribution_stats([float(s["max_dry_spell_days"]) for s in matched]),
            "hot_days_ge_36c": _distribution_stats([float(s["hot_days_ge_36c"]) for s in matched]),
            "onset_delay_days": _distribution_stats(
                [float(s["onset_delay_days"]) for s in matched if s["onset_delay_days"] is not None]
            ),
        },
        "seasons": matched,
        "all_seasons_thresholds": {
            "dry_season_p25_rain_mm": round(p25_rain, 1) if p25_rain is not None else None,
            "wet_season_p75_rain_mm": round(p75_rain, 1) if p75_rain is not None else None,
            "hot_season_p75_days": round(p75_hot, 1) if p75_hot is not None else None,
        },
        "assumptions": [
            "DRY_SEASON = bottom quartile of Jun-Oct cumulative rain; EXCESS_RAIN_SEASON = top quartile.",
            "Onset delay uses leave-target-year-out median DOY from rainfall heuristic (NOT official IMD).",
            "Missing rainfall or temperature days are never coerced to zero.",
        ],
        "limitations": [
            "NASA POWER represents ~50 km grid scale across 12 representative districts; NOT field-level weather.",
            "Historical analogue matching does not assign future occurrence probabilities.",
        ],
    }


def apply_perturbation_to_series(
    precip_map: dict[date, float],
    tmax_map: dict[date, float],
    year: int,
    sowing_mm_dd: tuple[int, int],
    crop: str,
    perturbation: dict[str, Any],
) -> tuple[dict[date, float], dict[date, float]]:
    """Return perturbed (precip_map, tmax_map) for one year, STRICTLY preserving NaN."""
    scale = float(perturbation["rainfall_scale_pct"]) / 100.0
    heat_delta = float(perturbation["heat_delta_c"])
    dry_days = int(perturbation.get("dry_spell_injection_days", 0) or 0)
    spike_mm = float(perturbation.get("heavy_rain_spike_mm", 0.0) or 0.0)
    spike_days = int(perturbation.get("heavy_rain_spike_days", 0) or 0)

    p_out: dict[date, float] = {}
    t_out: dict[date, float] = {}
    for d, r in precip_map.items():
        if d.year != year:
            continue
        p_out[d] = (r * scale) if np.isfinite(r) else float("nan")
    for d, t in tmax_map.items():
        if d.year != year:
            continue
        t_out[d] = (t + heat_delta) if np.isfinite(t) else float("nan")

    mm, dd = sowing_mm_dd
    try:
        sow_dt = date(year, mm, dd) + timedelta(days=int(perturbation.get("onset_delay_days", 0) or 0))
    except ValueError:
        return p_out, t_out

    stages = STAGE_PROFILES[crop]
    if dry_days > 0:
        target_das = perturbation.get("dry_spell_target_das")
        if target_das is None:
            target_das = max(stages, key=lambda s: (s["drought_w"], -s["das"]))["das"]
        center = sow_dt + timedelta(days=int(target_das))
        start_d = center - timedelta(days=dry_days // 2)
        for offset in range(dry_days):
            d = start_d + timedelta(days=offset)
            # Only perturb OBSERVED finite values; NEVER turn NaN into 0.0!
            if d in p_out and np.isfinite(p_out[d]):
                p_out[d] = 0.0

    if spike_mm > 0.0 and spike_days > 0:
        target_das = perturbation.get("heavy_rain_target_das")
        if target_das is None:
            target_das = max(stages, key=lambda s: (s["waterlog_w"], -s["das"]))["das"]
        center = sow_dt + timedelta(days=int(target_das))
        for offset in range(spike_days):
            d = center + timedelta(days=offset)
            if d in p_out and np.isfinite(p_out[d]):
                p_out[d] = p_out[d] + spike_mm

    return p_out, t_out


def _scale_stages_for_variety(crop: str, variety_row: dict[str, Any]) -> tuple[list[dict[str, Any]], bool, str]:
    """Scale stage DAS proportionally ONLY when verified duration exists (never Cotton!)."""
    base_stages = STAGE_PROFILES[crop]
    dmin = variety_row.get("duration_days_min")
    dmax = variety_row.get("duration_days_max")
    if dmin is None:
        return (
            base_stages,
            False,
            "DURATION_UNVERIFIED_DEFAULT_STAGE_PROFILE_USED",
        )
    mid_dur = 0.5 * (float(dmin) + float(dmax if dmax is not None else dmin))
    base_dur = float(CROP_PROFILES[crop]["duration_days"])
    ratio = mid_dur / base_dur
    scaled = []
    for sp in base_stages:
        scaled.append(
            {
                **sp,
                "das": max(5, int(round(sp["das"] * ratio))),
            }
        )
    return scaled, True, "PROPORTIONAL_FROM_VERIFIED_MIN_MAX_RANGE"


def _evaluate_profile_over_years(
    precip_by_year: dict[int, dict[date, float]],
    tmax_by_year: dict[int, dict[date, float]],
    years: list[int],
    sowing_mm_dd: tuple[int, int],
    onset_shift_days: int,
    stages: list[dict[str, Any]],
    soil_info: dict[str, Any],
    window_half_days: int = WINDOW_HALF_DAYS,
) -> dict[str, Any]:
    mm, dd = sowing_mm_dd
    stage_summaries: list[dict[str, Any]] = []
    per_year_composite: list[float] = []
    per_year_dry_stages: dict[int, set[int]] = {yr: set() for yr in years}
    excluded_obs = 0

    for idx, sp in enumerate(stages):
        dry_hits = wet_hits = heat_hits = covered = 0
        for yr in years:
            try:
                eff_sow = date(yr, mm, dd) + timedelta(days=onset_shift_days)
            except ValueError:
                excluded_obs += 1
                continue
            center = eff_sow + timedelta(days=int(sp["das"]))
            win_dates = [center + timedelta(days=o) for o in range(-window_half_days, window_half_days + 1)]
            p_map = precip_by_year.get(yr, {})
            t_map = tmax_by_year.get(yr, {})
            r_arr = np.array([p_map.get(d, np.nan) for d in win_dates], dtype=float)
            t_arr = np.array([t_map.get(d, np.nan) for d in win_dates], dtype=float)
            res = _evaluate_stage_window(r_arr, t_arr, win_dates)
            if res is None:
                excluded_obs += 1
                continue
            covered += 1
            if res["dry"]:
                dry_hits += 1
                per_year_dry_stages[yr].add(idx)
            wet_hits += int(res["wet"])
            heat_hits += int(res["heat"])

        denom = max(covered, 1)
        dry_f = dry_hits / denom
        wet_f = wet_hits / denom
        heat_f = heat_hits / denom
        comp = min(
            1.0,
            dry_f * sp["drought_w"] * soil_info["dry_spell_modifier"]
            + wet_f * sp["waterlog_w"] * soil_info["waterlog_modifier"]
            + 0.5 * heat_f * sp["heat_w"],
        )
        stage_summaries.append(
            {
                "stage": sp["stage"],
                "das": sp["das"],
                "years_evaluated": covered,
                "dry_spell_freq": round(dry_f, 3),
                "excess_rain_freq": round(wet_f, 3),
                "heat_stress_freq": round(heat_f, 3),
                "stage_hazard_index": round(comp, 3),
            }
        )

    for yr in years:
        try:
            eff_sow = date(yr, mm, dd) + timedelta(days=onset_shift_days)
        except ValueError:
            continue
        yr_scores = []
        for sp in stages:
            center = eff_sow + timedelta(days=int(sp["das"]))
            win_dates = [center + timedelta(days=o) for o in range(-window_half_days, window_half_days + 1)]
            p_map = precip_by_year.get(yr, {})
            t_map = tmax_by_year.get(yr, {})
            r_arr = np.array([p_map.get(d, np.nan) for d in win_dates], dtype=float)
            t_arr = np.array([t_map.get(d, np.nan) for d in win_dates], dtype=float)
            res = _evaluate_stage_window(r_arr, t_arr, win_dates)
            if res is None:
                continue
            yr_scores.append(
                min(
                    1.0,
                    float(res["dry"]) * sp["drought_w"] * soil_info["dry_spell_modifier"]
                    + float(res["wet"]) * sp["waterlog_w"] * soil_info["waterlog_modifier"]
                    + 0.5 * float(res["heat"]) * sp["heat_w"],
                )
            )
        if yr_scores:
            per_year_composite.append(float(np.mean(yr_scores)))

    mean_dry = float(np.mean([s["dry_spell_freq"] for s in stage_summaries]))
    mean_wet = float(np.mean([s["excess_rain_freq"] for s in stage_summaries]))
    mean_heat = float(np.mean([s["heat_stress_freq"] for s in stage_summaries]))
    mean_haz = float(np.mean([s["stage_hazard_index"] for s in stage_summaries]))

    return {
        "mean_dry_spell_freq": round(mean_dry, 3),
        "mean_excess_rain_freq": round(mean_wet, 3),
        "mean_heat_stress_freq": round(mean_heat, 3),
        "mean_hazard_index": round(mean_haz, 3),
        "hazard_distribution": _distribution_stats(per_year_composite),
        "excluded_stage_year_obs": excluded_obs,
        "stages": stage_summaries,
        "_per_year_dry_stages": per_year_dry_stages,
    }


def _common_valid_years(
    precip_by_year: dict[int, dict[date, float]],
    tmax_by_year: dict[int, dict[date, float]],
    candidate_years: list[int],
    profile_specs: list[tuple[tuple[int, int], int, list[dict[str, Any]]]],
    window_half_days: int = WINDOW_HALF_DAYS,
) -> list[int]:
    """Return years where EVERY profile spec has >= MIN_VALID_WINDOW_DAYS in EVERY stage."""
    valid_years: list[int] = []
    for yr in candidate_years:
        p_map = precip_by_year.get(yr, {})
        t_map = tmax_by_year.get(yr, {})
        all_ok = True
        for (mm, dd), shift_days, stages in profile_specs:
            try:
                eff_sow = date(yr, mm, dd) + timedelta(days=shift_days)
            except ValueError:
                all_ok = False
                break
            for sp in stages:
                center = eff_sow + timedelta(days=int(sp["das"]))
                cnt = 0
                for o in range(-window_half_days, window_half_days + 1):
                    d = center + timedelta(days=o)
                    r = p_map.get(d, float("nan"))
                    t = t_map.get(d, float("nan"))
                    if np.isfinite(r) and np.isfinite(t):
                        cnt += 1
                if cnt < MIN_VALID_WINDOW_DAYS:
                    all_ok = False
                    break
            if not all_ok:
                break
        if all_ok:
            valid_years.append(yr)
    return valid_years


def _irrigation_coverage_summary(
    strategy: str,
    stages: list[dict[str, Any]],
    per_year_dry_stages: dict[int, set[int]],
    water_source: str,
) -> dict[str, Any]:
    budget = IRRIGATION_EVENT_BUDGET[strategy]
    # Reserve events for highest drought-sensitivity stages first (deterministic)
    ranked_stage_idxs = [
        idx
        for idx, _sp in sorted(
            enumerate(stages),
            key=lambda pair: (-pair[1]["drought_w"], pair[1]["das"]),
        )
    ]
    covered_stage_idxs = set(ranked_stage_idxs[:budget])
    total_dry_events = 0
    buffered_dry_events = 0
    for _yr, dry_set in per_year_dry_stages.items():
        total_dry_events += len(dry_set)
        buffered_dry_events += len(dry_set & covered_stage_idxs)

    reliable_source = water_source.strip().lower() in _RELIABLE_WATER_SOURCES
    capacity_status = (
        "NO_IRRIGATION_USED"
        if budget == 0
        else ("USER_DECLARED_SOURCE_UNVERIFIED_CAPACITY" if reliable_source else "LIMITED_SOURCE_CAPACITY_UNVERIFIED")
    )
    return {
        "strategy": strategy,
        "reserved_events_per_season": budget,
        "covered_stages": [stages[i]["stage"] for i in sorted(covered_stage_idxs)],
        "total_dry_spell_stage_events": total_dry_events,
        "dry_spell_stage_events_with_buffer": buffered_dry_events,
        "dry_event_buffer_ratio": (
            round(buffered_dry_events / total_dry_events, 3) if total_dry_events > 0 else None
        ),
        "capacity_status": capacity_status,
        "note": (
            "Counts dry-spell stage exposures that align with a reserved supplemental event; "
            "does NOT guarantee groundwater availability or yield preservation."
        ),
    }


def _resolve_perturbation(scenario_preset: str, custom_perturbation: dict[str, Any] | None) -> dict[str, Any]:
    preset = scenario_preset.strip().lower()
    if preset == "custom":
        if not custom_perturbation:
            raise ValueError("custom_perturbation is required when scenario_preset='custom'.")
        return {
            "rainfall_scale_pct": float(custom_perturbation.get("rainfall_scale_pct", 100.0)),
            "onset_delay_days": int(custom_perturbation.get("onset_delay_days", 0)),
            "heat_delta_c": float(custom_perturbation.get("heat_delta_c", 0.0)),
            "dry_spell_injection_days": int(custom_perturbation.get("dry_spell_injection_days", 0)),
            "dry_spell_target_das": custom_perturbation.get("dry_spell_target_das"),
            "heavy_rain_spike_mm": float(custom_perturbation.get("heavy_rain_spike_mm", 0.0)),
            "heavy_rain_spike_days": int(custom_perturbation.get("heavy_rain_spike_days", 0)),
            "heavy_rain_target_das": custom_perturbation.get("heavy_rain_target_das"),
            "description": "User-configured custom weather stress perturbation (NOT a forecast).",
        }
    if preset not in SCENARIO_PRESETS:
        raise ValueError(
            "Unsupported scenario_preset. Choose from: "
            + ", ".join(list(SCENARIO_PRESETS.keys()) + ["custom"])
        )
    return dict(SCENARIO_PRESETS[preset])


def run_scenario_simulation(
    latitude: float,
    longitude: float,
    crop: str,
    sowing_date: date,
    water_source: str,
    soil_status: str,
    soil_profile: dict[str, Any] | None = None,
    scenario_preset: str = "normal_monsoon",
    custom_perturbation: dict[str, Any] | None = None,
    analog_years: list[int] | None = None,
    candidate_sowing_dates: list[date] | None = None,
    compare_varieties: bool = False,
    irrigation_strategies: list[str] | None = None,
    weight_preset: str = "balanced",
    seed: int = 42,
    dry_run: bool = True,
    df: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """Run deterministic multi-year analogue / perturbed what-if scenario simulation."""
    if sowing_date.month == 2 and sowing_date.day == 29:
        raise ValueError("Feb 29 sowing date is unsupported for multi-year simulation.")

    preset_key = weight_preset.strip().lower()
    if preset_key not in WEIGHT_PRESETS:
        raise ValueError(
            "Unsupported weight_preset. Choose from: " + ", ".join(sorted(WEIGHT_PRESETS))
        )
    weights = WEIGHT_PRESETS[preset_key]

    canonical_crop = normalize_crop_name(crop)
    pert = _resolve_perturbation(scenario_preset, custom_perturbation)
    is_perturbed = scenario_preset.strip().lower() != "normal_monsoon"

    data = df if df is not None else load_nasa_power_dataset()
    ref = resolve_nearest_reference_district(latitude, longitude, data)
    district = ref["reference_district"]
    sub_df = data[data["district"] == district].copy()
    all_years = sorted(int(y) for y in sub_df["date"].dt.year.unique())

    if analog_years:
        missing_yrs = sorted(set(analog_years) - set(all_years))
        if missing_yrs:
            raise ValueError(f"Requested analog_years unavailable in dataset: {missing_yrs}")
        selected_years = sorted(set(analog_years))
    else:
        selected_years = all_years

    soil_info = compute_soil_drainage_profile(soil_status, soil_profile)
    raw_precip, raw_tmax = _build_daily_maps(sub_df)

    # Split per year (unperturbed baseline + perturbed scenario)
    base_p_by_yr: dict[int, dict[date, float]] = {yr: {} for yr in selected_years}
    base_t_by_yr: dict[int, dict[date, float]] = {yr: {} for yr in selected_years}
    for d, r in raw_precip.items():
        if d.year in base_p_by_yr:
            base_p_by_yr[d.year][d] = r
    for d, t in raw_tmax.items():
        if d.year in base_t_by_yr:
            base_t_by_yr[d.year][d] = t

    pert_p_by_yr: dict[int, dict[date, float]] = {}
    pert_t_by_yr: dict[int, dict[date, float]] = {}
    for yr in selected_years:
        pp, tt = apply_perturbation_to_series(
            raw_precip, raw_tmax, yr, (sowing_date.month, sowing_date.day), canonical_crop, pert
        )
        pert_p_by_yr[yr] = pp
        pert_t_by_yr[yr] = tt

    # Collect ALL profile specs to compute ONE strict comparable_years intersection
    sowing_candidates = sorted(
        {c for c in ([sowing_date] + list(candidate_sowing_dates or [])) if not (c.month == 2 and c.day == 29)}
    )
    if candidate_sowing_dates and any(c.month == 2 and c.day == 29 for c in candidate_sowing_dates):
        raise ValueError("Feb 29 candidate sowing date is unsupported for multi-year simulation.")

    variety_specs: list[tuple[dict[str, Any], list[dict[str, Any]], bool, str]] = []
    if compare_varieties:
        v_resp = get_crop_varieties(crop=canonical_crop)
        for v_row in v_resp.get("varieties", []):
            stages_v, has_dur, scaling_label = _scale_stages_for_variety(canonical_crop, v_row)
            variety_specs.append((v_row, stages_v, has_dur, scaling_label))

    base_stages = STAGE_PROFILES[canonical_crop]
    onset_shift = int(pert["onset_delay_days"])

    all_specs: list[tuple[tuple[int, int], int, list[dict[str, Any]]]] = [
        ((sowing_date.month, sowing_date.day), 0, base_stages),
    ]
    for c in sowing_candidates:
        all_specs.append(((c.month, c.day), onset_shift, base_stages))
    for _vr, stages_v, _hd, _sl in variety_specs:
        all_specs.append(((sowing_date.month, sowing_date.day), onset_shift, stages_v))

    comparable_years = _common_valid_years(base_p_by_yr, base_t_by_yr, selected_years, all_specs)
    # Also ensure perturbed maps satisfy exact same window completeness
    comparable_years = _common_valid_years(pert_p_by_yr, pert_t_by_yr, comparable_years, all_specs)
    if not comparable_years:
        raise ValueError(
            "No common historical years contain sufficient valid weather data "
            "for the requested scenario and option comparisons."
        )

    baseline_eval = _evaluate_profile_over_years(
        base_p_by_yr, base_t_by_yr, comparable_years, (sowing_date.month, sowing_date.day), 0, base_stages, soil_info
    )
    scenario_eval = _evaluate_profile_over_years(
        pert_p_by_yr, pert_t_by_yr, comparable_years, (sowing_date.month, sowing_date.day), onset_shift, base_stages, soil_info
    )

    def _score_option(ev: dict[str, Any], delayed: bool) -> float:
        factors = {
            "drought_mitigation": max(0.0, min(1.0, 1.0 - ev["mean_dry_spell_freq"])),
            "waterlog_mitigation": max(0.0, min(1.0, 1.0 - ev["mean_excess_rain_freq"])),
            "heat_mitigation": max(0.0, min(1.0, 1.0 - ev["mean_heat_stress_freq"])),
            "onset_alignment": 0.40 if delayed else 0.85,
            "resource_feasibility": 0.80,
        }
        return _weighted_score(factors, weights)

    # Sowing comparisons over identical comparable_years & perturbed scenario
    sowing_comparisons = []
    for c in sowing_candidates:
        ev = _evaluate_profile_over_years(
            pert_p_by_yr, pert_t_by_yr, comparable_years, (c.month, c.day), onset_shift, base_stages, soil_info
        )
        sowing_comparisons.append(
            {
                "option_id": f"sowing_{c.isoformat()}",
                "sowing_date": c.isoformat(),
                "comparable_years_count": len(comparable_years),
                "mean_dry_spell_freq": ev["mean_dry_spell_freq"],
                "mean_excess_rain_freq": ev["mean_excess_rain_freq"],
                "mean_heat_stress_freq": ev["mean_heat_stress_freq"],
                "mean_hazard_index": ev["mean_hazard_index"],
                "delta_vs_baseline_hazard": round(ev["mean_hazard_index"] - baseline_eval["mean_hazard_index"], 3),
                "decision_support_score": _score_option(ev, delayed=onset_shift >= 7 and c == sowing_date),
                "score_type": SCORE_TYPE,
            }
        )
    sowing_comparisons.sort(key=lambda x: (-x["decision_support_score"], x["option_id"]))

    # Variety comparisons (honestly handling Cotton null durations!)
    variety_comparisons = []
    for v_row, stages_v, has_dur, scaling_label in variety_specs:
        ev = _evaluate_profile_over_years(
            pert_p_by_yr, pert_t_by_yr, comparable_years, (sowing_date.month, sowing_date.day), onset_shift, stages_v, soil_info
        )
        variety_comparisons.append(
            {
                "option_id": f"variety_{v_row.get('variety')}",
                "variety": v_row.get("variety"),
                "duration_days_min": v_row.get("duration_days_min"),
                "duration_days_max": v_row.get("duration_days_max"),
                "variety_duration_available": has_dur,
                "duration_scaling_assumption": scaling_label,
                "comparable_years_count": len(comparable_years),
                "mean_dry_spell_freq": ev["mean_dry_spell_freq"],
                "mean_excess_rain_freq": ev["mean_excess_rain_freq"],
                "mean_heat_stress_freq": ev["mean_heat_stress_freq"],
                "mean_hazard_index": ev["mean_hazard_index"],
                "delta_vs_baseline_hazard": round(ev["mean_hazard_index"] - baseline_eval["mean_hazard_index"], 3),
                "decision_support_score": _score_option(ev, delayed=onset_shift >= 7),
                "score_type": SCORE_TYPE,
            }
        )
    variety_comparisons.sort(key=lambda x: (-x["decision_support_score"], x["option_id"]))

    # Irrigation strategy comparisons (transparent buffer coverage, no groundwater guarantee)
    req_strategies = irrigation_strategies or list(VALID_IRRIGATION_STRATEGIES)
    for st in req_strategies:
        if st not in VALID_IRRIGATION_STRATEGIES:
            raise ValueError(
                "Unsupported irrigation strategy. Choose from: " + ", ".join(VALID_IRRIGATION_STRATEGIES)
            )
    irrigation_comparisons = [
        _irrigation_coverage_summary(
            st, base_stages, scenario_eval["_per_year_dry_stages"], water_source
        )
        for st in req_strategies
    ]

    # Confidence label based on sample count & soil availability
    if len(comparable_years) >= 10 and soil_info["soil_available"]:
        confidence = "HIGH"
    elif len(comparable_years) >= 5:
        confidence = "MODERATE"
    else:
        confidence = "LOW"

    data_type = (
        "PERTURBED_WHAT_IF_SCENARIO_NOT_FORECAST"
        if is_perturbed
        else "HISTORICAL_ANALOG_SIMULATION_2010_2025"
    )

    def _public_eval(ev: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in ev.items() if not k.startswith("_")}

    return {
        "data_type": data_type,
        "is_physical_climate_model": False,
        "is_forecast": False,
        "dry_run": bool(dry_run),
        "scenario_preset": scenario_preset.strip().lower(),
        "perturbation_spec": pert,
        "crop": canonical_crop,
        "sowing_date": sowing_date.isoformat(),
        "weight_preset": preset_key,
        "active_weights": weights,
        "yield_impact_estimated": False,
        "monetary_gain_estimated": False,
        "reference_point": ref,
        "soil_drainage": soil_info,
        "comparable_years": comparable_years,
        "comparable_years_count": len(comparable_years),
        "baseline_summary": _public_eval(baseline_eval),
        "scenario_summary": _public_eval(scenario_eval),
        "delta_scenario_vs_baseline": {
            "delta_dry_spell_freq": round(scenario_eval["mean_dry_spell_freq"] - baseline_eval["mean_dry_spell_freq"], 3),
            "delta_excess_rain_freq": round(scenario_eval["mean_excess_rain_freq"] - baseline_eval["mean_excess_rain_freq"], 3),
            "delta_heat_stress_freq": round(scenario_eval["mean_heat_stress_freq"] - baseline_eval["mean_heat_stress_freq"], 3),
            "delta_mean_hazard_index": round(scenario_eval["mean_hazard_index"] - baseline_eval["mean_hazard_index"], 3),
        },
        "comparisons": {
            "sowing_dates": sowing_comparisons,
            "varieties": variety_comparisons,
            "irrigation_strategies": irrigation_comparisons,
        },
        "uncertainty_summary": {
            "confidence_label": confidence,
            "analog_year_count": len(comparable_years),
            "baseline_hazard_spread": baseline_eval["hazard_distribution"],
            "scenario_hazard_spread": scenario_eval["hazard_distribution"],
            "excluded_stage_year_obs_baseline": baseline_eval["excluded_stage_year_obs"],
            "excluded_stage_year_obs_scenario": scenario_eval["excluded_stage_year_obs"],
        },
        "reproducibility": {
            "seed": int(seed),
            "deterministic_exhaustive_evaluation": True,
            "comparable_years": comparable_years,
            "engine_version": ENGINE_VERSION,
        },
        "assumptions": [
            "All sowing, variety, irrigation, and baseline-vs-scenario comparisons use the exact same comparable_years.",
            "Perturbations scale observed finite daily rain/temperature and NEVER coerce NaN missing days to zero.",
            "Variety stage scaling is proportional ONLY when verified PJTSAU/ICRISAT min/max durations exist (Cotton remains unscaled).",
            "Irrigation buffer ratio counts dry-spell exposures overlapping a reserved supplemental event; water-table capacity is NOT verified.",
        ],
        "limitations": [
            "Simulated scenarios are deterministic stress tests, NOT weather or climate forecasts.",
            "NASA POWER represents ~50 km grid scale across 12 representative districts; NOT field-level accuracy.",
            "No crop-yield loss percentages or monetary ROI are estimated due to missing ground-truth yield data.",
            "excess_rain_14d v2.0.0 ML model is not used here due to low probability resolution.",
        ],
    }
