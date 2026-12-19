# SeasonShield — Milestone 2 Final Post-Fix Verification Report

> **Date:** `2026-12-19`
> **Baseline:** Milestone 1 commit `7001eba9c0b01f246794e86199856280477f26f3` · Frozen tag `backend-v1.0.0`
> **Post-Fix Status:** Verified after 1-line `router_m2.py` fix (`include_shap=False` removed). **No further application code changes made. Nothing committed.**

---

## 1. Final Test Counts (Both Environments, Post-Fix)

| Environment | Command | Result | Duration |
|---|---|---|---:|
| `.venv-ml` (`Python 3.12.14`) | `pytest backend\tests -q` | **`114 passed, 0 failed`** | `29.84s` |
| `.venv` (`Python 3.14.7`) | `pytest backend\tests -q` | **`87 passed, 15 skipped, 0 failed`** | `5.29s` |

### Warnings Reported Separately (`.venv-ml`: 2 pre-existing benign warnings)
1. `backend/tests/test_p3_promotion.py::TestP3SelectivePromotionAndRollback::test_rollback_bundle_loads_and_predicts_when_ml_available` — `sklearn` `UserWarning`: `X does not have valid feature names, but LGBMClassifier was fitted with feature names`.
2. `backend/tests/test_p4/test_p4_research.py::TestP4LeakageModelsAndCalibration::test_p4_experimental_artifacts_load_calibrate_and_bound[excess_rain_14d]` — same `sklearn` `LGBMClassifier` feature-name `UserWarning`.

*(The 15 skips in `.venv` are the 13 pre-existing ML skips plus `test_milestone1.py` and `test_milestone2.py` cleanly skipped because v2 packages are installed only in `.venv-ml`.)*

---

## 2. Live TCP Verification (`uvicorn app_v2:app` on `127.0.0.1:8094`, `.venv-ml`)
- **Startup:** `6.3s` · **Shutdown:** `port_closed_after_shutdown: true` · **Total runtime:** `17s` (exit code `0`).
- **Frozen OpenAPI contract:** `GET /openapi.json` → `200`, `info.version: "1.4.0"`, **`exact_18_match: true`**.

### All 10 Milestone 2 Probes — **10/10 PASS**
| # | Probe | HTTP | Key Evidence |
|---:|---|---:|---|
| 1 | `GET /api/v2/weather/monsoon-onset` | `200` | `RAINFALL_HEURISTIC_NOT_OFFICIAL_IMD`, `NORMAL`, `delay_days: -4`, `field_level_calibrated: false` |
| 2 | `POST /api/v2/farms/{id}/season-plan/reassess` (`dry_run: true`) | `200` | `dry_run: true`, `new_version_num: null` |
| 3 | `POST /api/v2/farms/{id}/season-plan/reassess` (`include_ml_signals: true`) | `200` | `version: 1`, **`ml_dry_avail: true`**, **`ml_wet_avail: true`** |
| 4 | `GET /api/v2/farms/{id}/season-plan` | `200` | `version_num: 1`, `tasks_count: 4` |
| 5 | `PATCH /api/v2/farms/{id}/season-plan/tasks/{tid}` | `200` | `current_status: "completed"`, `immutable_task_preserved: true` |
| 6 | `GET /api/v2/farms/{id}/season-plan/history` | `200` | `total: 1` |
| 7 | `POST /api/v2/farms/{id}/optimize` | `200` | `top_action: "shift_sowing_window"`, `top_score: 84.63`, `yield_impact_estimated: false`, `monetary_gain_estimated: false` |
| 8 | `OPTIONS /api/v2/farms/{id}/season-plan/tasks/{tid}` (`PATCH`) | `200` | `patch_allowed: true` |
| 9 | `GET /api/v2/farms/{id}/season-plan` (no token) | `401` | Unauthenticated access blocked |
| 10 | `POST /api/v2/farms/{id}/optimize` (`weight_preset: "invalid"`) | `400` | Invalid preset rejected |

