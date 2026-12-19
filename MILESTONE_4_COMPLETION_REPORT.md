# SeasonShield — Milestone 4 Completion Report (Option A)

> **Scope:** Milestone 4 of 6 — Automation, Periodic Reassessment, Multi-Hazard Alert Engine & In-App Notification Inbox
> **Architecture Mode:** **OPTION A — Zero new Python dependencies.** Pure synchronous CLI/cron runner (`python -m v2.reassessment_runner`) + portable DB lease lock (no APScheduler, Celery, or Redis).
> **Date:** `2026-12-19`
> **Approved Baselines:** `backend-v1.0.0` (`17d9548`) · M1 (`7001eba`) · M2 (`e8961f5`) · M3 (`0acf078`)
> **Git Status:** Unstaged & uncommitted (awaiting user review and approval). Milestone 5 has not been started.

---

## 1. Delivered Capabilities

1. **Database Schema & Reversible Migration (`0003_milestone4_automation.py`)**
   - 6 additive tables: `job_locks`, `job_runs`, `job_farm_attempts`, `alerts`, `notifications`, `notification_preferences`.
   - Key uniqueness guarantees: `UNIQUE(job_run_id, farm_id)`, `UNIQUE(dedup_key, severity_rank, cooldown_bucket)`, `UNIQUE(user_id, alert_id)`.
   - Dev DB upgraded `0002 → 0003`: all **14** tables present, **`10,455` `villages_lgd` rows preserved**.

2. **Portable Atomic DB Lease Locking (`backend/v2/reassessment_runner.py`)**
   - SQLite WAL + PostgreSQL-compatible CAS acquire (`UPDATE ... WHERE expires_at_utc < :now`, fallback `INSERT` handling `IntegrityError`).
   - Owner-checked heartbeat renewal (`renew_lease`) with fencing abort (`LeaseLostError`) if ownership is lost.
   - Owner-checked release (`DELETE ... WHERE owner_id = :me`) — never deletes another runner's lock.
   - Expired stale leases recover automatically after `V2_JOB_LEASE_SECONDS` (default `600s`).

3. **Dual-Layer Grid-Grouped Reassessment & Recovery (`backend/v2/reassessment_runner.py`)**
   - Layer 1 cache: `forecast_cache[nearest_grid_key]` (`1` Open-Meteo call per `0.25°` cell).
   - Layer 2 cache: `reference_cache[reference_district]` (`1` onset + ML fetch per reference district, max `12`).
   - Zero farm-specific state inside either cache — every farm runs its own `build_season_plan()` with its own crop, variety, sowing date, soil status, and water source.
   - Two-step idempotent persistence (respects frozen M2 `persist_reassessment()` internal commit without modifying M2).
   - Per-farm failure isolation, bounded exponential backoff retries (`V2_JOB_MAX_RETRIES=2`), structured JSON logging, and `resume_from_run_id` retry-failed-only recovery.

4. **Multi-Hazard Alert Engine (`backend/v2/alert_engine_v2.py`)**
   - Supports 6 hazards: `DELAYED_MONSOON_ONSET` (`RAINFALL_HEURISTIC_NOT_OFFICIAL_IMD`), `DRY_SPELL_ML_14D`, `EXCESS_RAIN_ML_14D` (**capped at `MODERATE`**, low-res disclosed), `FORECAST_HEAVY_RAIN_7D`, `HEAT_STRESS_FORECAST_7D`, `SEASON_PLAN_CHANGE`.
   - Missing-data gate suppresses alerts when inputs are `NaN`/unavailable (never synthesizes risk).
   - Deterministic `dedup_key = sha256(farm_id|hazard_type|effective_window)` + tiered cooldowns (`INFO 72h`, `MODERATE 24h`, `HIGH 12h`, `CRITICAL 6h`).
   - Immediate cooldown bypass on severity escalation (`escalated_from_alert_id` linked).
   - Cleared hazards transition `active → resolved` (`resolved_at_utc`) so future recurrences trigger fresh alerts.
   - Savepoint `IntegrityError` handling guarantees zero duplicate alerts under concurrent races.
   - Every alert carries `what_changed`, `why_triggered`, `data_source`, `recommended_action`, `uncertainty_note`, `assessed_at_utc`, and `spatial_provenance` (`field_level_calibrated: false`).

