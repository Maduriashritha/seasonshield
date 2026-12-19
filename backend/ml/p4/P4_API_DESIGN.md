# SeasonShield P4 — Proposed Additive API Design

> **Status:** DESIGN PROPOSAL ONLY — **no production endpoints have been modified or added** in `backend/main.py` or `backend/services/ml_service.py`.
> All existing P0/P1/P2/P3 routes (`/analyze`, `/risk`, `/crop-stages`, `/crop-varieties`, `/districts`, `/villages`, `/weather/*`, `/ml/models`, `/ml/predict-risk`, `/hybrid-risk`) remain completely unchanged and backward-compatible.

---

## Backward-Compatibility Strategy
1. Every P4 capability is exposed under new additive paths (`/ml/v4/*` and `/agri/*`).
2. Existing `/ml/predict-risk` continues to serve `dry_spell_14d` (`v3.0.0`) and `excess_rain_14d` (`v2.0.0`) with unchanged required fields.
3. All P4 endpoints enforce the same Telangana geographic bounds check (`validate_coordinates`), strict ISO date regex validation, graceful `available: false` degradation in `.venv` (Python `3.14.7` without ML packages), and explicit `data_type` provenance labels.
4. No endpoint claims crop yield-loss prediction without ground-truth district yield data.

---

## 1. `GET /ml/v4/predict-excess-rain-7d`
**Purpose:** Calibrated 7-day forward excess-rainfall probability (`>= 1` day `>= 64.5 mm` OR 7-day cumulative `>= 120 mm`) using the P4 experimental model, Platt sigmoid calibration, and standardized SHAP/model attribution.

### Query Parameters
| Name | Type | Required | Constraints / Default |
|---|---|---:|---|
| `latitude` | `float` | Yes | `-90..90` (Telangana bounds) |
| `longitude` | `float` | Yes | `-180..180` (Telangana bounds) |
| `as_of_date` | `str` | No | `YYYY-MM-DD`, defaults to latest available window |
| `alert_mode` | `str` | No | `balanced` (default) \| `high_recall` \| `high_precision` |

### Example Response (`200 OK`)
```json
{
  "available": true,
  "data_type": "ML_PROBABILISTIC_PREDICTION",
  "model_version": "4.0.0-p4-experimental",
  "target": "excess_rain_7d",
  "event_definition": ">=1 day >=64.5mm OR 7-day cumulative >=120mm",
  "forecast_horizon_days": 7,
  "effective_as_of_date": "2023-07-15",
  "location": { "latitude": 17.385, "longitude": 78.4867 },
  "selected_model_name": "random_forest_unweighted",
  "calibrated": true,
  "calibration_method": "platt_sigmoid",
  "raw_probability": 0.0821,
  "probability": 0.0914,
  "decision_threshold": 0.10,
  "alert_mode": "balanced",
  "predicted_event": false,
  "risk_band": "MODERATE",
  "risk_bands_oof_quantile": { "low_upper": 0.031, "moderate_upper": 0.122 },
  "explainer_method": "TreeExplainer",
  "shap_unit": "probability",
  "shap_top_drivers": [],
  "input_sources": ["NASA_POWER_DAILY", "OPEN_METEO_ERA5_EXT"],
  "disclaimer": "Estimates a 7-day forward weather event; NOT a guaranteed forecast or yield-loss prediction."
}
```

---

## 2. `GET /ml/v4/predict-dry-spell`
**Purpose:** Research comparison endpoint exposing the P4 dry-spell candidate alongside the active P3 `dry_spell_14d` (`v3.0.0`) production prediction for shadow evaluation without altering `/ml/predict-risk`.

### Query Parameters
| Name | Type | Required | Constraints / Default |
|---|---|---:|---|
| `latitude` | `float` | Yes | Telangana bounds |
| `longitude` | `float` | Yes | Telangana bounds |
| `as_of_date` | `str` | No | `YYYY-MM-DD` |
| `include_p3_shadow` | `bool` | No | `true` |

### Example Response (`200 OK`)
```json
{
  "data_type": "ML_SHADOW_COMPARISON",
  "target": "dry_spell_14d",
  "location": { "latitude": 17.385, "longitude": 78.4867 },
  "effective_as_of_date": "2023-07-15",
  "production_p3": {
    "model_version": "3.0.0",
    "selected_model_name": "logistic_regression",
    "probability": 0.2617,
    "risk_band": "LOW",
    "explainer_method": "LinearLogOddsExact"
  },
  "candidate_p4": {
    "model_version": "4.0.0-p4-experimental",
    "feature_set": "selected_via_cv",
    "probability": 0.2489,
    "risk_band": "LOW",
    "calibrated": true,
    "calibration_method": "platt_sigmoid"
  }
}
```

---

## 3. `GET /ml/v4/soil-moisture`
**Purpose:** Returns dynamic ERA5-Land topsoil (`0–7 cm`) and root-zone (`7–28 cm`) volumetric soil moisture, 3-day moisture trend, root-zone gradient, and verified rural ISRIC SoilGrids v2 drainage profile (`11/12` rural districts; `HYDERABAD` explicitly flagged `UNKNOWN_URBAN_MASKED`).

