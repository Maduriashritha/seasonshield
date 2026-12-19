# SeasonShield — Milestone 3 Completion Report

> **Scope:** Milestone 3 of 6 (Multi-Year Historical Analogue Engine, What-If Scenario Simulator, Side-by-Side Sowing/Variety/Irrigation Comparisons, User-Parameterized Cost-Benefit Engine, Stale Market Snapshot Metadata)
> **Date:** `2026-12-19`
> **Approved Baselines:** `backend-v1.0.0` (`17d9548`) · Milestone 1 (`7001eba`) · Milestone 2 (`e8961f5`)
> **Git Status:** Uncommitted (awaiting user approval). Milestone 4 has not been started.

---

## 1. Delivered Capabilities

1. **Multi-Year Historical Analogue Engine (`backend/v2/scenario_simulator.py`)**
   - Exhaustively evaluates all `16` independent Kharif seasons (`2010–2025`) from NASA POWER (read-only reuse of M2 loader).
   - Supports 6 regimes: `all`, `normal_monsoon`, `delayed_monsoon`, `dry_years`, `wet_years`, `heat_years`.
   - Leave-target-year-out onset delay via M2 heuristic onset detector (NOT official IMD).
   - Exact per-year descriptors + distribution summaries (`min`, `p25`, `median`, `p75`, `max`, `iqr`).

2. **Deterministic What-If Scenario Simulator (`backend/v2/scenario_simulator.py`)**
   - 4 built-in presets (`normal_monsoon`, `delayed_monsoon`, `dry_spell_stress`, `excess_rainfall_stress`) + bounded `custom` perturbation.
   - Perturbations strictly preserve `NaN` missing values (`NaN` is never coerced to `0.0`, even during dry-spell injection or heavy-rain spikes).
   - Explicitly labeled `PERTURBED_WHAT_IF_SCENARIO_NOT_FORECAST` (`is_physical_climate_model: false`, `is_forecast: false`).

3. **Option Comparisons Over Identical Comparable Years**
   - **Sowing dates:** Strict comparable-year intersection across planned + candidate dates (`comparable_years_count` identical across every option).
   - **Crop varieties:** Proportional critical-stage scaling only when verified PJTSAU/ICRISAT min/max durations exist (`Rice`, `Maize`, `Groundnut`, `Red gram`). **Cotton** durations remain honestly `null` (`variety_duration_available: false`, `DURATION_UNVERIFIED_DEFAULT_STAGE_PROFILE_USED`).
   - **Irrigation strategies:** `rainfed_only`, `life_saving_1`, `critical_stage_2`, `full_backup_4` — reports dry-spell stage events aligned with reserved supplemental events without claiming groundwater supply or yield preservation.
   - **Decision scoring:** Reuses M2 `WEIGHT_PRESETS` (`RULE_BASED_DECISION_SUPPORT_SCORE_NOT_PROBABILITY`), deterministic tie-breaking (`(-score, option_id)`).

4. **User-Parameterized Cost-Benefit Engine (`backend/v2/cost_benefit_engine.py`)**
   - Strictly user-supplied costs (`seed`, `fertilizer`, `pesticide`, `labor`, `land_prep`, `other`, `irrigation_cost_per_event_inr`), `yield_range_qtl_per_acre` (`low <= base <= high`), and `price_per_quintal_inr` + required `price_source`.
   - Computes per-acre & total-farm cost, gross revenue range, net margin range, break-even yield, break-even price (`null` when `base_yield == 0`), irrigation event cost deltas (`0, 1, 2, 4` events), and `±20%` price sensitivity matrix.
   - Explicit flags: `yield_forecasted: false`, `price_forecasted: false`, `guaranteed_return: false`.

5. **Stale Market Snapshot Metadata Reader (`GET /api/v2/economics/market-snapshot-info`)**
   - Read-only inspection of `telangana_market_prices.csv` (`arrival_dates: ["18/12/2026"]`, `row_count: 460`, `stale_single_day_snapshot: true`, `suitable_for_harvest_price_forecast: false`). Never auto-injected into budgets.

---

## 2. Files Added & Modified

### Modified (strictly additive — zero contract changes)
- `backend/app_v2.py` (`+2` lines) — imports and includes `router_m3` on `v2_api`.

### Added
- `backend/v2/scenario_simulator.py`
- `backend/v2/cost_benefit_engine.py`
- `backend/v2/schemas_m3.py`
- `backend/v2/router_m3.py` (4 routes: `GET /farms/{farm_id}/scenarios/analogs`, `POST /farms/{farm_id}/scenarios/simulate`, `POST /farms/{farm_id}/cost-benefit`, `GET /economics/market-snapshot-info`)
- `backend/tests/test_v2/test_milestone3.py` (6 comprehensive acceptance test functions)
- `MILESTONE_3_COMPLETION_REPORT.md`
- `MILESTONE_3_FINAL_VERIFICATION_REPORT.md`

### Uninstalled / Untouched
- **New Python dependencies:** **None**
- **Database migrations:** **None** (zero schema changes)
- **Untouched:** `backend/main.py`, `backend/services/*`, datasets, ML models, M1 `router.py`/`schemas.py`/`auth.py`/`config.py`/`etl/*`, M2 `router_m2.py`/`schemas_m2.py`/`monsoon_onset.py`/`season_planner.py`/`plan_versioning.py`/`decision_optimizer.py`, `backend/v2/db/models.py`, pre-existing tests, `frontend/*`.

---

## 3. Verification Summary
See full details in `MILESTONE_3_FINAL_VERIFICATION_REPORT.md`:
- Targeted M3 tests (`.venv-ml`): **`6 passed in 13.59s`**
- Full `.venv-ml` suite: **`120 passed, 2 benign warnings in 40.78s`**
- Full `.venv` suite: **`87 passed, 16 skipped in 5.43s`**
- Live TCP probe (`127.0.0.1:8093`): **All 4 new M3 routes + v1 OpenAPI (`1.4.0`, 18 paths) + M2 smoke + M3 `401` guard PASS; `port_closed_after_shutdown: true`**
- Protected model SHA-256 hashes: **All 3 EXACT match**

---

## 4. Known Limitations
1. NASA POWER spans 12 representative districts (`~50 km` grid), not 33 districts or 10,455 villages (`field_level_calibrated: false`).
2. `telangana_market_prices.csv` is a single-day snapshot (`18/12/2026`); no multi-year mandi prices, MSP tables, CACP cost curves, or district yield ground truth exist.
3. Cotton hybrid durations remain honestly `null` (default stage profile used, never fabricated).
4. Groundwater levels remain unavailable (`gwl_manual_quarterly_*.csv` is empty); irrigation strategies model reserved buffer alignment and event cost only.
5. Perturbed what-if scenarios are deterministic stress tests, NOT physical climate simulations or forecasts.