5. **Owner-Scoped Inbox & Preferences (`backend/v2/notification_service.py`)**
   - Persistent `notifications` inbox (`unread`/`read`, idempotent mark-read & bulk read-all, `UNIQUE(user_id, alert_id)`).
   - Per-user `notification_preferences` with safe defaults (`all hazards`, `min_severity="INFO"`, `allow_mute_critical=False`).
   - **Critical safety override:** `CRITICAL` alerts are delivered even when muted unless `allow_mute_critical=True` (`critical_override_applied=True`).

6. **10 Additive API Endpoints (`backend/v2/router_m4.py`)**
   - Owner JWT: `GET /alerts`, `GET /alerts/{id}`, `POST /alerts/{id}/acknowledge`, `GET /notifications`, `POST /notifications/{id}/read`, `POST /notifications/read-all`, `GET /notifications/preferences`, `PUT /notifications/preferences`.
   - Fail-closed Admin (`X-Admin-Key`, `>= 32` chars, `hmac.compare_digest`): `GET /jobs/runs`, `POST /jobs/reassess`.

---

## 2. Defect Caught & Fixed During Testing
- During Stage 5 pytest execution, `test_dedup_escalation_cooldown_resolution_recurrence_and_missing_gate` caught that cooldown elapsed-time math compared logical `now_utc` (`2025-07-02`) against `Alert.created_at_utc` (DB default wall-clock `2026-12-19`), suppressing post-cooldown alerts during backdated/deterministic test runs.
- **Fix (2 lines in `backend/v2/alert_engine_v2.py`):** Evaluate cooldown against `prev.assessed_at_utc` and explicitly persist `created_at_utc=now_utc`.
- **Re-verification:** All 6 Milestone 4 tests passed (`6 passed in 19.21s`), full `.venv-ml` passed (`126 passed`), live TCP passed.

---

## 3. Files Changed & Created

### Modified (strictly additive)
- `backend/app_v2.py` (`+2` lines) — mount `router_m4` on `v2_api`
- `backend/v2/config.py` (`+43` lines) — M4 env getters (`V2_ADMIN_API_KEY`, lease, retries, cooldowns)
- `backend/v2/db/models.py` (`+193` lines) — appended 6 M4 ORM models

### Created
- `backend/v2/migrations/versions/0003_milestone4_automation.py`
- `backend/v2/alert_engine_v2.py`
- `backend/v2/notification_service.py`
- `backend/v2/reassessment_runner.py`
- `backend/v2/schemas_m4.py`
- `backend/v2/router_m4.py`
- `backend/tests/test_v2/test_milestone4.py`
- `MILESTONE_4_IMPLEMENTATION_PLAN.md`
- `MILESTONE_4_COMPLETION_REPORT.md`
- `MILESTONE_4_FINAL_VERIFICATION_REPORT.md`

### Untouched / Zero New Dependencies
- **New Python packages:** **None**
- **Untouched:** `backend/main.py`, `backend/services/*`, all datasets, all ML models, M1/M2/M3 routers & services, pre-existing tests, `frontend/*`.

---

## 4. Remaining Limitations
1. Deployment operators configure OS cron / Windows Task Scheduler to invoke `.venv-ml\Scripts\python.exe -m v2.reassessment_runner`.
2. Single-node SQLite WAL suits pilot scale (`< 100` concurrent users); migrate `V2_DATABASE_URL` to PostgreSQL before multi-worker horizontal scaling.
3. Browser Web Push delivery is deferred to **Milestone 5**.
4. `excess_rain_14d v2.0.0` remains low-resolution and capped at `MODERATE`.
