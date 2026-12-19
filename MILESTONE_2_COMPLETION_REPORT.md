# SeasonShield — Milestone 2 Completion Report

> **Scope:** Milestone 2 of 6 (Delayed Monsoon Onset Detection, Multi-Year Sowing & Crop-Stage Planner, Immutable Plan Versioning with Append-Only Task Events, Transparent Rule-Based Decision Optimizer)
> **Date:** `2026-12-19`
> **Base Commit:** `7001eba9c0b01f246794e86199856280477f26f3` (Milestone 1) · Frozen Baseline: `backend-v1.0.0`
> **Git Status:** Uncommitted (awaiting user approval before commit). Milestone 3 has not been started.

---

## 1. NASA POWER `2010–2025` Data-Quality Verification (Pre-Implementation)
Verified `backend/data/ml/nasa_power_telangana_12districts_2010_2025.csv` before writing any historical algorithm:
- **Rows:** `70,128` (`12` districts × `5,844` exact calendar days `2010-01-01` → `2025-12-31`, incl. leap years `2012, 2016, 2020, 2024`)
- **Duplicates `(district, date)`:** `0`
- **Null values (all columns):** `0`
- **Sentinel values (`<= -900`):** `0`
- **Negative precipitation values:** `0`
- **Missing June–October dates across all 16 Kharif seasons:** `0`
- **Defensive enforcement anyway:** Both `monsoon_onset.py` and `season_planner.py` strictly mask NaN/sentinel/negative rainfall as `NaN` (**never** coerced to `0.0`), skip incomplete windows, and break dry-spell streaks across missing days — verified by unit tests.

---

## 2. Refinements Implemented

### Refinement 1 — Monsoon Onset Detection (`backend/v2/monsoon_onset.py`)
- Explicitly labeled `RAINFALL_HEURISTIC_NOT_OFFICIAL_IMD` (3-day rolling sum `>= 30 mm` AND `>= 2` rainy days `>= 2.5 mm`).
- Distinguishes `first_trigger_date`, `is_false_onset` (`>= 10` valid dry days inside next `14` days), and `sustained_onset_date`.
- `as_of_date`-aware classification: distinguishes `NOT_YET_DETECTED` (before `median + 7d`) from `MODERATELY_DELAYED` (`+7..+14d`) and `SEVERELY_DELAYED` (`>= +15d`) even when no onset has occurred yet.
- Historical backtesting always excludes the target year from its baseline (`excluded_target_year == year`).
- Discloses nearest 12-district NASA POWER reference point and distance (`field_level_calibrated: false`).

### Refinement 2 — Truly Immutable Plan History (`backend/v2/plan_versioning.py` + Alembic `0002`)
- `plan_versions`, `plan_tasks`, and `assessment_snapshots` are **strictly append-only (never updated or deleted)**.
- Added separate append-only **`plan_task_events`** table recording every status transition (`previous_status`, `new_status`, `changed_by_user_id`, `note`, `created_at_utc`). Current task status is derived dynamically without mutating `plan_tasks.initial_status`.
- `dry_run=true` executes **zero** DB writes (verified via SQLite row-count assertions).
- Identical reassessment returns `changed=false` (no duplicate version); meaningful change creates next version with `parent_version_id`, `diff_summary`, and human-readable `change_reasons[]`.

### Refinement 3 — Transparent Decision Optimizer (`backend/v2/decision_optimizer.py`)
- `score_type: "RULE_BASED_DECISION_SUPPORT_SCORE_NOT_PROBABILITY"`.
- Explicit documented weights summing to `1.0` across 4 presets (`balanced`, `drought_focused`, `waterlog_focused`, `heat_focused`) with automated **weight sensitivity analysis** (`rank_stable_across_presets`, `top_action_by_preset`).
- Deterministic scoring and alphabetical tie-breaking (`(-score, action_id)`).
- Comparable-year intersection hazard deltas for sowing-shift options.
- `yield_impact_estimated: false`, `monetary_gain_estimated: false`, `wet_model_low_resolution: true` (discloses P2 `excess_rain_14d v2.0.0` 4-tree model limitation).

### Refinement 4 — Data Quality & Provenance (`backend/v2/season_planner.py`)
- Uses exact comparable-year intersection across all candidate sowing dates (`comparable_years_count` identical for every candidate).
- Heat stress uses `Tmax >= 36.0 °C` consistently across 2010–2025 (VPD explicitly excluded for cross-year consistency).
- `UNKNOWN_URBAN_MASKED` (`HYDERABAD`) and `UNAVAILABLE_NOT_SAMPLED` districts receive neutral `1.0` soil drainage modifiers.
- Optional live 7d Open-Meteo forecast overlay stays opt-in (`include_live_forecast=false`) with graceful offline fallback.

---

## 3. Files Added & Modified

### Modified (strictly additive — zero contract changes)
- `backend/v2/db/models.py` (`+119` lines) — appended `AssessmentSnapshot`, `PlanVersion`, `PlanTask`, `PlanTaskEvent` (`User`, `VillageLGD`, `Farm` untouched).
- `backend/app_v2.py` (`+2` lines) — mounted `router_m2` onto `v2_api` (`backend/main.py` **100% untouched**).

### Added
- `backend/v2/migrations/versions/0002_milestone2_planning.py` (reversible; preserves M1 data)
- `backend/v2/monsoon_onset.py`
- `backend/v2/season_planner.py`
- `backend/v2/plan_versioning.py`
- `backend/v2/decision_optimizer.py`
- `backend/v2/schemas_m2.py`
- `backend/v2/router_m2.py` (6 additive routes; M1 `router.py` **100% untouched**)
- `backend/tests/test_v2/test_milestone2.py` (6 comprehensive test functions)

