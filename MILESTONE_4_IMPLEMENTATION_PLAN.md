# SeasonShield Backend v2 — Milestone 4 Implementation Plan (FINAL REVIEWED)

> **Milestone:** Milestone 4 of 6 — Automation, Periodic Reassessment, Multi-Hazard Alert Engine & In-App Notification Inbox
> **Approved Mode:** **OPTION A — Zero new dependencies.** Pure synchronous CLI/cron-callable `reassessment_runner.py` + portable DB-backed lease lock. **NO APScheduler, NO Celery, NO Redis.**
> **Status:** **PLANNING ONLY (Final Pre-Implementation Review Complete)** — zero Python files edited, zero migrations created, zero packages installed, zero models/datasets touched, nothing committed.
> **Approved Baselines:** `backend-v1.0.0` (`17d95486eb390bb8c2508d97b474b2e6b0c65976`) · M1 (`7001eba`) · M2 (`e8961f5`) · M3 (`0acf078d0ea5b45579602c7fe2c907548cd297a4`)
> **Date:** `2026-12-19`

---

## 1. Existing Architecture Analysis (Verified Against Source)

- **M1 (`7001eba`):** `users`, `villages_lgd` (`10,455` polygons), `farms` (columns verified: `id`, `user_id`, `village_id`, `lat`, `lon`, `acreage`, `crop`, `variety`, `sowing_date`, `water_source`, `nearest_grid_key`, `active`). JWT HS256 (`backend/v2/auth.py`), fail-closed env config (`backend/v2/config.py`), SQLite WAL (`busy_timeout=5000`, `foreign_keys=ON`) / PostgreSQL-ready SQLAlchemy 2 session (`backend/v2/db/session.py`), `build_spatial_provenance()` (`field_level_calibrated: false`).
- **M2 (`e8961f5`):** `monsoon_onset.py`, `season_planner.py`, `plan_versioning.py` (append-only `assessment_snapshots`, `plan_versions`, `plan_tasks`, `plan_task_events`; **important verified fact: `persist_reassessment()` calls `db.commit()` internally**), `decision_optimizer.py`.
- **M3 (`0acf078`):** `scenario_simulator.py`, `cost_benefit_engine.py` (stateless simulations — **never** fed into automated alerts).
- **Frozen v1 (`backend-v1.0.0`):** `services/historical_weather.py` (Open-Meteo 7d forecast + atomic file cache), `services/ml_service.py` (`dry_spell_14d v3.0.0`, `excess_rain_14d v2.0.0`), `services/gemini_service.py` (optional; off by default in batch runs).
- **Gateway (`backend/app_v2.py`):** Mounts isolated `v2_api` at `/api/v2` and untouched `main.app` at `/`.
- **Confirmed Runtime Packages (`.venv-ml`):** `sqlalchemy`, `alembic`, `pyjwt`, `httpx`, `fastapi`, `pydantic` installed. `apscheduler`, `celery`, `redis`, `filelock` **not installed** and **not required** under Option A.

---

## 2. Proposed Architecture & Component Diagram (Option A)

```mermaid
flowchart TD
    T1["OS Cron / Windows Task Scheduler / CLI: python -m v2.reassessment_runner"] --> RUN["reassessment_runner.py"]
    T2["Admin Manual Trigger: POST /api/v2/jobs/reassess"] --> RUN

    RUN --> LOCK["DB Lease Lock (job_locks: atomic CAS + owner_id + renew/fence)"]
    LOCK --> FILTER["Select Active Farms (or ONLY failed farms when resuming parent_job_run_id)"]
    FILTER --> CACHE_F["Shared Forecast Cache by nearest_grid_key (0.25 deg, max ~50-100 cells)"]
    FILTER --> CACHE_R["Shared Onset/ML Cache by reference_district (max 12 districts)"]

    CACHE_F --> EVAL["Per-Farm Isolated Evaluation (farm crop, variety, sowing, soil, water_source)"]
    CACHE_R --> EVAL
    EVAL --> M2["Step 1: M2 persist_reassessment (commits snapshot + plan_version)"]
    M2 --> AENG["Step 2: alert_engine_v2.py (multi-hazard rules + NaN gate + resolve/escalate)"]
    AENG --> TX["Single Alert+Notification TX (UNIQUE dedup constraint + owner fence check)"]
    TX --> INBOX["notification_service.py (preferences + critical safety rule)"]
    INBOX --> API["router_m4.py (/api/v2/alerts, /api/v2/notifications, /api/v2/jobs)"]
    RUN --> AUDIT["job_runs & job_farm_attempts (retry, resume, structured JSON logs)"]
```

