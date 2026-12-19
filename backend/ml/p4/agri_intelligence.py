"""
Phase 4: Multi-year Agricultural Intelligence prototype (strictly research-isolated).

Fixes key P1/P2/P3 domain limitations without modifying production endpoints:
1. Uses 14 real monsoon seasons (2010-2023) instead of single-year 2025 overlap!
2. Evaluates THREE hazards per critical crop stage:
   - Dry spell (>= 7 consecutive days < 2.5 mm/day)
   - Excess rain / waterlogging (>= 1 day >= 64.5 mm OR 7d cum >= 120 mm)
   - Heat / evaporative stress (Tmax >= 36 C OR VPD >= 2.5 kPa)
3. Incorporates real SoilGrids v2 drainage/texture modifier (11/12 rural districts
   recovered in P3; HYDERABAD explicitly flagged 'urban_no_rural_soil').
4. Uses stage-specific agronomic vulnerability weights rather than flat scalars.
5. Explicitly disclaims yield-loss forecasting (no ground-truth district yield data).
"""

from datetime import datetime, timedelta
from pathlib import Path
import json
import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[3]
P2_DATA_DIR = REPO / "backend" / "data" / "ml"
P3_DATA_DIR = REPO / "backend" / "data" / "ml_p3"
P4_DATA_DIR = REPO / "backend" / "data" / "ml_p4"

# Agronomic stage-specific sensitivity multipliers (illustrative agronomic references)
STAGE_PROFILES = {
    "Rice": [
        {"stage": "Transplanting / Establishment", "das": 15, "drought_w": 0.9, "waterlog_w": 0.3, "heat_w": 0.4},
        {"stage": "Active Tillering", "das": 40, "drought_w": 0.7, "waterlog_w": 0.5, "heat_w": 0.5},
        {"stage": "Panicle Initiation / Flowering", "das": 75, "drought_w": 1.0, "waterlog_w": 0.8, "heat_w": 1.0},
        {"stage": "Grain Filling", "das": 100, "drought_w": 0.8, "waterlog_w": 0.6, "heat_w": 0.7},
    ],
    "Cotton": [
        {"stage": "Emergence / Seedling", "das": 20, "drought_w": 0.8, "waterlog_w": 0.9, "heat_w": 0.5},
        {"stage": "Square Formation", "das": 55, "drought_w": 0.7, "waterlog_w": 0.8, "heat_w": 0.6},
        {"stage": "Flowering / Boll Set", "das": 90, "drought_w": 0.95, "waterlog_w": 0.9, "heat_w": 0.85},
        {"stage": "Boll Development", "das": 125, "drought_w": 0.7, "waterlog_w": 0.75, "heat_w": 0.6},
    ],
    "Maize": [
        {"stage": "Emergence", "das": 15, "drought_w": 0.7, "waterlog_w": 0.9, "heat_w": 0.5},
        {"stage": "Knee-High / Vegetative", "das": 40, "drought_w": 0.65, "waterlog_w": 0.75, "heat_w": 0.55},
        {"stage": "Tasseling / Silking", "das": 65, "drought_w": 1.0, "waterlog_w": 0.8, "heat_w": 1.0},
        {"stage": "Grain Fill", "das": 85, "drought_w": 0.8, "waterlog_w": 0.5, "heat_w": 0.7},
    ],
    "Groundnut": [
        {"stage": "Establishment", "das": 15, "drought_w": 0.7, "waterlog_w": 0.8, "heat_w": 0.5},
        {"stage": "Flowering / Pegging", "das": 45, "drought_w": 0.95, "waterlog_w": 0.95, "heat_w": 0.8},
        {"stage": "Pod Development", "das": 70, "drought_w": 0.9, "waterlog_w": 0.9, "heat_w": 0.65},
        {"stage": "Maturity", "das": 95, "drought_w": 0.4, "waterlog_w": 0.85, "heat_w": 0.4},
    ],
    "Red gram": [
        {"stage": "Establishment", "das": 25, "drought_w": 0.5, "waterlog_w": 1.0, "heat_w": 0.4},
        {"stage": "Vegetative Branching", "das": 60, "drought_w": 0.55, "waterlog_w": 0.9, "heat_w": 0.5},
        {"stage": "Flowering", "das": 100, "drought_w": 0.9, "waterlog_w": 0.85, "heat_w": 0.85},
        {"stage": "Pod Filling", "das": 130, "drought_w": 0.8, "waterlog_w": 0.7, "heat_w": 0.7},
    ],
}


def compute_soil_drainage_profile(soil_row: dict | None) -> dict:
    """Derive interpretable drainage/retention modifiers strictly from verified SoilGrids texture."""
    if not soil_row or pd.isna(soil_row.get("soil_clay_0_5cm")):
        return {
            "soil_available": False,
            "drainage_class": "UNKNOWN_URBAN_MASKED",
            "waterlog_modifier": 1.0,
            "dry_spell_modifier": 1.0,
            "note": "No verified rural SoilGrids pixel (neutral 1.0 modifiers applied).",
        }
    clay = float(soil_row["soil_clay_0_5cm"])
    sand = float(soil_row["soil_sand_0_5cm"])
    # High clay -> slower drainage (higher waterlogging risk, higher moisture retention)
    if clay >= 35.0:
        drainage = "SLOW_CLAY_RICH"
        waterlog_mod = 1.15
        dry_mod = 0.90
    elif sand >= 42.0:
        drainage = "FAST_SANDY_LOAM"
        waterlog_mod = 0.85
        dry_mod = 1.12
    else:
        drainage = "MODERATE_LOAM"
        waterlog_mod = 1.00
        dry_mod = 1.00
    return {
        "soil_available": True,
        "clay_pct_0_5cm": clay,
        "sand_pct_0_5cm": sand,
        "ph_0_5cm": float(soil_row["soil_phh2o_0_5cm"]),
        "drainage_class": drainage,
        "waterlog_modifier": waterlog_mod,
        "dry_spell_modifier": dry_mod,
        "sampled_village": soil_row.get("sampled_village"),
    }


