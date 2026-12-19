# SeasonShield — Frontend Phase 2 Completion Report (Core Live API Integration)

> **Scope:** Phase 2 — Integrating the 6 core live pages with the real SeasonShield V1 + V2 (M1–M6) FastAPI backend.
> **Date:** `2026-12-19`
> **Design Preserved:** Original Figma Make tokens, layout, typography, dark mode, mobile bottom nav, and inline SVG icon set kept intact.
> **Backend & Git Status:** `backend/` completely untouched (only pre-existing M6 unstaged edits remain). Nothing staged or committed; ZIP backups and prior reports preserved.

---

## 1. Pages Integrated (6 of 10)

| Page | Component | Actual Endpoints Used |
|---|---|---|
| **Dashboard** | [DashboardPage.tsx](./frontend/src/pages/DashboardPage.tsx) | `GET /health`, `GET /districts`, `GET /hybrid-risk`, `GET /weather/forecast`, `GET /crop-stages`, `GET /alerts`, `GET /api/v2/farms/{id}/season-plan`, `POST /api/v2/farms/{id}/season-plan/reassess` |
| **Farm Analysis** | [FarmAnalysisPage.tsx](./frontend/src/pages/FarmAnalysisPage.tsx) | `GET /districts`, `GET /api/v2/geo/villages`, `GET /analyze`, `GET /api/v2/farms`, `POST /api/v2/farms`, `GET /api/v2/farms/{id}/water-context` |
| **Weather Intelligence** | [WeatherIntelligencePage.tsx](./frontend/src/pages/WeatherIntelligencePage.tsx) | `GET /weather`, `GET /weather/historical?include_records=true`, `GET /weather/forecast`, `GET /dry-spells`, `GET /api/v2/weather/monsoon-onset`, `GET /api/v2/water/stations`, `GET /api/v2/water/stations/{code}/sensors`, `GET /api/v2/water/stations/{code}/telemetry` (mandatory `data_type`) |
| **Crop Calendar** | [CropCalendarPage.tsx](./frontend/src/pages/CropCalendarPage.tsx) | `GET /crop-stages`, `GET /api/v2/farms/{id}/season-plan`, `PATCH /api/v2/farms/{id}/season-plan/tasks/{task_id}` |
| **Risk Assessment** | [RiskAssessmentPage.tsx](./frontend/src/pages/RiskAssessmentPage.tsx) | `GET /hybrid-risk` (observed, forecast, heuristic, ML 14d, synthesis strictly separated), `GET /api/v2/farms/{id}/scenarios/analogs`, `POST /api/v2/farms/{id}/scenarios/simulate` (`dry_run: true`) |
| **Alerts & Advisories** | [AlertsAdvisoriesPage.tsx](./frontend/src/pages/AlertsAdvisoriesPage.tsx) | Guest V1: `GET /alerts`. Authenticated V2: `GET /api/v2/alerts`, `POST /api/v2/alerts/{id}/acknowledge`, `GET /api/v2/notifications`, `POST /api/v2/notifications/{id}/read`, `POST /api/v2/notifications/read-all` |

### Supporting Modules Added / Updated
- **Created:**
  - [frontend/src/lib/liveData.ts](./frontend/src/lib/liveData.ts) — `useResolvedCoords` (resolves any of 33 districts via explicit coords → cached LGD village centroid → 5 fallback coords), `useLiveQuery`, `riskBandTone`, `formatPct`, `formatNum`.
  - [frontend/src/components/ui.tsx](./frontend/src/components/ui.tsx) — extracted shared Figma Make UI primitives + `LoadingCard` & `ErrorCard`.
  - [frontend/src/components/AuthModal.tsx](./frontend/src/components/AuthModal.tsx) — real Sign in / Register / Account modal (`POST /api/v2/auth/token`, `POST /api/v2/auth/register`; zero invented `/me`).
  - [frontend/src/pages/LiveWeatherChart.tsx](./frontend/src/pages/LiveWeatherChart.tsx) — SVG chart rendering real backend `WeatherRecord[]`, never fabricating missing humidity or rainfall.
- **Updated:**
  - [frontend/src/contexts/WorkspaceContext.tsx](./frontend/src/contexts/WorkspaceContext.tsx) — added persisted `waterSource` / `setWaterSource`.
  - [frontend/src/App.tsx](./frontend/src/App.tsx) — mounted the 6 live pages, real `/health` state, `AuthModal`, and `useResolvedCoords`.

---

## 2. Build & Type-Check Results

| Check | Result |
|---|---|
| `frontend\node_modules\.bin\tsc.cmd --noEmit` | **PASS (`exit 0`, 0 errors)** |
| `frontend\node_modules\.bin\vite.cmd build` | **PASS (`exit 0`, `1.16s`)** — `dist/index.html` `1.05 kB`, CSS `32.61 kB` (`7.38 kB` gzip), JS `343.51 kB` (`103.02 kB` gzip) |

*(Non-blocking Vite 8 config notice remains from untouched Figma Make `vite.config.ts` lines 7 & 36.)*

---

## 3. Live Frontend–Backend Verification (`app_v2:app` `:8092` + `vite preview` `:5173`, temp DB copy)