---

## 3. Exact New Files & Responsibilities

### New Files (Strictly Additive — Zero New Dependencies)
| File | Responsibility |
|---|---|
| `backend/v2/migrations/versions/0003_milestone4_automation.py` | Reversible Alembic migration adding the 6 M4 tables (`job_locks`, `job_runs`, `job_farm_attempts`, `alerts`, `notifications`, `notification_preferences`). |
| `backend/v2/alert_engine_v2.py` | Pure multi-hazard rule evaluator, missing-data gate, deterministic `dedup_key` + `cooldown_bucket`, immediate severity escalation, recurring-hazard & resolved-risk transitions, full traceability builder. |
| `backend/v2/notification_service.py` | Persistent inbox queries, idempotent read/read-all, preference CRUD with explicit critical-alert protection (`allow_mute_critical=false` default). |
| `backend/v2/reassessment_runner.py` | Synchronous CLI/cron/API runner (`python -m v2.reassessment_runner`), atomic DB lease lock + renewal + fencing, dual-layer shared caching (`nearest_grid_key` + `reference_district`), per-farm failure isolation, bounded retries, safe `resume_from_run_id` recovery, structured JSON logs. |
| `backend/v2/schemas_m4.py` | Pydantic v2 request/response schemas & validation. |
| `backend/v2/router_m4.py` | 10 additive routes under `/api/v2/*` (8 user JWT owner-scoped + 2 fail-closed admin key routes). |
| `backend/tests/test_v2/test_milestone4.py` | Comprehensive tests covering concurrency/locking, dual caching, dedup/escalation/resolution, job resume/recovery, preferences, security, migration, regression & live TCP. |

*(Removed from earlier draft: `backend/v2/scheduler.py` and `apscheduler` — **Option A** uses zero in-process background timer threads and zero new packages.)*

### Minimal Additive Edits
- `backend/v2/db/models.py` — append 6 new ORM models (M1 & M2 tables untouched).
- `backend/v2/config.py` — append env-backed getters: `V2_ALERT_COOLDOWN_HOURS_INFO=72`, `_MOD=24`, `_HIGH=12`, `_CRIT=6`, `V2_JOB_LEASE_SECONDS=600`, `V2_JOB_MAX_RETRIES=2`, `V2_ADMIN_API_KEY` (must be `>= 32` chars; fails closed if missing/weak).
- `backend/app_v2.py` — `+2` lines to import and mount `router_m4`.

---

## 4. Corrected Database Schema & Migration Plan (`0003_milestone4_automation.py`)

All 6 tables are verified **necessary** (zero speculative tables):
1. **`job_locks`** — atomic single-row lease per `lock_name` (needed for crash-safe cross-process exclusion on both SQLite & PostgreSQL).
   - `lock_name (String(64) PK)`, `owner_id (String(64) NOT NULL)`, `acquired_at_utc`, `heartbeat_at_utc`, `expires_at_utc` (indexed).
2. **`job_runs`** — execution audit & resume anchor.
   - `id (UUID PK)`, `job_name`, `trigger_source` (`cli|cron|manual|resume`), `parent_job_run_id (FK job_runs.id SET NULL nullable)`, `status` (`running|completed|partial_failure|failed|skipped_locked`), `dry_run (BOOL)`, `as_of_date (Date)`, `include_live_forecast (BOOL)`, `include_ml_signals (BOOL)`, `grid_cells_total`, `reference_districts_total`, `farms_total`, `farms_succeeded`, `farms_skipped_missing`, `farms_failed`, `alerts_emitted`, `alerts_suppressed_dedup`, `alerts_resolved`, `started_at_utc`, `finished_at_utc`, `error_summary`.
   - `INDEX(job_name, started_at_utc DESC)`.