def evaluate_multi_year_sowing_risk(
    district: str,
    crop: str,
    sowing_mm_dd: str,
    weather_df: pd.DataFrame,
    soil_row: dict | None = None,
    window_half_days: int = 5,
) -> dict:
    """
    Evaluate multi-year (2010-2023) stage-level weather hazard frequencies for a given
    (district, crop, sowing MM-DD). Strictly descriptive historical climatology.
    """
    sub = weather_df[weather_df["district"] == district].copy()
    sub["date"] = pd.to_datetime(sub["date"])
    sub = sub[sub["date"].dt.year <= 2023].sort_values("date").reset_index(drop=True)
    years = sorted(sub["date"].dt.year.unique())
    mm, dd = map(int, sowing_mm_dd.split("-"))
    soil_info = compute_soil_drainage_profile(soil_row)

    stages_out = []
    for sp in STAGE_PROFILES[crop]:
        dry_hits, wet_hits, heat_hits, covered = 0, 0, 0, 0
        for yr in years:
            try:
                sow_dt = pd.Timestamp(year=yr, month=mm, day=dd)
            except ValueError:
                continue
            center = sow_dt + timedelta(days=sp["das"])
            ws, we = center - timedelta(days=window_half_days), center + timedelta(days=window_half_days)
            win = sub[(sub["date"] >= ws) & (sub["date"] <= we)]
            if len(win) < 7:
                continue
            covered += 1
            rain = win["nasa_precip_mm"].to_numpy()
            # Dry spell: >= 7 consecutive days < 2.5mm inside the stage window
            streak, has_dry = 0, False
            for r in rain:
                if r < 2.5:
                    streak += 1
                    if streak >= 7:
                        has_dry = True
                        break
                else:
                    streak = 0
            has_wet = bool((rain >= 64.5).any() or rain.sum() >= 120.0)
            has_heat = bool((win["nasa_tmax_c"] >= 36.0).any() or (win["om_vpd_max_kpa"] >= 2.5).any()) if "om_vpd_max_kpa" in win.columns else bool((win["nasa_tmax_c"] >= 36.0).any())
            dry_hits += int(has_dry)
            wet_hits += int(has_wet)
            heat_hits += int(has_heat)

        dry_freq = dry_hits / max(covered, 1)
        wet_freq = wet_hits / max(covered, 1)
        heat_freq = heat_hits / max(covered, 1)
        composite = min(
            1.0,
            dry_freq * sp["drought_w"] * soil_info["dry_spell_modifier"]
            + wet_freq * sp["waterlog_w"] * soil_info["waterlog_modifier"]
            + 0.5 * heat_freq * sp["heat_w"],
        )
        stages_out.append({
            "stage": sp["stage"],
            "das": sp["das"],
            "years_covered": covered,
            "dry_spell_freq": round(dry_freq, 3),
            "excess_rain_freq": round(wet_freq, 3),
            "heat_stress_freq": round(heat_freq, 3),
            "stage_hazard_score": round(composite, 3),
        })

    mean_score = float(np.mean([s["stage_hazard_score"] for s in stages_out]))
    return {
        "district": district,
        "crop": crop,
        "sowing_mm_dd": sowing_mm_dd,
        "years_analyzed": f"{min(years)}-{max(years)} ({len(years)} seasons)",
        "soil_profile": soil_info,
        "mean_stage_hazard_score": round(mean_score, 3),
        "stages": stages_out,
        "data_type": "MULTI_YEAR_HISTORICAL_STAGE_HAZARD_CLIMATOLOGY",
        "disclaimer": "Historical weather-hazard overlap frequency weighted by illustrative stage sensitivity and soil texture; NOT a crop yield-loss forecast.",
    }


def compare_sowing_windows(district: str, crop: str, weather_df: pd.DataFrame, soil_row: dict | None = None) -> dict:
    """Compare candidate Kharif sowing dates (Jun 1 - Jul 15) strictly on 2010-2023 climatology."""
    candidates = ["06-01", "06-15", "07-01", "07-15"]
    comparisons = [evaluate_multi_year_sowing_risk(district, crop, dt, weather_df, soil_row) for dt in candidates]
    best = min(comparisons, key=lambda x: x["mean_stage_hazard_score"])
    return {
        "district": district,
        "crop": crop,
        "lowest_historical_hazard_window": best["sowing_mm_dd"],
        "windows": [
            {
                "sowing_mm_dd": c["sowing_mm_dd"],
                "mean_stage_hazard_score": c["mean_stage_hazard_score"],
                "peak_stage_hazard": max(s["stage_hazard_score"] for s in c["stages"]),
            }
            for c in comparisons
        ],
    }
