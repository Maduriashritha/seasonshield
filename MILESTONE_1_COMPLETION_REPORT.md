# SeasonShield — Milestone 1 Completion Report

> **Scope:** Milestone 1 (Foundation: DB, Alembic, Auth, Offline Telangana Village ETL, `/api/v2/auth/*`, `/api/v2/geo/*`, `/api/v2/farms`)
> **Date:** `2026-12-19`
> **Integration Strategy:** **Option A** — `backend/main.py` and all 18 frozen `backend-v1.0.0` routes are **completely untouched** and mounted directly under `/` via `backend/app_v2.py` (zero route duplication).
> **Git Status:** Uncommitted (awaiting user approval before commit).

---

## 1. Acceptance Gate Summary

| # | Requirement | Status | Evidence |
|---:|---|---|---|
| 1 | Migration round-trip (`upgrade → downgrade → upgrade`) | **PASS** | Alembic CLI & pytest `test_alembic_migration_round_trip` |
| 2 | Exact `10,455` villages & expected category counts | **PASS** | `RURAL: 10138`, `URBAN: 250`, `OTHERS: 67`; Run 1 `inserted=10455`, Run 2 `inserted=0, updated=10455` |
| 3 | CRS verified from `.prj` + WGS84 transform & TG bounds | **PASS** | `LCC_WGS84` → `EPSG:4326`; lat `[15.856861, 19.902962]`, lon `[77.258358, 81.292612]`, max IMD dist `19.0 km` |
| 4 | Village search & detail APIs (incl. Hyderabad & shared codes) | **PASS** | `test_geo_apis_and_hyderabad_soil_status` (Hyderabad `UNKNOWN_URBAN_MASKED`, GHMC `802918` `shared_polygon_count=29`, unknown `404`) |
| 5 | Farm creation & owner-scoped retrieval | **PASS** | `test_auth_farms_and_idor_isolation` (`POST 201`, bad coords/crop/water `400`, bad acreage `422`, `field_level_calibrated=false`) |
| 6 | Auth & IDOR isolation | **PASS** | Unauth `401`, dup email `409`, bad login `401`, User B listing User A's farm `total=0`, direct read `403`, missing/weak `JWT_SECRET` fails closed |
| 7 | Browser-style CORS preflight on `/api/v2/*` | **PASS** | `OPTIONS /api/v2/farms` returns `200`, allows `POST` for `http://localhost:5173`; v1 `/districts` CORS still disallows `POST` |
| 8 | All 18 frozen v1 routes unchanged in contract | **PASS** | `/openapi.json` version `1.4.0` with exact 18 paths; live `TestClient` smoke checks green |
| 9 | Existing test suites remain green | **PASS** | `.venv-ml`: `108 passed, 0 failed, 2 benign warnings`; `.venv`: `87 passed, 14 skipped, 0 failed` |
| 10 | Protected model SHA-256 hashes identical | **PASS** | All 3 baseline/final SHA-256 hashes match byte-for-byte |
| 11 | Clean Git diff with approved additive changes only | **PASS** | Only `.gitignore` (+3 lines) modified; all new files isolated under `backend/v2/`, `backend/app_v2.py`, `backend/requirements-v2.txt`, `backend/tests/test_v2/` |

---

## 2. Implemented & Modified Files

### Modified (explicitly justified)
- `.gitignore` — added 3 lines ignoring local dev SQLite runtime files (`backend/data/v2/*.db`, `*.db-wal`, `*.db-shm`).