3. **`job_farm_attempts`** — per-farm idempotency & resume checkpoint.
   - `id (UUID PK)`, `job_run_id (FK CASCADE)`, `farm_id (FK CASCADE)`, `grid_key`, `reference_district`, `status` (`succeeded|failed|skipped_missing_data`), `attempt_count (INT)`, `snapshot_id (FK SET NULL nullable)`, `duration_ms (INT)`, `error_type`, `error_message`, `created_at_utc`.
   - `UNIQUE(job_run_id, farm_id)`, `INDEX(job_run_id, status)`.
4. **`alerts`** — traceable alert ledger with concurrency-safe dedup & resolution lifecycle.
   - `id (UUID PK)`, `farm_id (FK CASCADE)`, `user_id (FK CASCADE)`, `snapshot_id (FK RESTRICT nullable)`, `job_run_id (FK SET NULL nullable)`, `hazard_type (String(40))`, `severity (INFO|MODERATE|HIGH|CRITICAL)`, `severity_rank (INT 1..4)`, `dedup_key (String(64))`, `cooldown_bucket (String(32))`, `effective_window (String(64))`, `title`, `what_changed`, `why_triggered`, `data_source`, `recommended_action`, `uncertainty_note`, `spatial_provenance_json`, `evidence_json`, `escalated_from_alert_id (FK SET NULL nullable)`, `status (active|acknowledged|dismissed|resolved)`, `assessed_at_utc`, `created_at_utc`, `acked_at_utc`, `resolved_at_utc`.
   - **`UNIQUE(dedup_key, severity_rank, cooldown_bucket)`** (blocks race-condition duplicates even under concurrent writers!).
   - `INDEX(farm_id, hazard_type, status, created_at_utc DESC)`, `INDEX(user_id, status, created_at_utc DESC)`.
5. **`notifications`** — user-scoped in-app inbox.
   - `id (UUID PK)`, `user_id (FK CASCADE)`, `farm_id (FK CASCADE)`, `alert_id (FK CASCADE)`, `title`, `body`, `hazard_type`, `severity`, `recommended_action`, `is_read (BOOL default False)`, `read_at_utc`, `dismissed_at_utc`, `created_at_utc`.
   - `UNIQUE(user_id, alert_id)`, `INDEX(user_id, is_read, created_at_utc DESC)`.
6. **`notification_preferences`** — per-user delivery policy.
   - `user_id (PK FK CASCADE)`, `enabled_hazards_json`, `min_severity (default 'INFO')`, `allow_mute_critical (BOOL default False)`, `quiet_hours_start_ist (nullable HH:MM)`, `quiet_hours_end_ist (nullable HH:MM)`, `updated_at_utc`.

---

## 5. Exact Locking Algorithm & Lifecycle (SQLite + PostgreSQL Safe)

Every runner generates a unique `owner_id = f"{hostname}:{pid}:{uuid4().hex[:12]}"`. All timestamps are UTC.

1. **Acquire (`acquire_lease(db, lock_name, owner_id, lease_seconds)`):**
   - Attempt atomic `UPDATE job_locks SET owner_id=:owner, acquired_at_utc=:now, heartbeat_at_utc=:now, expires_at_utc=:exp WHERE lock_name=:name AND expires_at_utc < :now`.
   - If `rowcount == 1` → **acquired (recovered expired stale lease)**; commit and return `True`.
   - Otherwise attempt `INSERT INTO job_locks (lock_name, owner_id, acquired_at_utc, heartbeat_at_utc, expires_at_utc) VALUES (...)`.
   - Commit → **acquired** (`True`). On `IntegrityError` (row exists and unexpired) → rollback and return `False` (**another runner holds active lease**; caller records `skipped_locked` / HTTP `409`).
   - *Works identically on SQLite WAL and PostgreSQL with zero `SELECT FOR UPDATE` / advisory-lock dialect coupling!*
2. **Renew / Heartbeat (`renew_lease(db, lock_name, owner_id, lease_seconds)`):**
   - Execute `UPDATE job_locks SET heartbeat_at_utc=:now, expires_at_utc=:exp WHERE lock_name=:name AND owner_id=:owner`.
   - If `rowcount == 0` → **lease lost (fencing violation!)**; runner aborts cleanly before writing any further alerts. Called before each farm batch / grid cell.
