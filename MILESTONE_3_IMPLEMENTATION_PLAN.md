# SeasonShield Backend v2 — Milestone 3 Implementation Plan

> **Milestone:** Milestone 3 of 6 — Scenario Simulator & Transparent Cost-Benefit Engine
> **Mode:** **PLANNING & AUDIT ONLY** — zero application code modified, zero packages installed, zero models trained, nothing committed.
> **Approved Baselines:** `backend-v1.0.0` (`17d9548`) · Milestone 1 (`7001eba`) · Milestone 2 (`e8961f5`)
> **Date:** `2026-12-19`

---

## 1. Pre-Plan Audit: Assets, Gaps, Risks & Limitations

### 1.1 Existing Assets Reusable Read-Only
- **Historical Weather (`2010–2025`, 16 full Kharif seasons):** `backend/data/ml/nasa_power_telangana_12districts_2010_2025.csv` (`70,128` rows, `0` nulls, `0` sentinels, `0` missing June–Oct dates — verified in M2).
- **Verified Crop Varieties:** `backend/services/crop_varieties.py` (`14` PJTSAU/ICRISAT varieties across `Rice`, `Cotton`, `Maize`, `Groundnut`, `Red gram`; Cotton durations remain honestly `null`).
- **M1 Village & Farm Entities:** `villages_lgd` (`10,455` polygons, `33` districts), `farms`, JWT auth + owner isolation (`backend/v2/auth.py`, `backend/v2/village_intelligence.py`).
- **M2 Planning Core:**
  - `backend/v2/monsoon_onset.py` (`RAINFALL_HEURISTIC_NOT_OFFICIAL_IMD`, leave-target-year-out baseline, missing-value guards)
  - `backend/v2/season_planner.py` (`STAGE_PROFILES`, `compute_soil_drainage_profile()`, strict comparable-year intersection, `_evaluate_stage_window()`)
  - `backend/v2/decision_optimizer.py` (`RULE_BASED_DECISION_SUPPORT_SCORE_NOT_PROBABILITY`, explicit weight presets & sensitivity checks)
- **Existing v1 Bootstrap (for contrast only — NOT reused for math):** `backend/services/risk_engine.py` uses single-year 2025 overlapping windows (`500` draws) and flat placeholder `CROP_PROFILES` revenue/cost constants.

### 1.2 Missing Datasets & Honest Limitations (Must Disclose in Every Response)
| Gap | Observed Evidence | Impact & Guardrail |
|---|---|---|
| **No multi-year mandi prices or MSP tables** | `telangana_market_prices.csv` is a **single-day Agmarknet snapshot (`18/12/2026` only, `460` rows)** with XML-escaped headers (`Min_x0020_Price`, `Max_x0020_Price`, `Modal_x0020_Price`). | Cost-benefit **must** be user-parameterized (`USER_CONFIGURED_SCENARIO_ESTIMATE`). Never auto-populate stale snapshot prices as forecasted harvest prices. |
| **No district/plot crop yield ground truth** | Zero yield CSVs in repository. | Never compute simulated yield loss %, yield gains, or predicted ₹ profits from rainfall anomalies. Yield scenarios (`low / base / high`) are **strictly user-supplied**. |
| **No cultivation cost time-series** | No CACP/DES Telangana labor, seed, fertilizer, pesticide, diesel, or electricity tariff datasets. | All cost items (`seed`, `fertilizer`, `pesticide`, `labor`, `land_prep`, `irrigation_per_event`) are user inputs. |
| **12-district NASA POWER resolution** | `~50 km` grid across 12 representative points (not 33 districts / 10,455 villages). | Always disclose `nearest_reference_district`, `reference_distance_km`, and `field_level_calibrated: false`. |
| **Soil proxy limits** | 11/33 districts have P3 rural SoilGrids v2 proxy; Hyderabad is `UNKNOWN_URBAN_MASKED`; 21/33 districts `UNAVAILABLE_NOT_SAMPLED`. | Neutral `1.0` drainage modifiers when unavailable/masked. |
| **No groundwater/borewell yield data** | `gwl_manual_quarterly_*.csv` is header-only (`0` rows). | Irrigation strategies model **event capacity & cost sensitivity**, never guaranteed water-table supply. |
| **P2 `excess_rain_14d v2.0.0` low resolution** | 4-tree ExtraTrees model remains frozen. | Scenario simulator does NOT claim calibrated extreme-rain ML probabilities; uses transparent historical frequencies + deterministic perturbations. |