### Added
- `backend/requirements-v2.txt` — pinned Milestone 1 dependencies (`.venv-ml` only).
- `backend/app_v2.py` — additive FastAPI gateway mounting `/api/v2` (`v2_api` with v2 CORS + security headers) and `/` (direct mount of untouched frozen `main.app`).
- `backend/v2/__init__.py`
- `backend/v2/config.py` — env-backed `V2_DATABASE_URL`/`DATABASE_URL`, fail-closed `JWT_SECRET` (`>= 32` chars, no fallback), `V2_TOKEN_EXPIRE_MINUTES`, `V2_ALLOWED_ORIGINS`.
- `backend/v2/db/__init__.py`, `session.py` (SQLite WAL + foreign keys ON; PostgreSQL-ready), `models.py` (**3 tables only:** `users`, `villages_lgd`, `farms`).
- `backend/v2/migrations/alembic.ini`, `env.py`, `script.py.mako`, `versions/0001_milestone1_foundation.py`.
- `backend/v2/auth.py` — stdlib `hashlib.scrypt` password hashing (`n=16384, r=8, p=1`, random 16-byte salt, constant-time verify), `PyJWT` `HS256` with strict `iss`/`sub`/`iat`/`exp` enforcement, `get_current_user` dependency.
- `backend/v2/schemas.py` — Pydantic v2 schemas including mandatory `SpatialProvenance` (`field_level_calibrated: bool = False`).
- `backend/v2/etl/__init__.py`, `load_villages_lgd.py` — idempotent offline ETL reading `TELANGANA.prj` dynamically, projecting centroids & 4-corner bboxes to `EPSG:4326`, joining nearest IMD `0.25°` grid cell, and preserving P3 soil status.
- `backend/v2/village_intelligence.py` — paginated village search, detail lookup (with `object_id` disambiguator for shared urban/RF codes), and `spatial_provenance` builder.
- `backend/v2/router.py` — approved routes only: `POST /api/v2/auth/register`, `POST /api/v2/auth/token`, `GET /api/v2/geo/villages`, `GET /api/v2/geo/villages/{lgd_code}`, `POST /api/v2/farms`, `GET /api/v2/farms`, `GET /api/v2/farms/{farm_id}`.
- `backend/tests/test_v2/__init__.py`, `test_milestone1.py` — 8 isolated Milestone 1 acceptance tests.

### Frozen Files Left Completely Untouched
- `backend/main.py`, `backend/services/*`, `backend/models/*`, `backend/data/*` (incl. `TELANGANA/*`), `backend/ml/*`, all pre-existing `backend/tests/*`, `BACKEND_FREEZE.md`, `BACKEND_FINAL_COMPLETION_REPORT.md`, `frontend/*`.

---

## 3. Dependencies Installed (`.venv-ml` Only)

Installed via `uv pip install --python .venv-ml\Scripts\python.exe` (neither `.venv` nor global Python was modified):
- `sqlalchemy==2.1.10`
- `alembic==1.20.1`
- `pyjwt==2.15.1`
- `pyshp==3.2.0`
- `pyproj==3.8.0`
*(Transitive: `mako==1.4.3`, `markupsafe==3.0.4`.)*

---

## 4. Migration & ETL Results

### Alembic Round-Trip (`0001_milestone1_foundation`)
Executed against `backend/data/v2/seasonshield_v2.db`:
1. `upgrade head` → created `users`, `villages_lgd`, `farms`, `alembic_version`.
2. `downgrade base` → cleanly dropped `farms`, `villages_lgd`, `users`.
3. `upgrade head` → cleanly recreated all 3 tables and indexes.

### Telangana Village ETL (Two Consecutive Runs)
- **Source CRS verified from `TELANGANA.prj`:** `LCC_WGS84` (Lambert Conformal Conic 2SP, WGS84 datum, meters) → `EPSG:4326` (`always_xy=True`).
- **Run 1:** `total_polygons=10455`, `inserted=10455`, `updated=0`
- **Run 2:** `total_polygons=10455`, `inserted=0`, `updated=10455` (100% idempotent)
- **Unique `Vill_LGD` strings:** `10347` (25 codes shared across 108 extra polygons, e.g., `GHMC` `802918` × 29 mandals, `GWMC` `802930` × 11, `RF` × 34, `WATER BODY` × 8 — handled via `OBJECTID` PK + non-unique indexed `lgd_code` + optional `object_id` disambiguator).
- **Administrative counts:** `33` districts, `621` mandals.
- **Category counts:** `RURAL: 10138`, `URBAN: 250`, `OTHERS: 67`.
- **Transformed WGS84 range:** lat `[15.856861, 19.902962]`, lon `[77.258358, 81.292612]`.
- **IMD `0.25°` spatial join:** max distance `19.0 km` (within the 50 km Telangana guard).
- **Soil status distribution:**
  - `DISTRICT_RURAL_PROXY`: `3960` polygons (11 recovered P3 districts, explicitly labeled district rural proxy — not village/lab samples)
  - `UNAVAILABLE_NOT_SAMPLED`: `6478` polygons (21 districts not in the 12-district P3 dataset)
  - `UNKNOWN_URBAN_MASKED`: `17` polygons (`HYDERABAD` preserved unrecovered/masked)