3. **Safe Release (`release_lease(db, lock_name, owner_id)`):**
   - In `finally`, execute `DELETE FROM job_locks WHERE lock_name=:name AND owner_id=:owner` and commit.
   - **Never** deletes a lock row owned by another `owner_id` (protects a newer runner if this runner stalled past lease expiry).
4. **Crash recovery:** If a process dies via `SIGKILL`, `expires_at_utc` passes automatically after `V2_JOB_LEASE_SECONDS` (default `600s`), and the next runner reclaims it via the atomic `UPDATE`.

---

## 6. Dual-Layer Grid-Grouped Reassessment (No Mixed Farm State)

- **Layer 1 — `forecast_cache[nearest_grid_key]`:** Groups active farms by M1's `0.25°` IMD cell (`~25 km`). Fetches live 7-day Open-Meteo forecast **once per cell** (if `include_live_forecast=True`).
- **Layer 2 — `reference_cache[reference_district]`:** Resolves each farm's nearest NASA POWER reference district (max **`12`** across all Telangana). Computes `monsoon_onset` and fetches optional ML signals (`dry_spell_14d v3.0.0`, `excess_rain_14d v2.0.0`) **once per reference district**.
- **Strict isolation:** Weather/ML cache entries contain **only** meteorological/ML outputs keyed by coordinates/grid — **never** `crop`, `variety`, `sowing_date`, `soil_status`, `water_source`, or `user_id`. Every farm runs its own `build_season_plan()` and `alert_engine_v2` evaluation with its own persisted attributes.
- **Partial grid failures:** If Open-Meteo fails on grid `A`, `forecast_cache["A"] = {"available": False, "error": ...}`. Forecast-only hazards (`FORECAST_HEAVY_RAIN_7D`, `HEAT_STRESS_FORECAST_7D`) are suppressed (`skipped_missing_data` if no valid inputs exist at all), while other grid cells proceed normally.

---

## 7. Alert State Transitions & Deduplication Algorithm

### State Transitions
```text
(triggered) ──► active ──► acknowledged (user ack)
                  │  └───► dismissed    (user dismiss)
                  └──────► resolved     (condition cleared on subsequent reassessment)
```
*(A **resolved** alert does NOT block a future recurrence if the hazard later returns after clearing!)*

### Deterministic Deduplication & Escalation Algorithm
1. **Compute `dedup_key`:** `sha256(f"{farm_id}|{hazard_type}|{effective_window}")`.
2. **Compute `cooldown_bucket`:** `int(now_utc.timestamp()) // (cooldown_hours[severity] * 3600)` (tier cooldowns: `INFO: 72h`, `MODERATE: 24h`, `HIGH: 12h`, `CRITICAL: 6h`).
3. **Check latest non-resolved alert for `(farm_id, hazard_type, effective_window)`:**
   - **If hazard NO longer triggers:** Transition any `active` alert for that `(farm_id, hazard_type, effective_window)` to `status="resolved"`, set `resolved_at_utc=now_utc`, increment `alerts_resolved`.
   - **If hazard triggers AND NO prior active/acked/dismissed alert inside cooldown:** **INSERT** alert + notification.
   - **If hazard triggers AND prior alert inside cooldown:**
     - If `new_severity_rank > prev_severity_rank` (**escalation!**): **BYPASS cooldown**, **INSERT** new alert with `escalated_from_alert_id = prev.id` and `what_changed` explicitly stating `"Escalated from <OLD> to <NEW>"`.
     - If `new_severity_rank <= prev_severity_rank`: **SUPPRESS** (`alerts_suppressed_dedup += 1`, zero new rows).