### 1.3 Key Architectural Risks
1. **Conflating simulations with forecasts:** Mitigate via mandatory top-level `data_type` enum (`HISTORICAL_ANALOG_SIMULATION_2010_2025` vs `PERTURBED_WHAT_IF_SCENARIO_NOT_FORECAST` vs `USER_CONFIGURED_COST_BENEFIT_ESTIMATE`).
2. **Incomparable windows across variants:** Mitigate by enforcing **strict comparable-year intersection** across all compared sowing dates, varieties, and scenarios (reusing M2's invariant).
3. **Unrealistic perturbation bounds / silent clamping:** Reject out-of-range inputs with `422` instead of silently clamping (e.g., `rainfall_scale_pct` in `[20, 200]`, `onset_delay_days` in `[-14, 45]`, `heat_delta_c` in `[-2.0, 6.0]`, reject `NaN`/`Inf`/negative costs).
4. **Non-deterministic outputs:** Avoid random Monte Carlo noise for core comparisons; historical analogue mode evaluates all **16 independent real seasons (`2010–2025`)** exhaustively, and any optional seeded bootstrap summary uses an explicit caller/default integer `seed` (e.g., `seed=42`).
5. **M3 scope creep into M4/M6:** Keep M3 strictly stateless/on-demand (no scheduler, no alerts, no notifications, no shared-water telemetry).

---

## 2. Detailed Milestone 3 Design

### 2.1 Multi-Year Historical Weather Analogue Engine (`backend/v2/scenario_simulator.py`)
- Evaluates up to **16 independent real Kharif seasons (`2010–2025`)** from NASA POWER (filtered to valid complete years, never coercing missing/NaN/sentinel values to `0.0`).
- Computes per-season descriptors for the farm's nearest reference district:
  - Heuristic monsoon onset date & `delay_days` (reusing M2 `detect_onset_for_series` + leave-year-out median).
  - Total Jun–Oct rainfall (mm), rainy days (`>= 2.5 mm`), max dry-spell streak, heavy-rain days (`>= 64.5 mm`), hot days (`Tmax >= 36.0°C`).
  - Automatic analogue grouping tags: `EARLY_ONSET`, `NORMAL_ONSET`, `DELAYED_ONSET`, `DRY_SEASON` (bottom quartile Jun–Oct rain), `EXCESS_RAIN_SEASON` (top quartile Jun–Oct rain), `HOT_SEASON` (top quartile hot days).
- Supports selecting `analog_years[]` explicitly OR matching by `analog_regime` (`all`, `normal_monsoon`, `delayed_monsoon`, `dry_years`, `wet_years`, `heat_years`).
- Reports **exact per-year exposure** plus distribution summary (`min`, `p25`, `median`, `p75`, `max`, `iqr`) — zero black-box smoothing!

### 2.2 What-If Scenario Simulator (`backend/v2/scenario_simulator.py`)
Four built-in transparent **named presets** + custom perturbation support:
| Scenario Preset | Rainfall Scale | Onset / Sowing Shift | Heat Δ (`°C`) | Dry-Spell Injection | Heavy-Rain Spike |
|---|---:|---:|---:|---|---|
| `normal_monsoon` | `100%` | `0d` | `0.0` | None | None |
| `delayed_monsoon` | `90%` | `+14d` | `+0.5` | Optional | None |
| `dry_spell_stress` | `70%` | `0d` | `+1.5` | `14d` zero-rain block at peak critical stage (configurable DAS) | None |
| `excess_rainfall_stress` | `135%` | `0d` | `0.0` | None | `+80 mm` event on 2 peak-monsoon days (configurable DAS) |
| `custom` | `20–200%` | `-14..+45d` | `-2.0..+6.0` | `0–21d` optional | `0–200 mm` optional |

- Applies perturbations deterministically to **selected analogue year(s)** (default: all valid years in `analog_years`, or median-rainfall baseline year if single-year trace requested), **explicitly preserving `NaN` missing values** (`NaN * scale = NaN`, never `0.0`).
- **Strictly labeled:** `data_type: "PERTURBED_WHAT_IF_SCENARIO_NOT_FORECAST"` and `is_physical_climate_model: false`.
- **Note on onset shift:** Shifting sowing/onset forward changes calendar dates of critical stages cleanly across the observed daily series (same comparable-year validity check as M2!).

### 2.3 Side-by-Side Option Comparisons (Sowing Dates, Varieties & Irrigation Strategies)
New additive comparison orchestrator inside `backend/v2/scenario_simulator.py`:
- **Sowing dates:** Compare farm's planned date vs up to 6 candidate dates over the **exact same comparable years & scenario**.
- **Crop varieties:** Pull verified PJTSAU/ICRISAT varieties from `services/crop_varieties.py`.
  - When `duration_days_min`/`duration_days_max` are verified (Rice, Maize, Groundnut, Red gram), scale critical-stage `DAS` proportionally **and label clearly** `duration_scaling_assumption: "PROPORTIONAL_FROM_VERIFIED_MIN_MAX_RANGE"`!
  - For **Cotton** (durations honestly `null`), **do NOT fabricate durations** — report `variety_duration_available: false` and evaluate default `STAGE_PROFILES` only.
- **Irrigation strategies (rule-based stress-buffering profiles, NOT water-table guarantees):**
  - `rainfed_only` (`0` supplemental events)
  - `life_saving_1` (`1` event reserved for peak flowering/bolling/tasseling/pod stage dry spell)
  - `critical_stage_2` (`2` events across two highest `drought_w` stages)
  - `full_backup_4` (`4` events across all critical stages; flagged `CAPACITY_UNVERIFIED` unless user declares reliable water source)
  - Transparently reports **how many historical dry-spell stage exposures would have a planned buffer event** (`dry_events_covered / total_dry_events`), **never** claiming guaranteed yield preservation!

### 2.4 Farmer-Input Cost-Benefit Estimation Engine (`backend/v2/cost_benefit_engine.py`)
Pure, deterministic, transparent arithmetic with zero fabricated prices or yields:
- **Required user inputs (all validated finite, `>= 0`, no NaN/Inf):**
  - `acreage` (defaults to farm's stored `acreage`, overrideable `> 0, <= 10000`)
  - `inputs_inr_per_acre`: `{seed, fertilizer, pesticide, labor, land_prep, other=0}`
  - `irrigation_cost_per_event_inr`: `>= 0`
  - `planned_irrigation_events`: `0..20`
  - `price_per_quintal_inr`: `> 0` + required explicit `price_source` enum (`"user_entered" | "msp_user_entered" | "mandi_reference_user_entered"`)
  - `yield_range_qtl_per_acre`: `{low, base, high}` (`0 <= low <= base <= high`) — **strictly user-supplied**
  - Optional `mitigation_actions_inr[]`: `{name, extra_cost_per_acre}` for incremental cost comparison
- **Exact outputs (per acre AND total farm):**
  - `total_cost_per_acre_inr`, `total_cost_farm_inr`
  - `gross_revenue_range_inr`: `{low, base, high}` (`yield * price`)
  - `net_margin_range_inr`: `{low, base, high}` (`revenue - total_cost`)
  - `breakeven_yield_qtl_per_acre` (`total_cost / price`)
  - `breakeven_price_per_quintal_inr` (`total_cost / base_yield`, `null` with explanation if `base_yield == 0`)
  - **Irrigation strategy cost table:** incremental cost delta for `0, 1, 2, 4` supplemental irrigations + required extra quintals to break even on those events (`extra_cost / price`) — honest economic sensitivity instead of fake profit!
  - **Price sensitivity matrix:** `-20%, -10%, 0%, +10%, +20%` around user-entered price.
  - **Disclaimers & labeling:** `data_type: "USER_CONFIGURED_COST_BENEFIT_ESTIMATE"`, `yield_forecasted: false`, `price_forecasted: false`, `guaranteed_return: false`.
  - **Optional stale reference lookup (`GET /api/v2/economics/market-snapshot-info`):** Honestly reports `telangana_market_prices.csv` metadata (`arrival_date: "2026-12-18"`, `row_count: 460`, `stale_single_day_snapshot: true`, `warning: "Single-day snapshot only; NOT suitable as a harvest price forecast"`). **Never** silently injects snapshot prices into calculations!

### 2.5 Hazard Exposure Comparison & Decision Scoring
- Reuses M2 `decision_optimizer.py` (`WEIGHT_PRESETS`: `balanced`, `drought_focused`, `waterlog_focused`, `heat_focused`) to score simulated alternatives with:
  - `score_type: "RULE_BASED_DECISION_SUPPORT_SCORE_NOT_PROBABILITY"`
  - Exact `delta_vs_baseline` for dry-spell, excess-rain, heat-stress, and composite hazard indices across **identical comparable years**.
  - Deterministic tie-breaking (`(-score, option_id)`).

### 2.6 Explainability & Uncertainty Reporting
Every simulation & cost-benefit response includes:
- `assumptions[]` (every formula/threshold/scaling rule used)
- `limitations[]` (12-district NASA POWER `~50 km`, missing yield/price/groundwater data, P2 `excess_rain_14d` note)
- `uncertainty_summary`:
  - Inter-annual spread (`p25–p75` IQR, `min–max` across analogue years)
  - Number of excluded stage-year windows due to missing data (never `0`-filled)
  - `confidence_label` (`HIGH` / `MODERATE` / `LOW` based on analogue count `>= 10 / 5–9 / < 5` & soil proxy availability)
- `spatial_provenance` (`field_level_calibrated: false`, `nearest_reference_district`, `reference_distance_km`)
- `reproducibility`: `{seed, comparable_years[], perturbation_spec, engine_version: "v2.m3"}`

---

## 3. Proposed File Structure (Strictly Additive)

```text
backend/
├── app_v2.py                              # +2 lines: import & include router_m3 (main.py UNTOUCHED)
├── v2/
│   ├── scenario_simulator.py              # NEW — analogue engine, what-if perturbations, sowing/variety/irrigation compare
│   ├── cost_benefit_engine.py             # NEW — transparent user-parameterized budget, breakeven & sensitivity math
│   ├── schemas_m3.py                      # NEW — Pydantic v2 schemas & strict finite/bounds validators
│   ├── router_m3.py                       # NEW — additive Milestone 3 routes under /api/v2/*
│   └── tests/ (existing test root below)
└── tests/
    └── test_v2/
        └── test_milestone3.py             # NEW — isolated unit, API, edge-case, determinism, IDOR & regression tests
```

*(Zero changes to `backend/main.py`, `backend/services/*`, datasets, ML models, M1 `router.py`/`schemas.py`/`auth.py`/`config.py`/`etl/*`, M2 `router_m2.py`/`schemas_m2.py`/`monsoon_onset.py`/`season_planner.py`/`plan_versioning.py`/`decision_optimizer.py`, `backend/v2/db/models.py`, or Alembic migrations!)*

---

## 4. Database Changes
**Decision: NO database changes or Alembic migration required for Milestone 3.**
- Scenario simulations and cost-benefit estimates are pure, deterministic, stateless computations reusing existing M1 `farms` / `villages_lgd` tables and read-only datasets.
- Avoiding unnecessary saved-scenario tables keeps M3 simple, fast, reversible, and strictly scoped. *(If the user later wants persistent "saved what-if scenarios", that can be added as a small optional follow-up migration or inside Milestone 4.)*

---

## 5. Proposed Additive API Contracts (Mounted on `v2_api` Under `/api/v2/*`)

| Method & Route | Auth | Request Inputs & Validation | Response Highlights |
|---|---|---|---|
| `GET /api/v2/farms/{farm_id}/scenarios/analogs` | Required (owner) | `analog_regime=all\|normal_monsoon\|delayed_monsoon\|dry_years\|wet_years\|heat_years`, `baseline_start=2010`, `baseline_end=2025` | `data_type: "HISTORICAL_ANALOG_SIMULATION_2010_2025"`, `matched_years[]`, per-year monsoon stats & onset dates, distribution `min/p25/median/p75/max`, `spatial_provenance` |
| `POST /api/v2/farms/{farm_id}/scenarios/simulate` | Required (owner) | `{scenario_preset: "normal_monsoon"\|"delayed_monsoon"\|"dry_spell_stress"\|"excess_rainfall_stress"\|"custom", custom_perturbation?, analog_years[]?, candidate_sowing_dates[]?, compare_varieties=false, irrigation_strategies[]?, weight_preset="balanced", seed=42, dry_run=true}` | `data_type`, `baseline_summary`, `scenario_summary`, `comparisons[]` (sowing, variety, irrigation deltas), `uncertainty_summary`, `assumptions[]`, `limitations[]`, `reproducibility`, `spatial_provenance` |
| `POST /api/v2/farms/{farm_id}/cost-benefit` | Required (owner) | `{acreage?, inputs_inr_per_acre, irrigation_cost_per_event_inr, planned_irrigation_events (0..20), price_per_quintal_inr (>0), price_source, yield_range_qtl_per_acre: {low,base,high}, mitigation_actions_inr[]?}` | `data_type: "USER_CONFIGURED_COST_BENEFIT_ESTIMATE"`, `total_cost`, `revenue_range`, `net_margin_range`, `breakeven_yield`, `breakeven_price`, `irrigation_cost_comparison[]`, `price_sensitivity_matrix[]`, `yield_forecasted: false`, `price_forecasted: false`, `guaranteed_return: false`, `assumptions[]`, `limitations[]` |
| `GET /api/v2/economics/market-snapshot-info` | Optional | `commodity?` (optional filter) | Metadata-only summary of `telangana_market_prices.csv` (`arrival_date: "2026-12-18"`, `stale_single_day_snapshot: true`, `available_commodities[]`, explicit disclaimer — never harvest forecasts) |

**Dry-run strategy:** Simulations and cost-benefit calls are inherently stateless (`dry_run=true` supported and echoed explicitly for contract consistency; zero DB mutations occur).
**Standard HTTP errors:** `400` bad crop/date/perturbation combo, `401` unauth, `403` IDOR non-owner, `404` unknown farm, `422` out-of-bounds/NaN/Inf/negative inputs, `503` missing dataset.

---

## 6. Dependency Map

```text
app_v2.py (+2 lines)
  └── router_m3.py (schemas_m3.py)
        ├── [M1 reuse] auth.py (get_current_user), db/session.py (get_db), db/models.py (Farm, VillageLGD), village_intelligence.py (build_spatial_provenance)
        ├── [M2 reuse] monsoon_onset.py (load_nasa_power_dataset, resolve_nearest_reference_district, detect_onset_for_series)
        ├── [M2 reuse] season_planner.py (STAGE_PROFILES, compute_soil_drainage_profile, _evaluate_stage_window, _years_valid_for_sowing)
        ├── [M2 reuse] decision_optimizer.py (WEIGHT_PRESETS, _weighted_score, SCORE_TYPE)
        ├── [v1 read-only] services/crop_varieties.py (verified PJTSAU/ICRISAT varieties)
        └── [NEW] scenario_simulator.py + cost_benefit_engine.py
```

**New Python dependencies required:** **None** (`numpy`, `pandas`, `fastapi`, `pydantic`, `sqlalchemy` already installed in `.venv-ml`).

---

## 7. Test Matrix (`backend/tests/test_v2/test_milestone3.py`)

| Category | Test Cases |
|---|---|
| **Analogue Engine** | All 6 regimes return deterministic year sets from `2010–2025`; distribution stats satisfy `min <= p25 <= median <= p75 <= max`; empty/impossible year range → `400`. |
| **Missing Data Integrity** | Synthetic `NaN`/negative precip rows preserved as `NaN` after perturbation (`NaN * 1.35` stays `NaN`, never `0.0`); incomplete windows excluded and counted in `excluded_stage_year_obs`. |
| **What-If Presets & Bounds** | All 4 presets + `custom`; dry-spell injection increases/preserves dry frequency; excess-rain spike increases/preserves wet frequency; out-of-range bounds (`scale=10`, `scale=500`, `heat=20`, `delay=90`, `NaN`) → `422`. |
| **Comparisons** | Comparable-year count strictly identical across sowing candidates & scenarios; verified Rice variety duration scales proportionally with explicit assumption label; **Cotton** (`null` duration) does NOT fabricate duration; irrigation buffer counts never exceed total dry events. |
| **Cost-Benefit Math** | Exact hand-verified break-even yield, break-even price, net margin range, irrigation delta table, price sensitivity matrix; `base_yield=0` returns `breakeven_price: null` (no `ZeroDivisionError`); negative/NaN/Inf costs or `low > base` or missing `price_source` → `422`; flags `yield_forecasted=false`, `price_forecasted=false`, `guaranteed_return=false`. |
| **Determinism & Provenance** | Repeated calls with identical inputs return byte-for-byte identical JSON; `field_level_calibrated=false` and explicit `data_type` on every response. |
| **Market Snapshot Metadata** | `GET /api/v2/economics/market-snapshot-info` reports `stale_single_day_snapshot: true`, `arrival_date: "2026-12-18"`. |
| **Auth & IDOR** | Unauth calls → `401`; User B accessing User A's farm analogues/simulate/cost-benefit → `403`. |
| **Non-Regression & Hashes** | All `18` v1 routes (`v1.4.0`), `7` M1 routes, and `6` M2 routes untouched; all 3 protected model SHA-256 hashes unchanged; full `.venv-ml` & `.venv` suites green; live TCP probe verifying all 4 new M3 routes. |

---

## 8. Implementation Order & Estimated Time

| Step | Task | Est. Effort |
|---:|---|---:|
| 1 | Implement `scenario_simulator.py` (analogue classifier, perturbations, sowing/variety/irrigation compare, uncertainty) | `0.75–1.0 day` |
| 2 | Implement `cost_benefit_engine.py` + stale market snapshot metadata reader | `0.5 day` |
| 3 | Implement `schemas_m3.py`, `router_m3.py`, and 2-line include in `app_v2.py` | `0.5 day` |
| 4 | Implement `test_milestone3.py`, run full `.venv-ml` + `.venv` suites, live TCP probe, hash checks, and write `MILESTONE_3_COMPLETION_REPORT.md` | `0.5–0.75 day` |
| **Total** | **Milestone 3 complete & verified** | **`~2.25–2.75 dev days`** *(matches roadmap `2–3 days`)* |

---

## 9. Acceptance Gate Before Future Commit
1. All 4 new `/api/v2/*` endpoints implemented and verified via pytest + live TCP.
2. Zero fabricated yields, prices, profits, or field-level accuracy claims.
3. Missing values never coerced to zero; identical comparable-year sets across comparisons.
4. Zero DB schema changes (unless separately requested), zero new dependencies, zero edits to `backend/main.py`, M1/M2 routers, services, datasets, or ML models.
5. Full `.venv-ml` & `.venv` suites green; all 3 protected model SHA-256 hashes unchanged.

*Ready for user review and explicit approval before starting Milestone 3 implementation.*