### Query Parameters
| Name | Type | Required | Constraints / Default |
|---|---|---:|---|
| `latitude` | `float` | Yes | Telangana bounds |
| `longitude` | `float` | Yes | Telangana bounds |
| `as_of_date` | `str` | No | `YYYY-MM-DD` |

### Example Response (`200 OK`)
```json
{
  "data_type": "REANALYSIS_SOIL_MOISTURE_AND_STATIC_TEXTURE",
  "location": { "latitude": 19.6303, "longitude": 78.6695 },
  "nearest_district": "ADILABAD",
  "effective_as_of_date": "2023-07-15",
  "dynamic_soil_moisture": {
    "source": "Open-Meteo ERA5-Land",
    "sm_0_7cm_m3_m3": 0.342,
    "sm_7_28cm_m3_m3": 0.318,
    "sm_0_7cm_7d_mean": 0.310,
    "sm_0_7cm_3d_delta": 0.048,
    "root_zone_gradient": 0.024,
    "moisture_status": "ADEQUATE"
  },
  "static_soil_profile": {
    "source": "ISRIC SoilGrids v2 (TELANGANA.shp RURAL polygon)",
    "soil_available": true,
    "sampled_village": "Mangurla",
    "clay_pct_0_5cm": 37.8,
    "sand_pct_0_5cm": 27.4,
    "ph_0_5cm": 7.0,
    "drainage_class": "SLOW_CLAY_RICH",
    "waterlog_modifier": 1.15,
    "dry_spell_modifier": 0.90
  }
}
```

---

## 4. `GET /ml/v4/climate-enhanced-risk`
**Purpose:** Provides transparent context combining lagged large-scale climate modes (NOAA ONI/ENSO `lag1m/lag2m`, NOAA DMI/IOD `lag1m/lag2m`, Australian BoM MJO RMM `lag1d`), dynamic soil moisture, and probabilistic ML hazard risks (`dry_spell_14d` + `excess_rain_7d` + `excess_rain_14d`) without blending sources silently.

### Query Parameters
| Name | Type | Required | Constraints / Default |
|---|---|---:|---|
| `latitude` | `float` | Yes | Telangana bounds |
| `longitude` | `float` | Yes | Telangana bounds |
| `crop` | `str` | Yes | `Rice \| Cotton \| Maize \| Groundnut \| Red gram` |
| `sowing_date` | `str` | Yes | `YYYY-MM-DD` |
| `as_of_date` | `str` | No | `YYYY-MM-DD` |

### Example Response (`200 OK`)
```json
{
  "data_type": "CLIMATE_MODE_ENHANCED_RISK_CONTEXT",
  "location": { "latitude": 17.9689, "longitude": 79.5941 },
  "effective_as_of_date": "2023-07-15",
  "climate_modes_lagged": {
    "enso_oni_lag1m": 0.80,
    "enso_phase": "EL_NINO",
    "iod_dmi_lag1m": 0.42,
    "iod_phase": "POSITIVE_IOD",
    "mjo_phase_lag1d": 4,
    "mjo_amplitude_lag1d": 1.38,
    "lag_note": "Monthly ONI/DMI lagged 1-2 months; daily MJO lagged 1 day."
  },
  "ml_hazards": {
    "dry_spell_14d": { "version": "3.0.0", "probability": 0.312, "risk_band": "MODERATE" },
    "excess_rain_7d": { "version": "4.0.0-p4-experimental", "probability": 0.088, "risk_band": "MODERATE" },
    "excess_rain_14d": { "version": "2.0.0", "probability": 0.041, "risk_band": "LOW" }
  },
  "caveats": [
    "BoM MJO RMM has a minor method discontinuity on 2014-01-01 (documented in manifest).",
    "Climate indices provide seasonal context; ablation results determine whether they improve short-range skill."
  ]
}
```

---

## 5. `GET /agri/multi-year-sowing-risk`
**Purpose:** Replaces single-year 2025 stage overlap with **14-season (`2010–2023`)** multi-hazard stage frequencies (dry spell, excess rain, heat/VPD stress) and compares candidate Kharif sowing windows (`06-01`, `06-15`, `07-01`, `07-15`).

### Query Parameters
| Name | Type | Required | Constraints / Default |
|---|---|---:|---|
| `district` | `str` | Yes | Verified Telangana district |
| `crop` | `str` | Yes | Supported crop |
| `sowing_mm_dd` | `str` | No | `MM-DD` (if omitted, compares all 4 Kharif windows) |

### Example Response (`200 OK`)
```json
{
  "data_type": "MULTI_YEAR_HISTORICAL_STAGE_HAZARD_CLIMATOLOGY",
  "district": "WARANGAL",
  "crop": "Cotton",
  "years_analyzed": "2010-2023 (14 seasons)",
  "lowest_historical_hazard_window": "06-15",
  "windows": [
    { "sowing_mm_dd": "06-01", "mean_stage_hazard_score": 0.312, "peak_stage_hazard": 0.451 },
    { "sowing_mm_dd": "06-15", "mean_stage_hazard_score": 0.289, "peak_stage_hazard": 0.410 }
  ],
  "disclaimer": "Historical weather-hazard overlap frequency weighted by illustrative stage sensitivity and soil texture; NOT a crop yield-loss forecast."
}
```
