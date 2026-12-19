# SeasonShield — Localhost Testing & Pre-Deployment Validation Report

> **Date:** `2026-12-19`
> **Mode:** Live Windows localhost execution (`app_v2:app` + Vite dev server, **real internet APIs enabled**, zero mocks)
> **Git State:** Nothing staged, committed, or pushed. `backend/` source code untouched; frozen V1 unchanged.

---

## 1. Localhost Server Status (Both Kept Running)

| Service | Entrypoint / Process | Local URL | Status |
|---|---|---|---|
| **Backend (V1 + V2 M1–M6)** | `.venv-ml\Scripts\python.exe -m uvicorn app_v2:app --host 127.0.0.1 --port 8000` | http://127.0.0.1:8000 | **RUNNING (`healthy`)** |
| **API Docs (Swagger UI)** | Frozen V1 OpenAPI (`1.4.0`, `18` paths) | http://127.0.0.1:8000/docs | **PASS (`HTTP 200`)** |
| **Frontend (React 19 + Vite 8)** | `node node_modules\vite\bin\vite.js --port 5173` | http://localhost:5173 | **RUNNING (`HTTP 200`, `529 ms`)** |

### Local Environment Setup Applied (Both Gitignored)
- Created `frontend/.env.local` (`VITE_API_BASE_URL=http://127.0.0.1:8000`) — verified ignored by `.gitignore`.
- Added generated `JWT_SECRET` (64 chars) alongside existing `GEMINI_API_KEY` in `backend/.env` — verified ignored by `.gitignore` (secret values never printed or committed).

### Exact Restart Commands (PowerShell)
```powershell
# Backend (Terminal 1)
Set-Location backend
..\.venv-ml\Scripts\python.exe -m uvicorn app_v2:app --host 127.0.0.1 --port 8000

# Frontend (Terminal 2)
Set-Location frontend
node node_modules\vite\bin\vite.js --port 5173
```

---

## 2. Database & Migration Status
- **File:** `backend/data/v2/seasonshield_v2.db` (preserved — **not** reset or deleted)
- **Alembic revision:** `0005_milestone6_water_intelligence` (`19` tables)
- **Seeded reference data intact:** `villages_lgd = 10,455`, `water_stations = 5`, `water_daily_telemetry = 2,654`
- **Dedicated test accounts added during localhost testing:** `localhost.tester@seasonshield.test` (API test + 1 Siddipet test farm) and `ui.tester.<timestamp>@seasonshield.test` (Chrome UI test). Zero passwords or tokens recorded.

---

## 3. Authentication Test Results (Live Backend + Real Chrome UI)

| Check | Result | Evidence |
|---|---|---|
| Register new account (`POST /api/v2/auth/register`) | **PASS** | `201`, `token_type: "bearer"`, `expires_in: 3600`, CORS `http://localhost:5173` |
| Duplicate registration | **PASS** | `409 Conflict` |
| Invalid password (`POST /api/v2/auth/token`) | **PASS** | `401 Unauthorized` |
| Valid login (`POST /api/v2/auth/token`) | **PASS** | `200` (`599 ms`) |
| Unauthenticated protected route (`GET /api/v2/farms`) | **PASS** | `401 Unauthorized` |
| Tampered/invalid JWT (`GET /api/v2/farms`) | **PASS** | `401 Unauthorized` |
| Chrome UI Register modal → signed-in state → M4 prefs | **PASS** | Display name shown, server preferences form rendered, `sessionStorage` token stored |
| Chrome UI Sign out | **PASS** | `sessionStorage` token cleared, `0` console/page errors |

---

## 4. All 10 Pages Verified in Headless Chrome (`http://localhost:5173`)

All 10 pages hit the live backend (`http://127.0.0.1:8000`) with **`0` console errors**, **`0` uncaught exceptions**, and **`0` failed requests** (expected fail-closed `503` on unconfigured `/api/v2/push/vapid-public-key` excluded).