Probe script executed with `Origin: http://localhost:5173` (no modifications to dev DB `seasonshield_v2.db`):

| Flow / Probe | HTTP | Evidence |
|---|---:|---|
| `GET /health` | `200` | `cors_origin: "http://localhost:5173"`, `status: "healthy"`, `ml_runtime_available: true`, `gemini_configured: true` |
| `GET /districts` | `200` | `district_count: 33` |
| `GET /hybrid-risk` | `200` | `dry_spell_14d.available: true`, `excess_rain_14d.available: true`, `stress_band: "HIGH"`, `live_forecast.data_type: "LIVE_FORECAST_UNAVAILABLE"` (honest offline fallback) |
| `GET /api/v2/geo/villages?district=SIDDIPET` | `200` | `total: 368`, sample `"Almaspur"` |
| `GET /api/v2/farms` (unauthenticated) | **`401`** | Protected route enforced |
| `POST /api/v2/auth/register` | **`201`** | `cors_origin: "http://localhost:5173"`, `has_token: true` |
| `POST /api/v2/auth/token` | **`200`** | `expires_in: 3600`, `user.email: "phase2@example.com"` |
| `OPTIONS /api/v2/farms` (CORS preflight) | **`200`** | `allow_origin: "http://localhost:5173"`, `allow_methods: "GET, POST, PUT, PATCH, DELETE, OPTIONS"` |
| `POST /api/v2/farms` | **`201`** | Farm created (`crop: "Rice"`) |
| `GET /api/v2/farms/{id}/water-context` | **`200`** | `district_station_coverage_available: false`, `nearby_station_available: true`, `within_coverage_radius: true`, `groundwater_available: false`, `field_level_calibrated: false` |
| `GET /weather` | **`200`** | `data_type: "OBSERVED_2025"` |
| `GET /dry-spells` | **`200`** | `dry_spell_count: 9` |
| `GET /api/v2/weather/monsoon-onset` | **`200`** | `status: "SEVERELY_DELAYED"`, `delay_days: 29` |
| `GET /api/v2/water/stations` → `/sensors` → `/telemetry` | **`200 / 200 / 200`** | `SC-CA-TLNG-LM`, `data_type: "1AE"` |
| `GET /crop-stages` | **`200`** | `exposed_critical_stages: 4 / 4` |
| `POST /api/v2/farms/{id}/season-plan/reassess` | **`200`** | Version persisted |
| `POST /api/v2/farms/{id}/scenarios/simulate` | **`200`** | `scenario_preset: "delayed_monsoon"` |
| `GET /api/v2/alerts?farm_id=...` | **`200`** | `total: 0` |
| `GET /api/v2/notifications?farm_id=...` | **`200`** | `total: 0` |
| `GET /alerts` (V1, Gemini outbound in offline sandbox) | `timeout` | Outbound Gemini call timed out inside network-isolated sandbox (no crash; returns gracefully when online or after backend timeout) |

*(Note: Probe's `GET http://127.0.0.1:5173/` sent `Accept: application/json`, which made `vite preview` return `404`; HTML serving with normal browser `Accept` was verified in Phase 0/1 with `HTTP 200`.)*

---

## 4. Known Limitations (Honest Scope)

1. **Sandbox offline constraints:** Outbound Open-Meteo (`LIVE_FORECAST_UNAVAILABLE`), NASA POWER, Nominatim, and Gemini calls cannot reach the internet inside the sandbox; UI renders explicit fallback/unavailable states without fabricating data.
2. **OneDrive Vite dev-server cache lock:** Starting `vite` dev server inside OneDrive transiently hit `EPERM: rmdir node_modules/.vite/deps`; `vite preview` served the compiled production bundle cleanly. Restarting `vite` locally outside the sandbox resolves the transient lock.
3. **Dataset limits exposed honestly:** Groundwater CSV has `0` rows (`groundwater_available: false`); surface-water telemetry is a static 2026 snapshot covering `3/33` districts (`is_live_telemetry: false`); `excess_rain_14d` v2.0.0 is flagged as low-resolution; `field_level_calibrated: false` everywhere.
4. **No browser E2E click-through yet:** Interactive HTTP/API flows were verified programmatically; full visual click-through in a real browser against an online backend remains for Phase 3/4 QA.

---

## 5. Remaining Work (4 Pages — Phase 3+)

1. **Recommendations** — wire `GET /recommendations`, `GET /crop-varieties`, `POST /api/v2/farms/{id}/optimize`, `POST /api/v2/farms/{id}/cost-benefit`, `GET /api/v2/economics/market-snapshot-info`.
2. **Model Explainability** — wire `GET /ml/models`, `GET /ml/predict-risk`, and build diverging horizontal SVG SHAP bar chart (`shap_top_drivers[]`, `shap_unit`, `explainer_method`, `shap_prob_reconstruction_err`).
3. **Data & Sources** — wire live `/health`, `/ml/models`, `/api/v2/water/coverage`, and `/api/v2/economics/market-snapshot-info` into the status table.
4. **Settings** — wire `GET/PUT /api/v2/notifications/preferences` (JWT), Sign-in/Register account section, and optional Phase 5 M5 Web Push UI (`public/sw.js`).
