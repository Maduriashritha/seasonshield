"""Transparent rule-based agricultural decision optimizer (no fabricated gains).

Strictly enforces:
- score_type = RULE_BASED_DECISION_SUPPORT_SCORE_NOT_PROBABILITY
- Explicit, documented weight presets + sensitivity checks across all presets.
- Deterministic scoring and tie-breaking.
- Zero fabricated yield improvements or monetary profit claims.
- Clear disclosure of excess_rain_14d v2.0.0 low probability resolution.
"""

from __future__ import annotations

from typing import Any

from services.crop_varieties import get_crop_varieties

SCORE_TYPE = "RULE_BASED_DECISION_SUPPORT_SCORE_NOT_PROBABILITY"

# Explicit, documented weight presets (each sums to exactly 1.0)
WEIGHT_PRESETS: dict[str, dict[str, float]] = {
    "balanced": {
        "drought_mitigation": 0.35,
        "waterlog_mitigation": 0.25,
        "heat_mitigation": 0.15,
        "onset_alignment": 0.15,
        "resource_feasibility": 0.10,
    },
    "drought_focused": {
        "drought_mitigation": 0.55,
        "waterlog_mitigation": 0.10,
        "heat_mitigation": 0.15,
        "onset_alignment": 0.10,
        "resource_feasibility": 0.10,
    },
    "waterlog_focused": {
        "drought_mitigation": 0.10,
        "waterlog_mitigation": 0.55,
        "heat_mitigation": 0.10,
        "onset_alignment": 0.15,
        "resource_feasibility": 0.10,
    },
    "heat_focused": {
        "drought_mitigation": 0.25,
        "waterlog_mitigation": 0.15,
        "heat_mitigation": 0.40,
        "onset_alignment": 0.10,
        "resource_feasibility": 0.10,
    },
}

_RELIABLE_WATER_SOURCES = {"borewell", "canal", "well", "farm pond"}


def _weighted_score(factors: dict[str, float], weights: dict[str, float]) -> float:
    raw = sum(factors[k] * weights[k] for k in weights)
    return round(100.0 * max(0.0, min(1.0, raw)), 2)


def _find_shortest_verified_variety(crop: str) -> dict[str, Any] | None:
    try:
        res = get_crop_varieties(crop=crop)
    except Exception:
        return None
    varieties = res.get("varieties", []) if isinstance(res, dict) else []
    with_dur = [
        v for v in varieties if v.get("duration_days_min") is not None
    ]
    if not with_dur:
        return None
    return min(with_dur, key=lambda v: (int(v["duration_days_min"]), str(v.get("variety_name", ""))))