| # | Page | Status | Live Endpoints Hit | Honest Disclosures Confirmed |
|---:|---|---|---|---|
| 1 | **Dashboard** | **PASS** | `/health`, `/districts`, `/hybrid-risk`, `/weather/forecast`, `/crop-stages`, `/alerts` | `FastAPI connected`, real live forecast & stress band |
| 2 | **Farm Analysis** | **PASS** | `/api/v2/geo/villages`, `/analyze` (`2.51s`), `POST /api/v2/farms`, `water-context` | `field_level_calibrated: false`, invalid `"Rainfed"` → `400` |
| 3 | **Weather Intelligence** | **PASS** | `/weather`, `/weather/historical` (NASA POWER `31` rows), `/weather/forecast` (`7` rows), `/dry-spells`, `monsoon-onset`, M6 `water/stations*` | Groundwater unavailable, non-live snapshot |
| 4 | **Crop Calendar** | **PASS** | `/crop-stages`, M2 `season-plan` & tasks | **Fixed:** real `action_text`/`stage_name`/`das`/`task_id` mapping |
| 5 | **Risk Assessment** | **PASS** | `/hybrid-risk` (`1.22s`), M3 `scenarios/simulate` | Observed, forecast, heuristic, and ML kept separate |
| 6 | **Alerts & Advisories** | **PASS** | V1 `/alerts` (`1.38s` w/ live Gemini), V2 `/alerts`, `/notifications` | **Fixed:** `V2NotificationItem.body` mapping (was `message`) |
| 7 | **Recommendations** | **PASS** | `/recommendations` (`44.6ms` cached), `/crop-varieties` (`Cotton` null duration), `optimize`, `cost-benefit`, `market-snapshot-info` | `guaranteed_return: false`, snapshot metadata only |
| 8 | **Model Explainability** | **PASS** | `/ml/models`, `/ml/predict-risk` (`dry_spell_14d` `1.77s`, `excess_rain_14d` `120ms`) | `LinearLogOddsExact` (`log_odds`, `5` drivers) & `TreeExplainer`, `field_level_calibrated: false` |
| 9 | **Data & Sources** | **PASS** | `/health`, `/districts`, `/ml/models`, `/api/v2/water/coverage`, `market-snapshot-info` | `5` stations / `3/33` districts, `0` groundwater rows, `field_level_calibrated: false`, non-live |
| 10 | **Settings** | **PASS** | `/health`, `GET/PUT /api/v2/notifications/preferences`, `/api/v2/push/vapid-public-key` (`503`) | Local theme/units saved; push kept disabled; missing `/me` noted |

---

## 5. Live Gemini AI Verification
- **Key security:** `GEMINI_API_KEY` loaded exclusively from `backend/.env` (`0` hits in `frontend/dist`).
- **Live execution (`GET /alerts`):** **PASS (`HTTP 200`, `1,375 ms`, `ai_explanation_is_fallback: false`)**.
- **Returned grounded sample (truncated):**
  > `"Looking at past data, a 10-day dry spell occurred from July 28, 2025, to August 6, 2025, overlapping with rice crop day 45 for 6 days. Historical observations are not current weather conditions and do not guarantee future events. If similar..."`
- **Grounding check:** Correctly treats observed 2025 rainfall as historical (not current), avoids fabricating probabilities/costs/forecasts, and falls back gracefully on failure.

---

## 6. Responsive Layout Testing (Headless Chrome CDP)

| Viewport | Pages Checked | Horizontal Overflows | Console / Page Errors |
|---|---:|---:|---:|
| **Desktop (`1440×900`)** | `10 / 10` | **`0`** | **`0 / 0`** |
| **Tablet (`768×1024`)** | `10 / 10` | **`0`** | **`0 / 0`** |
| **Mobile (`390×844`)** | `10 / 10` | **`0`** | **`0 / 0`** |

---

## 7. Bugs Discovered & Fixed

| Severity | File | Bug Found During Localhost Testing | Fix Applied |
|---|---|---|---|
| **High** | `frontend/.env.local` (missing) | Without `.env.local`, `VITE_API_BASE_URL` defaulted to `""` (demo mode instead of connecting to `:8000`). | Created gitignored `frontend/.env.local`. |
| **High** | `backend/.env` (missing key) | `JWT_SECRET` was missing, which causes V2 auth endpoints to fail closed. | Added generated 64-char `JWT_SECRET` to gitignored `backend/.env`. |
| **Medium** | [CropCalendarPage.tsx](./frontend/src/pages/CropCalendarPage.tsx) | Read `t.title ?? t.action` instead of actual M2 backend fields `action_text`, `stage_name`, `das`, `task_id`, `current_status`. | Updated to exact `plan_versioning.py` field names. |
| **Medium** | [types.ts](./frontend/src/lib/api/types.ts), [AlertsAdvisoriesPage.tsx](./frontend/src/pages/AlertsAdvisoriesPage.tsx) | Read `n.message` instead of actual M4 backend field `n.body`. | Updated to `body`. |

### Post-Fix Verification
- `tsc --noEmit`: **PASS (`exit 0`)**
- `vite build`: **PASS (`exit 0`, `493 ms`, `379.37 kB` JS / `111.67 kB` gzip)**
- `frontend/dist` secret scan: **`0` hits**
- Protected ML model SHA-256 hashes: **All 3/3 EXACT match**
- Git staged changes: **None** (zero commits or pushes)

---

## 8. Remaining Issues & Deployment Readiness Verdict
- **Non-blocking backend gaps:** No `GET /api/v2/auth/me`, profile edit, password change, or `PATCH/DELETE /api/v2/farms/{id}`.
- **Web Push (M5):** Intentionally unconfigured (`503`) locally; requires HTTPS, Service Worker, VAPID keys, and Fernet key in production.
- **SQLite dev DB:** Use managed PostgreSQL + strong production secrets + HTTPS CORS allowlist + multi-worker Uvicorn for public hosting (see [DEPLOYMENT_GUIDE.md](./DEPLOYMENT_GUIDE.md)).
- **Verdict:** **READY FOR GITHUB REVIEW & STAGING/CLOUD DEPLOYMENT** (all 10 pages, live weather, ML, SHAP, Gemini, auth, and responsive viewports passed on Windows localhost).