4. **Concurrency safety net:** Database `UNIQUE(dedup_key, severity_rank, cooldown_bucket)` catches any simultaneous race; on `IntegrityError`, roll back that alert savepoint cleanly and count as `alerts_suppressed_dedup`.
5. **Hazard rules & safety caps:**
   - `DELAYED_MONSOON_ONSET` (`RAINFALL_HEURISTIC_NOT_OFFICIAL_IMD`): `MODERATE (+7..+14d)`, `HIGH (>= +15d)`
   - `DRY_SPELL_ML_14D`: `MODERATE (0.35..0.54)`, `HIGH (>= 0.55)`
   - `EXCESS_RAIN_ML_14D`: **Capped at `MODERATE`** (P2 4-tree low resolution disclosed)
   - `FORECAST_HEAVY_RAIN_7D`: `MODERATE (>= 64.5 mm/day or >= 120 mm/7d)`, `CRITICAL (>= 115.6 mm/day)`
   - `HEAT_STRESS_FORECAST_7D`: `MODERATE (>= 36°C)`, `HIGH (>= 40°C)` during critical stage window
   - `SEASON_PLAN_CHANGE`: `INFO` / `MODERATE` on material M2 `plan_versions` diff
   - **Missing-data gate:** `NaN` / unavailable inputs → emit **0 alerts** (never synthesize risk).
   - **M3 exclusion:** Scenario simulations never trigger alerts.

### Notification Preference Safety Policy
- **Defaults:** All hazard categories enabled, `min_severity="INFO"`, `allow_mute_critical=False`, no quiet hours.
- **Explicit critical-alert protection:** Even if a user sets `min_severity="HIGH"` or mutes a hazard category, **`CRITICAL` alerts are STILL delivered to the in-app inbox unless the user explicitly sets `allow_mute_critical=True`**. Responses include `"critical_override_applied": true` when delivered under this safety rule.

---

## 8. Transaction Scoping, Retry & Job Recovery Lifecycle

- **Two-step idempotent persistence (respects frozen M2 `plan_versioning.py`):**
  1. Call M2 `persist_reassessment()` (commits `assessment_snapshots` + `plan_versions` + `plan_tasks` if changed; untouched M2 code).
  2. In a **separate per-farm transaction**: verify lease heartbeat, evaluate `alert_engine_v2`, insert/resolve `alerts`, insert `notifications` (`UNIQUE(user_id, alert_id)`), and insert `job_farm_attempts` (`UNIQUE(job_run_id, farm_id)`), then commit. If step 2 fails and retries, M2 step 1 sees `changed=False` (idempotent!) and returns cleanly without duplicating versions.
- **Bounded retries:** Transient external fetch errors retry up to `V2_JOB_MAX_RETRIES=2` (`0.5s`, `1.0s` exponential backoff). Permanent errors mark the farm/grid attempt `failed` and continue.
- **Safe Resume (`resume_from_run_id`):**
  - Creates a new `job_runs` row with `parent_job_run_id = resume_from_run_id`, `trigger_source = "resume"`.
  - Queries `job_farm_attempts` for the parent run; **skips** every farm already `succeeded` or `skipped_missing_data` and re-runs **only** `failed` (or missing/unprocessed) farms — preserving successful work and emitting zero duplicate notifications!

---

## 9. API Endpoint Specifications (All 10 Justified & Verified Necessary)

| Method & Route | Auth | Purpose / Key Behavior |
|---|---|---|
| `GET /api/v2/alerts` | Bearer (owner) | Filterable alert list (`farm_id?`, `hazard_type?`, `severity?`, `status?`, `limit<=50`, `offset=0`). |
| `GET /api/v2/alerts/{alert_id}` | Bearer (owner) | Full traceable detail (`what_changed`, `why_triggered`, `data_source`, `recommended_action`, `uncertainty_note`, `spatial_provenance`). `403` non-owner. |
| `POST /api/v2/alerts/{alert_id}/acknowledge` | Bearer (owner) | `{action: "acknowledge" \| "dismiss"}` — valid only from `active` (idempotent if already in target state). |
| `GET /api/v2/notifications` | Bearer (owner) | Inbox (`unread_only`, `severity?`, `farm_id?`, `limit<=50`, `offset=0`) + `unread_count`. |
| `POST /api/v2/notifications/{notification_id}/read` | Bearer (owner) | Idempotent mark-as-read (`read_at_utc` preserved). |
| `POST /api/v2/notifications/read-all` | Bearer (owner) | Bulk mark-as-read (optional `farm_id`). |
| `GET /api/v2/notifications/preferences` | Bearer (owner) | Current preferences (synthesizes safe defaults if no row). |
| `PUT /api/v2/notifications/preferences` | Bearer (owner) | Updates preferences; validates `HH:MM`, hazard enums, and explicit `allow_mute_critical`. |
| `GET /api/v2/jobs/runs` | `X-Admin-Key` | Admin audit list of recent `job_runs` (sanitized summaries; fails closed `403` if key unset/`<32` chars/mismatch). |
| `POST /api/v2/jobs/reassess` | `X-Admin-Key` | Synchronous trigger `{dry_run=false, include_live_forecast=false, include_ml_signals=true, as_of_date?, resume_from_run_id?}`. Returns `409` if lease held; fails closed `403` if key unset/invalid. |