def _build_actions(
    season_plan: dict[str, Any],
    onset: dict[str, Any],
    water_source: str,
    ml_signals: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    crop = season_plan["crop"]
    current_sow = season_plan["sowing_date"]
    cur_h = season_plan["summary_hazards"]
    comparisons = season_plan.get("sowing_comparison", [])
    comp_years = season_plan.get("comparable_years_count", 0)
    soil = season_plan.get("soil_drainage") or {}
    drainage_class = soil.get("drainage_class", "UNAVAILABLE")
    water_key = water_source.strip().lower()
    has_irrigation = water_key in _RELIABLE_WATER_SOURCES

    onset_status = onset.get("status", "NOT_YET_DETECTED")
    is_delayed = onset_status in ("MODERATELY_DELAYED", "SEVERELY_DELAYED")
    dry_ml_prob = ((ml_signals or {}).get("dry_spell_14d") or {}).get("probability")
    dry_elevated = cur_h["mean_dry_spell_freq"] >= 0.30 or (
        dry_ml_prob is not None and float(dry_ml_prob) >= 0.45
    )
    wet_elevated = cur_h["mean_excess_rain_freq"] >= 0.25 or drainage_class == "SLOW_CLAY_RICH"
    heat_elevated = cur_h["mean_heat_stress_freq"] >= 0.40
    live_heavy = bool((season_plan.get("live_forecast_7d") or {}).get("heavy_rain_alert"))

    best_alt = min(
        comparisons,
        key=lambda c: (c["mean_hazard_index"], c["sowing_date"]),
    ) if comparisons else None

    actions: list[dict[str, Any]] = []

    # 1. Keep current planned sowing date
    actions.append(
        {
            "action_id": "keep_planned_sowing",
            "title": f"Proceed with planned sowing date ({current_sow})",
            "category": "SOWING_TIMING",
            "evidence_source": "MEASURED_HISTORY",
            "factors": {
                "drought_mitigation": max(0.0, 1.0 - cur_h["mean_dry_spell_freq"]),
                "waterlog_mitigation": max(0.0, 1.0 - cur_h["mean_excess_rain_freq"]),
                "heat_mitigation": max(0.0, 1.0 - cur_h["mean_heat_stress_freq"]),
                "onset_alignment": 0.30 if is_delayed else 0.85,
                "resource_feasibility": 0.90,
            },
            "benefits": [
                "Maintains existing labor, input, and crop-calendar preparation.",
                f"Baseline 2010-2025 hazard index: {cur_h['mean_hazard_index']:.3f} ({comp_years} comparable years).",
            ],
            "risks": [
                "Exposes early establishment to dry stress if monsoon onset is delayed."
                if is_delayed
                else "Residual exposure to intra-seasonal dry/wet anomalies remains.",
            ],
            "assumptions": ["Assumes seed and field preparation are ready for the planned date."],
            "limitations": [
                "Based on 12-district NASA POWER climatology (~50 km), not plot microclimate.",
            ],
            "historical_hazard_delta": {
                "comparable_years_count": comp_years,
                "delta_mean_hazard_index": 0.0,
                "delta_dry_spell_freq": 0.0,
                "delta_excess_rain_freq": 0.0,
                "delta_heat_stress_freq": 0.0,
            },
        }
    )

    # 2. Shift sowing date to lowest historical hazard candidate (if different)
    if best_alt and best_alt["sowing_date"] != current_sow:
        d_haz = round(best_alt["mean_hazard_index"] - cur_h["mean_hazard_index"], 3)
        d_dry = round(best_alt["mean_dry_spell_freq"] - cur_h["mean_dry_spell_freq"], 3)
        d_wet = round(best_alt["mean_excess_rain_freq"] - cur_h["mean_excess_rain_freq"], 3)
        d_heat = round(best_alt["mean_heat_stress_freq"] - cur_h["mean_heat_stress_freq"], 3)
        actions.append(
            {
                "action_id": "shift_sowing_window",
                "title": f"Shift sowing date to {best_alt['sowing_date']}",
                "category": "SOWING_TIMING",
                "evidence_source": "MEASURED_HISTORY",
                "factors": {
                    "drought_mitigation": max(0.0, min(1.0, 1.0 - best_alt["mean_dry_spell_freq"])),
                    "waterlog_mitigation": max(0.0, min(1.0, 1.0 - best_alt["mean_excess_rain_freq"])),
                    "heat_mitigation": max(0.0, min(1.0, 1.0 - best_alt["mean_heat_stress_freq"])),
                    "onset_alignment": 0.90 if is_delayed and best_alt["sowing_date"] > current_sow else 0.70,
                    "resource_feasibility": 0.75,
                },
                "benefits": [
                    (
                        f"Over {comp_years} identical historical years, changes mean hazard index by {d_haz:+.3f} "
                        f"(dry {d_dry:+.3f}, excess rain {d_wet:+.3f}, heat {d_heat:+.3f})."
                    ),
                ],
                "risks": [
                    "Delaying sowing may shorten post-monsoon moisture availability or shift harvest timing.",
                ],
                "assumptions": ["Assumes field access, seed availability, and labor can move to the alternate date."],
                "limitations": [
                    "Historical frequency reduction does NOT guarantee lower hazard in the current season.",
                    "Yield difference is NOT estimated due to missing ground-truth yield data.",
                ],
                "historical_hazard_delta": {
                    "comparable_years_count": comp_years,
                    "delta_mean_hazard_index": d_haz,
                    "delta_dry_spell_freq": d_dry,
                    "delta_excess_rain_freq": d_wet,
                    "delta_heat_stress_freq": d_heat,
                },
            }
        )

    # 3. Supplemental irrigation readiness (gated by user water source)
    actions.append(
        {
            "action_id": "supplemental_irrigation_readiness",
            "title": "Prepare life-saving supplemental irrigation for critical stages",
            "category": "WATER_MANAGEMENT",
            "evidence_source": "USER_INPUT" if has_irrigation else "RULE_BASED_AGRONOMY",
            "factors": {
                "drought_mitigation": 0.90 if (has_irrigation and dry_elevated) else (0.70 if has_irrigation else 0.35),
                "waterlog_mitigation": 0.45,
                "heat_mitigation": 0.75 if (has_irrigation and heat_elevated) else (0.55 if has_irrigation else 0.25),
                "onset_alignment": 0.80 if is_delayed else 0.55,
                "resource_feasibility": 0.85 if has_irrigation else 0.25,
            },
            "benefits": [
                "Buffers flowering/grain-fill stages against mid-season dry spells when water is available."
                if has_irrigation
                else "Identifies water-source constraint early so drought-tolerant practices can be prioritized.",
            ],
            "risks": [
                "Pumping cost and groundwater availability are NOT modeled (verify local water table/power)."
                if has_irrigation
                else f"Declared water source '{water_source}' may not reliably support supplemental irrigation.",
            ],
            "assumptions": [f"Uses user-declared water source: {water_source} (unverified field capacity)."],
            "limitations": [
                "Groundwater levels are unavailable (CGWB quarterly CSV has 0 data rows).",
                "No electricity/diesel cost or ROI estimate is claimed.",
            ],
            "historical_hazard_delta": None,
        }
    )

    # 4. Field drainage bunds / raised beds
    actions.append(
        {
            "action_id": "drainage_preparedness",
            "title": "Prepare field drainage channels / ridge-and-furrow beds",
            "category": "DRAINAGE_MANAGEMENT",
            "evidence_source": "LIVE_FORECAST" if live_heavy else "RULE_BASED_AGRONOMY",
            "factors": {
                "drought_mitigation": 0.40,
                "waterlog_mitigation": 0.92 if (wet_elevated or live_heavy) else 0.70,
                "heat_mitigation": 0.45,
                "onset_alignment": 0.60,
                "resource_feasibility": 0.80,
            },
            "benefits": [
                "Reduces standing-water stress during heavy rainfall episodes, especially on slow-draining clay soils.",
            ],
            "risks": [
                "Requires pre-monsoon/early-season labor; over-draining sandy soils can accelerate drying.",
            ],
            "assumptions": [
                f"Soil drainage class used: {drainage_class} "
                f"(waterlog modifier={soil.get('waterlog_modifier', 1.0)})."
            ],
            "limitations": [
                "Soil texture comes from a 250 m district rural proxy (or neutral 1.0 if unavailable/masked).",
                "excess_rain_14d v2.0.0 ML model has low probability resolution; rely on live forecast for short-term storms.",
            ],
            "historical_hazard_delta": None,
        }
    )

    # 5. Mulching / moisture conservation
    actions.append(
        {
            "action_id": "mulching_moisture_conservation",
            "title": "Apply residue mulching / shallow inter-cultivation for moisture retention",
            "category": "SOIL_MOISTURE",
            "evidence_source": "RULE_BASED_AGRONOMY",
            "factors": {
                "drought_mitigation": 0.75 if dry_elevated else 0.60,
                "waterlog_mitigation": 0.40,
                "heat_mitigation": 0.72 if heat_elevated else 0.55,
                "onset_alignment": 0.65,
                "resource_feasibility": 0.85,
            },
            "benefits": [
                "Low-cost evaporation reduction during warm dry intervals between monsoon pulses.",
            ],
            "risks": [
                "Excess residue under prolonged heavy rain can increase local humidity/disease pressure.",
            ],
            "assumptions": ["Assumes local crop residue or inter-cultivation equipment is available."],
            "limitations": ["No plot-level soil moisture sensor or evapotranspiration verification available."],
            "historical_hazard_delta": None,
        }
    )

    # 6. Short-duration verified variety option (only when duration verified!)
    short_var = _find_shortest_verified_variety(crop)
    if short_var is not None:
        dmin = short_var.get("duration_days_min")
        dmax = short_var.get("duration_days_max")
        dur_str = f"{dmin}-{dmax}d" if dmax and dmax != dmin else f"{dmin}d"
        actions.append(
            {
                "action_id": "short_duration_variety_option",
                "title": f"Consider shorter-duration verified variety: {short_var.get('variety_name')} ({dur_str})",
                "category": "VARIETY_SELECTION",
                "evidence_source": "RULE_BASED_AGRONOMY",
                "factors": {
                    "drought_mitigation": 0.80 if is_delayed else 0.60,
                    "waterlog_mitigation": 0.55,
                    "heat_mitigation": 0.65 if is_delayed else 0.50,
                    "onset_alignment": 0.90 if is_delayed else 0.55,
                    "resource_feasibility": 0.65,
                },
                "benefits": [
                    f"Shortens critical crop calendar ({dur_str}, verified PJTSAU/ICRISAT source) when sowing is delayed.",
                ],
                "risks": [
                    "Local seed stock availability and suitability for specific pest/market preferences must be verified.",
                ],
                "assumptions": ["Assumes farmer has not yet purchased/sown seed for the current season."],
                "limitations": [
                    "Cotton durations remain unverified (null) and are intentionally excluded from duration claims.",
                    "No yield comparison is fabricated between varieties.",
                ],
                "historical_hazard_delta": None,
            }
        )

    return actions


def optimize_farm_decisions(
    season_plan: dict[str, Any],
    onset: dict[str, Any],
    water_source: str,
    weight_preset: str = "balanced",
    ml_signals: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Deterministically rank farming actions with explicit weights & sensitivity checks."""
    preset_key = weight_preset.strip().lower()
    if preset_key not in WEIGHT_PRESETS:
        raise ValueError(
            "Unsupported weight_preset. Choose from: " + ", ".join(sorted(WEIGHT_PRESETS))
        )

    active_weights = WEIGHT_PRESETS[preset_key]
    actions = _build_actions(season_plan, onset, water_source, ml_signals)

    ranked: list[dict[str, Any]] = []
    for a in actions:
        score = _weighted_score(a["factors"], active_weights)
        weighted_breakdown = {
            k: round(100.0 * a["factors"][k] * active_weights[k], 2)
            for k in active_weights
        }
        ranked.append(
            {
                "action_id": a["action_id"],
                "title": a["title"],
                "category": a["category"],
                "decision_support_score": score,
                "score_type": SCORE_TYPE,
                "evidence_source": a["evidence_source"],
                "factor_scores_0_1": {k: round(v, 3) for k, v in a["factors"].items()},
                "factor_breakdown_points": weighted_breakdown,
                "benefits": a["benefits"],
                "risks": a["risks"],
                "assumptions": a["assumptions"],
                "limitations": a["limitations"],
                "historical_hazard_delta": a["historical_hazard_delta"],
            }
        )

    # Deterministic sort: highest score first, tie-break alphabetically by action_id
    ranked.sort(key=lambda x: (-x["decision_support_score"], x["action_id"]))
    for idx, item in enumerate(ranked, start=1):
        item["rank"] = idx

    # Weight sensitivity analysis across all 4 explicit presets
    top_by_preset: dict[str, dict[str, Any]] = {}
    for pname, pweights in WEIGHT_PRESETS.items():
        scored = [
            (a["action_id"], _weighted_score(a["factors"], pweights))
            for a in actions
        ]
        scored.sort(key=lambda t: (-t[1], t[0]))
        top_by_preset[pname] = {
            "top_action_id": scored[0][0],
            "top_score": scored[0][1],
            "weights": pweights,
        }
    unique_tops = {v["top_action_id"] for v in top_by_preset.values()}

    evidence_types_used = sorted({r["evidence_source"] for r in ranked})
    return {
        "score_type": SCORE_TYPE,
        "weight_preset": preset_key,
        "active_weights": active_weights,
        "deterministic": True,
        "yield_impact_estimated": False,
        "monetary_gain_estimated": False,
        "wet_model_low_resolution": True,
        "evidence_types_used": evidence_types_used,
        "ranked_options": ranked,
        "weight_sensitivity": {
            "rank_stable_across_presets": len(unique_tops) == 1,
            "unique_top_actions": sorted(unique_tops),
            "top_action_by_preset": top_by_preset,
        },
        "disclaimers": [
            "decision_support_score is a transparent rule-based index (0-100), NOT a probability of success.",
            "No crop-yield gains, revenue increases, or ₹ savings are estimated or guaranteed.",
            "excess_rain_14d v2.0.0 ML model has low probability resolution (4-tree ExtraTrees); rely on short-range forecasts for imminent storms.",
            "All historical hazard comparisons use identical comparable years across candidate dates.",
        ],
    }