---

## 5. Verification & Non-Regression Test Results

| Command | Result |
|---|---|
| `.venv-ml\Scripts\python.exe -m pytest backend\tests\test_v2\test_milestone1.py -v` | **`8 passed in 23.79s`** |
| `.venv-ml\Scripts\python.exe -m pytest backend\tests -q` | **`108 passed, 2 warnings in 23.73s`** (100 pre-existing + 8 new; same 2 pre-existing LGBM `UserWarning`s) |
| `.venv\Scripts\python.exe -m pytest backend\tests -q` | **`87 passed, 14 skipped in 9.59s`** (13 pre-existing skips + 1 clean `test_milestone1.py` skip since v2 deps are `.venv-ml`-only) |

---

## 6. Protected Model SHA-256 Verification (Baseline == Final)

| Artifact | Baseline & Final SHA-256 | Match |
|---|---|---|
| `backend/models/ml/dry_spell_14d_model.joblib` (`v3.0.0`) | `9e5523beea862739bb6a863a30adeca1dea530bfd29c057b27362f7d0346888a` | **EXACT** |
| `backend/models/ml/excess_rain_14d_model.joblib` (`v2.0.0`) | `8db664139c74d62614dbb240e809ed8e2cc135b49f1937debabe183b6ca6fa53` | **EXACT** |
| `backend/models/ml/backups/p2_baseline/dry_spell_14d_model.joblib` (`v2.0.0` backup) | `4a91636dbf29b944b6ac0c73ddcad2f5c3112ee3dcbfce92807a50418677c912` | **EXACT** |

---

## 7. Known Limitations (Honest Boundaries)
1. **Not village/field-level ML calibrated:** Village registration gives LGD administrative identity (`10,455` polygons), not plot-level microclimate or ML accuracy (`weather` ~25–50 km grid, ML trained on 12 district points). Every geo/farm response sets `field_level_calibrated: false`.
2. **Soil coverage:** Only 11/33 districts have a P3 rural `DISTRICT_RURAL_PROXY` (250 m SoilGrids v2); `HYDERABAD` (`17` polygons) is `UNKNOWN_URBAN_MASKED`; 21/33 districts are `UNAVAILABLE_NOT_SAMPLED`.
3. **Shared `Vill_LGD` codes:** 25 codes span multiple polygons (`GHMC`, `GWMC`, `RF`, `WATER BODY`, etc.); `POST /api/v2/farms` requires `village_object_id` when a submitted code matches `> 1` polygon.
4. **Live browser / TCP server check:** Verified via FastAPI `TestClient` (including CORS preflight `OPTIONS`); a live `uvicorn app_v2:app` TCP probe was not executed inside the sandbox.
5. **SQLite pilot storage:** WAL mode is enabled for dev/pilot; configure `V2_DATABASE_URL` to PostgreSQL before multi-worker horizontal scaling.
6. **Auth scope:** Milestone 1 provides register/login JWT (`HS256`) only — no password-reset email, refresh-token rotation, or rate-limiter middleware yet.

---

## 8. Running Milestone 1 Locally (from `backend/`)

```powershell
# Set a strong random secret (>= 32 chars) in the environment first:
# $env:JWT_SECRET = (.venv-ml\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))")

.venv-ml\Scripts\python.exe -m alembic -c v2\migrations\alembic.ini upgrade head
.venv-ml\Scripts\python.exe -m v2.etl.load_villages_lgd
.venv-ml\Scripts\python.exe -m uvicorn app_v2:app --host 127.0.0.1 --port 8000
```