*Security checks:* `hmac.compare_digest` for `X-Admin-Key`; `record.user_id == current_user.id` for all alert/notification routes; zero raw exception stack traces or credentials in API responses or logs.

---

## 10. Updated Test Strategy (`backend/tests/test_v2/test_milestone4.py`)
1. Migration `0002 → 0003 → 0002 → 0003` preserving all M1/M2 rows.
2. **Locking concurrency & crash recovery:** Two concurrent threads calling `acquire_lease` → exactly 1 succeeds, 1 gets `False`/`409`; expired lease reclaimed cleanly; `release_lease` with wrong `owner_id` does **not** delete active holder's lock; `renew_lease` detects lost ownership (fencing).
3. **Dual-layer caching isolation:** 5 farms across 2 `nearest_grid_key`s & 2 `reference_district`s trigger exactly 2 forecast fetches & 2 onset/ML fetches, while each farm keeps its own crop/sowing/soil evaluation.
4. **Partial grid failure & retry:** Transient error recovers on retry #2; permanent failure on grid B yields `partial_failure` without blocking grid C.
5. **Job resume:** Parent run with 1 succeeded + 1 failed farm → resume run skips the succeeded farm, retries only the failed farm, creates zero duplicate notifications.
6. **Dedup, cooldown, escalation, resolution & recurrence:** Duplicate suppressed inside cooldown; `MODERATE → HIGH` bypasses cooldown; concurrent duplicate `INSERT` caught by `UNIQUE(dedup_key, severity_rank, cooldown_bucket)`; cleared hazard transitions `active → resolved`; later recurrence emits a fresh alert.
7. **Missing-data suppression:** `NaN`/unavailable inputs produce `0` alerts and `skipped_missing_data`.
8. **Preference safety:** `min_severity="HIGH"` suppresses `MODERATE` but **still delivers `CRITICAL`** unless `allow_mute_critical=True`.
9. **Auth, IDOR & Admin fail-closed:** `401` unauth, `403` cross-user IDOR, `403` missing/weak/wrong `X-Admin-Key`.
10. **Dry-run, regression & live TCP:** `dry_run=True` writes `0` rows; all `18` v1, `7` M1, `6` M2, `4` M3 routes intact; all 3 protected model SHA-256 hashes unchanged; live TCP probe of M4 endpoints.

---

## 11. Dependencies & Implementation Phases

- **New Python packages:** **None** (Option A verified).
- **External daemons:** **None** (no APScheduler, Celery, or Redis).
- **CLI usage:** `.venv-ml\Scripts\python.exe -m v2.reassessment_runner [--dry-run] [--include-live-forecast] [--include-ml-signals] [--resume-from <run_id>]`
- **Estimated effort:** **`~3.0–3.5` dev days** (Phase 4.1 models+migration `0.5d`, Phase 4.2 alert engine `0.75d`, Phase 4.3 notifications+runner+lock+resume `1.0d`, Phase 4.4 schemas+router+app_v2 `0.5d`, Phase 4.5 tests+live TCP+reports `0.75d`).

---

## 12. Final Acceptance Criteria
1. Zero new dependencies (`requirements-v2.txt` unchanged).
2. Reversible Alembic `0003` with all 6 tables & unique constraints verified.
3. Crash-safe atomic lease lock with owner-checked renewal & release verified under concurrency.
4. Dual-layer caching (`nearest_grid_key` + `reference_district`) verified with zero cross-farm state leakage.
5. `resume_from_run_id` skips succeeded farms and retries only failed farms with zero duplicates.
6. Dedup + immediate severity escalation + resolved-risk transition + critical-alert safety rule verified.
7. Fail-closed `X-Admin-Key` (`>= 32` chars, `hmac.compare_digest`) and strict owner JWT isolation verified.
8. Zero edits to `backend/main.py`, services, datasets, models, M1/M2/M3 routers; full `.venv-ml` & `.venv` suites green; live TCP probe green; all 3 model SHA-256 hashes identical.