### Uninstalled / Untouched
- **New Python dependencies installed:** **None**
- **Untouched:** `backend/main.py`, `backend/services/*`, `backend/data/*`, `backend/models/ml/*`, `backend/ml/*`, M1 `router.py`/`schemas.py`/`auth.py`/`config.py`/`etl/*`, existing tests, `frontend/*`.

---

## 4. Defect Caught & Fixed During Live TCP Verification
- During the first live TCP run, `router_m2.py` passed `include_shap=False` to frozen `services.ml_service.predict_weather_risk()`, which does not accept that parameter, causing `ml_dry_avail=false, ml_wet_avail=false`.
- **Fix:** Removed the invalid `include_shap=False` kwarg (1-line fix in `backend/v2/router_m2.py`).
- **Re-verification:** Second live TCP run returned **`ml_dry_avail: true, ml_wet_avail: true`**.

---

## 5. Verification Results

### Alembic Migration & Dev DB
- Dev DB (`backend/data/v2/seasonshield_v2.db`) upgraded cleanly `0001 → 0002`.
- Tables present: `alembic_version`, `assessment_snapshots`, `farms`, `plan_task_events`, `plan_tasks`, `plan_versions`, `users`, `villages_lgd`.
- Existing `villages_lgd` count preserved: **`10,455`**.
- Round-trip pytest `0001 → 0002 → 0001 → 0002` preserved existing M1 `users` rows.

### Automated Tests
| Suite | Result |
|---|---|
| `backend/tests/test_v2/test_milestone2.py` (`.venv-ml`, post-fix) | **`6 passed in 12.90s`** |
| Full `.venv-ml` suite (`backend/tests`) | **`114 passed, 2 benign warnings in 31.71s`** (pre-1-line-fix full run; M2 targeted suite re-run post-fix) |
| Full `.venv` suite (`backend/tests`, Python 3.14.7) | **`87 passed, 15 skipped, 0 failed in 5.47s`** (M1 & M2 tests cleanly skip since v2 deps live only in `.venv-ml`) |

### Live TCP Verification (`uvicorn app_v2:app` on `127.0.0.1:8096`, `.venv-ml`)
| Probe | Status | Key Result |
|---|---:|---|
| `GET /health` | `200` | Ready in `6.2s` |
| `GET /openapi.json` | `200` | `version: "1.4.0"`, exact `18` frozen v1 paths |
| `GET /api/v2/weather/monsoon-onset` | `200` | `RAINFALL_HEURISTIC_NOT_OFFICIAL_IMD`, `NORMAL`, `2025-06-10`, `delay_days: -4`, `excluded_target_year: 2025`, `field_level_calibrated: false` |
| `POST /api/v2/farms/{id}/season-plan/reassess` (`dry_run: true`) | `200` | `dry_run: true`, `changed: true`, `new_version_num: null` |
| `POST /api/v2/farms/{id}/season-plan/reassess` (`include_ml_signals: true`) | `200` | `version: 1`, `INITIAL_PLAN`, **`ml_dry_avail: true`**, **`ml_wet_avail: true`** |
| `GET /api/v2/farms/{id}/season-plan` | `200` | `version_num: 1`, `tasks_count: 4` |
| `PATCH /api/v2/farms/{id}/season-plan/tasks/{tid}` | `200` | `current_status: "completed"`, `immutable_task_preserved: true` |
| `GET /api/v2/farms/{id}/season-plan/history` | `200` | `total: 1` |
| `POST /api/v2/farms/{id}/optimize` | `200` | `RULE_BASED_DECISION_SUPPORT_SCORE_NOT_PROBABILITY`, `top_action: "shift_sowing_window"`, `top_score: 84.63`, `yield_impact_estimated: false`, `monetary_gain_estimated: false`, 4 presets checked |
| `OPTIONS /api/v2/farms/{id}/season-plan/tasks/{tid}` (`PATCH`) | `200` | `patch_allowed: true` |
| Shutdown | — | `port_closed_after_shutdown: true`, scratch DB deleted |

---

## 6. Protected Model SHA-256 Hashes (Unchanged)

| Artifact | SHA-256 | Match |
|---|---|---|
| `backend/models/ml/dry_spell_14d_model.joblib` (`v3.0.0`) | `9e5523beea862739bb6a863a30adeca1dea530bfd29c057b27362f7d0346888a` | **EXACT** |
| `backend/models/ml/excess_rain_14d_model.joblib` (`v2.0.0`) | `8db664139c74d62614dbb240e809ed8e2cc135b49f1937debabe183b6ca6fa53` | **EXACT** |
| `backend/models/ml/backups/p2_baseline/dry_spell_14d_model.joblib` (`v2.0.0` backup) | `4a91636dbf29b944b6ac0c73ddcad2f5c3112ee3dcbfce92807a50418677c912` | **EXACT** |

---

## 7. Known Limitations
1. **12-district NASA POWER coverage:** Historical multi-year weather spans 12 representative points (`~50 km`), not 33 districts or 10,455 villages; farms in other districts use the nearest reference point with distance disclosed.
2. **Heuristic onset:** Rainfall-based rule, not official IMD synoptic declaration.
3. **Soil proxy coverage:** 11/33 districts have a 250 m P3 rural proxy; Hyderabad (`UNKNOWN_URBAN_MASKED`) and 21 unsampled districts use neutral `1.0` modifiers.
4. **No yield/economic ground truth:** Optimizer emits rule-based decision-support scores (`0–100`) only — zero yield-loss % or ₹ profit claims.
5. **No `excess_rain_14d` upgrade:** P2 `v2.0.0` remains untouched and explicitly flagged low-resolution.