*(Probe harness note: Earlier sweep runs deadlocked on an unread Windows `subprocess.PIPE` stdout buffer in the scratch script itself and timed out on outbound network retries inside the offline sandbox; redirecting uvicorn output to a scratch log file resolved it completely with zero app changes.)*

---

## 3. API Regression Results

### All 7 Milestone 1 Routes — **7/7 PASS (Live TCP)**
`POST /api/v2/auth/register` (`201`), `POST /api/v2/auth/token` (`200`), `GET /api/v2/geo/villages` (`200`), `GET /api/v2/geo/villages/{lgd_code}` (`200`), `POST /api/v2/farms` (`201`), `GET /api/v2/farms` (`200`, `total: 1`), `GET /api/v2/farms/{farm_id}` (`200`).

### All 18 Frozen v1.4.0 Routes — **18/18 Verified (OpenAPI Exact Match + Live TCP)**
- **Live `200` (13):** `/`, `/health`, `/districts`, `/villages`, `/crop-varieties`, `/weather`, `/weather/historical`, `/dry-spells`, `/crop-stages`, `/risk`, `/alerts`, `/recommendations` (deterministic offline fallback with `GEMINI_API_KEY=""`), `/ml/models`.
- **Live parameter validation (5 — external network unavailable in offline sandbox):** `/location` (`422`), `/weather/forecast` (`422`), `/analyze` (`422`), `/ml/predict-risk` (`422`; offline Adilabad inference verified via M2 probe #3 returning `ml_dry_avail: true, ml_wet_avail: true`), `/hybrid-risk` (`400`).

---

## 4. Protected Model SHA-256 Verification

| Artifact | SHA-256 | Match |
|---|---|---|
| `backend/models/ml/dry_spell_14d_model.joblib` (`v3.0.0`) | `9e5523beea862739bb6a863a30adeca1dea530bfd29c057b27362f7d0346888a` | **EXACT** |
| `backend/models/ml/excess_rain_14d_model.joblib` (`v2.0.0`) | `8db664139c74d62614dbb240e809ed8e2cc135b49f1937debabe183b6ca6fa53` | **EXACT** |
| `backend/models/ml/backups/p2_baseline/dry_spell_14d_model.joblib` (`v2.0.0` backup) | `4a91636dbf29b944b6ac0c73ddcad2f5c3112ee3dcbfce92807a50418677c912` | **EXACT** |

---

## 5. Git Status & Diff Summary
- **Tracked modified (2 files, `+121` lines strictly additive):**
  - `backend/app_v2.py` (`+2` lines)
  - `backend/v2/db/models.py` (`+119` lines)
- **Untracked new Milestone 2 files:** `backend/v2/monsoon_onset.py`, `backend/v2/season_planner.py`, `backend/v2/plan_versioning.py`, `backend/v2/decision_optimizer.py`, `backend/v2/schemas_m2.py`, `backend/v2/router_m2.py`, `backend/v2/migrations/versions/0002_milestone2_planning.py`, `backend/tests/test_v2/test_milestone2.py`, `MILESTONE_2_COMPLETION_REPORT.md`, `MILESTONE_2_FINAL_VERIFICATION_REPORT.md`.
- **Intentionally separate untracked doc:** `SEASONSHIELD_ADVANCED_BACKEND_ROADMAP.md`.
- **Minor `git diff --check` note (cosmetic, not modified):** `backend/v2/db/models.py:245: new blank line at EOF.`

---

## 6. Remaining Limitations
1. **External live network checks:** `/location`, `/weather/forecast`, `/analyze`, and live online Open-Meteo/Gemini branches were verified via parameter validation / offline fallback inside the no-network sandbox.
2. **Spatial & ML scope:** NASA POWER covers 12 representative districts (`~50 km`), `field_level_calibrated=false`; `excess_rain_14d v2.0.0` remains low-resolution and explicitly disclosed; zero fabricated yield/₹ estimates.
3. **Verdict:** **READY FOR MILESTONE 2 COMMIT.**