---

## 13. Explicit List of Existing Files That Must Remain Untouched
- `backend/main.py`, `backend/services/*`, all datasets, all ML models (`dry_spell_14d`, `excess_rain_14d`, P2 backup)
- All M1 (`router.py`, `schemas.py`, `auth.py`, `village_intelligence.py`, `etl/*`, `0001`), M2 (`router_m2.py`, `schemas_m2.py`, `monsoon_onset.py`, `season_planner.py`, `plan_versioning.py`, `decision_optimizer.py`, `0002`), and M3 (`router_m3.py`, `schemas_m3.py`, `scenario_simulator.py`, `cost_benefit_engine.py`) files
- All pre-existing tests & `frontend/*`

---

## 14. FINAL PRE-IMPLEMENTATION REVIEW

### Issues Found During Review
1. **False single-transaction assumption with M2 `plan_versioning.py`:** Verified `persist_reassessment()` calls `db.commit()` internally; snapshot/plan writes cannot share one SQL transaction with alert writes without modifying M2.
2. **Spatial cache mismatch (`0.25°` vs 12 districts):** `Farm.nearest_grid_key` is a `0.25°` IMD grid cell, whereas NASA POWER onset & ML operate on 12 district points. One single cache key would cause redundant ML/onset calls.
3. **Missing race-condition uniqueness on `alerts`:** Non-unique `INDEX(dedup_key, created_at_utc)` would permit duplicate alerts if two writers raced before cooldown check committed.
4. **Incomplete lease fencing:** Original plan lacked `owner_id`-checked renewal/release and heartbeat fencing before commits.
5. **No resolved-risk transition:** Alerts could only go `active → acknowledged | dismissed`, risking confusion between still-open and recurring hazards.
6. **No explicit resume anchor:** `job_runs` lacked `parent_job_run_id` / `resume_from_run_id` to skip succeeded farms cleanly after partial failures.
7. **Silent critical-alert muting risk:** User `min_severity` / `enabled_hazards` filters could silently mute `CRITICAL` alerts without an explicit opt-out.
8. **Leftover `scheduler.py` / `APScheduler` references** contradicted approved **Option A**.

### Corrections Made in This Plan
1. Adopted **two-step idempotent persistence** (M2 commits snapshot/plan first; alerts+notifications+attempt commit together in step 2) — **zero edits to M2**.
2. Split caching into **dual-layer caches** (`forecast_cache[nearest_grid_key]` + `reference_cache[reference_district]`) with zero farm-specific state inside caches.
3. Added `cooldown_bucket` + **`UNIQUE(dedup_key, severity_rank, cooldown_bucket)`** + `IntegrityError` handling.
4. Specified exact **CAS acquire / owner-checked renew / owner-checked release** algorithm + fencing check.
5. Added `status="resolved"` & `resolved_at_utc` for clean cleared-hazard & recurrence handling.
6. Added `parent_job_run_id` & `resume_from_run_id` retry-failed-only lifecycle.
7. Added `allow_mute_critical=False` default safety policy with `critical_override_applied` response disclosure.
8. Removed `scheduler.py` and `apscheduler` entirely; confirmed **Option A (zero new dependencies)**.

### Remaining Limitations
- Single-node SQLite WAL suits pilot workloads (`< 100` concurrent users); migrate `V2_DATABASE_URL` to PostgreSQL before multi-worker cloud scaling.
- No automatic OS cron entry is installed by Python code; deployment operators schedule `python -m v2.reassessment_runner` via cron / Windows Task Scheduler.
- Browser Web Push delivery remains deferred to **Milestone 5**.
- `excess_rain_14d v2.0.0` remains low-resolution (capped at `MODERATE`).

### Implementation Readiness Verdict
**READY FOR IMPLEMENTATION (OPTION A).** All five critical review areas (locking, grid grouping, deduplication, job recovery, and notification preferences) are resolved without modifying frozen v1, M1, M2, M3, models, datasets, or installing any new packages.

*Awaiting final explicit approval to begin Milestone 4 implementation.*
