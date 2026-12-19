# SeasonShield — Frontend Integration Audit

> **Mode:** READ-ONLY audit (no source files modified, no dependencies installed, no migrations run, nothing staged/committed).
> **Date:** `2026-12-19`
> **Frontend:** [frontend/](./frontend/) — Figma Make export (`React ^19.0.0`, `TypeScript ^5.7.0`, `Vite ^8.1.7`, `Tailwind CSS ^4.0.0`, `pnpm`)
> **Backend:** `app_v2:app` — **`18` frozen V1 GET routes** (`1.4.0`, [main.py](./backend/main.py)) + **`38` additive V2 routes** across M1–M6 ([app_v2.py](./backend/app_v2.py)) = **`56` total routes**.

---

## Executive Summary

The Figma Make UI already provides a clean, responsive, accessible **10-page design system** with dark mode, metric/imperial toggle, mobile bottom nav, notification drawer, and honest provenance disclaimers. **However, every existing live API call in the frontend is currently incompatible with the real FastAPI contracts** (wrong parameter names, missing coordinates, missing V2 auth/POST/PATCH/DELETE transport, unrecognized response shapes, and port `8443` vs CORS allowlist `5173`/`3000`). Zero V2 endpoints (M1–M6) are wired yet.

---

## Part 1 — Frontend Inspection

### File Inventory & Role

| File | Size / Lines | Role & Key Findings |
|---|---|---|
| [package.json](./frontend/package.json) | `586` B / `27` L | Only `react`, `react-dom` runtime deps. Dev: `vite ^8.1.7`, `@vitejs/plugin-react ^6`, `tailwindcss ^4`, `@tailwindcss/vite ^4`, `typescript ^5.7`, `oxfmt ^0.76`. **No router, no chart lib, no lockfile yet.** |
| [vite.config.ts](./frontend/vite.config.ts) | `35.3` KB / `1001` L | Figma Make plugin suite. Imports `./.figma/make/site.json` (L7), aliases `@` → `./src` (L36), ignores `**/.figma/**` (L45). **Default dev port is `8443` (L41)** — **not** in backend CORS allowlist (`3000`, `5173`). |
| [index.html](./frontend/index.html) | `490` B / `17` L | Loads `/src/main.tsx`, title `SeasonShield — Climate Intelligence`, `theme-color #f6f7f2`. |
| [src/main.tsx](./frontend/src/main.tsx) | `232` B / `10` L | Standard React 19 `createRoot` mount inside `StrictMode`. |
| [src/index.css](./frontend/src/index.css) | `1.5` KB / `55` L | Google Fonts (`Inter`, `Manrope`), Tailwind v4 `@theme` tokens (`paper`, `panel`, `ink`, `muted`, `line`, `forest`, `lime`, `sage`, `brand`, `subtle`), `[data-theme='dark']` overrides, `:focus-visible`, `prefers-reduced-motion`. |
| [src/api.ts](./frontend/src/api.ts) | `2.0` KB / `36` L | **V1 GET-only** fetch helper (`8s` timeout, `AbortSignal`, `VITE_API_BASE_URL`). No `POST`/`PUT`/`PATCH`/`DELETE`, no JSON body, no `Authorization` header, no `/api/v2` endpoints. |
| [src/demo.ts](./frontend/src/demo.ts) | `3.6` KB / `60` L | Hardcodes **5 districts** (`Nalgonda`, `Warangal`, `Karimnagar`, `Khammam`, `Nizamabad`), **3 crops** (`Rice`, `Cotton`, `Maize`), `seasons`, synthetic `sampleWeather()`, `getStages()`, `getAlerts()`. |
| [src/feeds.ts](./frontend/src/feeds.ts) | `5.5` KB / `93` L | Generic adapters (`readVillages`, `readAlertFeed`, `readForecastIssue`, `useAlertFeed` polling every `5 min`). **Incompatible with real V1/V2 payloads** (see bugs below). |
| [src/planning.ts](./frontend/src/planning.ts) | `3.5` KB / `27` L | Hardcoded `scenarioData` (4 qualitative presets), client-only `SeasonPlan` helpers, `laterSowing()`, `irrigationVolume()`. |
| [src/App.tsx](./frontend/src/App.tsx) | `99.1` KB / `655` L | **Monolithic** file holding inline SVG icons, UI primitives, `WeatherChart`, `Signals` donut, `Timeline`, `ApiInspector`, `NotificationCenter`, `WaterWorksheet`, `DecisionComparison`, `ScenarioComparison`, `SeasonPlanner`, all **10 pages**, and shell layout. |
| [public/](./frontend/public/) | 3 files | `favicon.png` (`2.4` KB), `seasonshield-field.webp` (`125.4` KB), `.gitattributes`. **No missing static assets.** |

### 10 Audit Dimensions (Part 1)
1. **Pages/Screens (10):** `Dashboard`, `Farm Analysis`, `Weather Intelligence`, `Crop Calendar`, `Risk Assessment`, `Alerts & Advisories`, `Recommendations`, `Model Explainability`, `Data & Sources`, `Settings`.
2. **Reusable Components:** `Icon`, `Badge`, `Panel`, `Title`, `Empty`, `Notice`, `Select`, `Modal`, `FarmContext`, `WeatherChart`, `WeatherPanel`, `Legend`, `Signals`, `Timeline`, `ApiInspector`, `SeasonPlanner`, `ScenarioComparison`, `DecisionComparison`, `WaterWorksheet`, `MessageCard`, `FeedStatus`, `NotificationCenter`.
3. **Navigation & Routing:** Hash-based (`#dashboard` … `#settings`, `hashchange` listener at `App.tsx:50, 596-600`). Desktop fixed sidebar (`242px`), mobile bottom 5-tab bar + `More` modal.
4. **Charts & Visualizations:** Custom inline SVG `WeatherChart` (`App.tsx:105-135`: line/area + dashed forecast split + rain bar + hover/focus tooltip), CSS `conic-gradient` donut (`Signals`), `<progress>` bar (`CalendarPage`), CSS `div` horizontal bars (`WaterWorksheet`). **Bug:** in `WeatherChart:125`, if `boundary === -1` (no forecast rows), `data.slice(0, -1)` drops the last point and `data.slice(-2)` draws a spurious dashed segment.
5. **Forms, Filters & Interactions:** 4-step mobile / single-page desktop farm form + GPS geolocation, date range selector (`7`/`14`/`30 days`), sowing-date picker, month navigator, scenario preset picker, decision comparison worksheet (delay 1–60 days, ₹/acre inputs), shared-water allocation worksheet, alert severity/date filters, notification center drawer, dark mode & imperial toggles, reset modal.
6. **Styling & Responsiveness:** Strong cohesive earth-tone palette (`#f6f7f2` paper, `#153d32` forest, `#b6d96c` lime), dark theme (`[data-theme='dark']`), mobile-first grids, `min-h-11` touch targets, safe-area inset padding, `sr-only` skip link, keyboard focus rings, reduced-motion support.
7. **Mock Data & Hardcoded Values:** Only 5 districts (backend has 33), 3 crops (backend has 5), `Rainfed`/`Tank` water sources (backend rejects them with `400`), synthetic `sampleWeather()`, hardcoded stage end-days, qualitative `scenarioData`, static `Sources` table, hardcoded `"Guest access"` profile, hardcoded `"UI 1.0"` and `"Unverified (project target 1.4.0)"`, `dry v3.0.0` / `excess v2.0.0` copy in `Models`.
8. **Existing API Integration (Broken Against Real Backend):**
   - `App.tsx:274` → `GET /analyze` passes `district`, `village`, `latitude`, `longitude`, `acreage=''`, `water_source='Rainfed'|'Tank'` → backend requires **`place`** (rejects empty `acreage` with `422` and `Rainfed`/`Tank` with `400`).
   - `feeds.ts:82` → `GET /alerts` passes `{district, crop}` → backend V1 `/alerts` requires **`latitude`, `longitude`, `crop`, `sowing_date`**, and returns `{severity, message, risk_type}` (no `title`/`description`) → `readAlertFeed()` throws on every real response.
   - `App.tsx:245` → `GET /villages?district=...` → V1 `/villages` takes **no query params** and always returns `villages: []`. Real 10,455 LGD villages live at **`GET /api/v2/geo/villages`**.
   - `App.tsx:221` (`ApiInspector`) → passes `{district, crop, sowing_date}` to `/weather`, `/weather/historical`, `/weather/forecast`, `/dry-spells`, `/crop-stages`, `/risk`, `/recommendations`, `/hybrid-risk`, `/ml/predict-risk` → **every one requires `latitude` & `longitude`**.
   - `App.tsx:347` (`SeasonPlanner`) → calls `readForecastIssue()` requiring `issued_at`/`forecast_issued_at` → Open-Meteo forecast (`historical_weather.py:405-415`) returns **no `issued_at`**, so it always throws.
   - `App.tsx:608` → `GET /health` only checks HTTP 200 and ignores `ml_runtime_available`, `dataset_available`, `gemini_configured`, `ml_artifacts_present`.
9. **Incomplete / Placeholder Functionality:** No auth/login/register, no persistent farms, no real ML/SHAP charts, no M2–M6 UI, no error boundary, no `localStorage` persistence for theme/units/context/token, no Web Push service worker (intentionally disabled per `INTEGRATION.md`).
10. **Missing Assets / Dependencies:** No missing images (`favicon.png`, `seasonshield-field.webp` present). Missing `.env.local` and `pnpm-lock.yaml`. `node_modules` not installed yet.

---

## Part 2 — Backend API Inventory (Verified From Code)

### A. Frozen V1 Endpoints (`18` GET routes, unauthenticated, mounted at `/`)

| Method | Endpoint | Required Params | Optional Params | Key Response Fields |
|---|---|---|---|---|
| `GET` | `/` | — | — | `message`, `status`, `version` (`"1.4.0"`) |
| `GET` | `/health` | — | — | `status`, `dataset_available`, `varieties_available`, `districts_available`, `cache_writable`, `ml_runtime_available`, `ml_artifacts_present`, `gemini_configured` |
| `GET` | `/districts` | — | — | `districts` (33 verified Telangana districts), `district_count` |
| `GET` | `/villages` | — | — | `data_type`, `villages: []` (placeholders removed), `districts`, `district_count`, `note` |
| `GET` | `/crop-varieties` | — | `crop` | `data_source`, `crop_filter`, `available_crops` (5), `variety_count`, `varieties[]`, `notes[]` |
| `GET` | `/location` | `place` | — | `message`, `location` (`success`, `latitude`, `longitude`, ...) |
| `GET` | `/weather` | `latitude`, `longitude` | — | Observed 2025 IMD 0.25° rainfall summary & grid metadata |
| `GET` | `/weather/historical` | `latitude`, `longitude` | `start_date`, `end_date`, `include_records` | `data_source`, `data_type`, `location`, `period`, `summary`, `cache_status`, `fallback_used`, `records[]` (optional) |
| `GET` | `/weather/forecast` | `latitude`, `longitude` | `forecast_days` (`1..16`) | `data_source`, `data_type: LIVE_FORECAST_OPEN_METEO`, `location`, `forecast_days`, `records[]`, `cache_status` *(no `issued_at`)* |
| `GET` | `/dry-spells` | `latitude`, `longitude` | — | Observed 2025 Kharif dry spells |
| `GET` | `/crop-stages` | `latitude`, `longitude`, `crop`, `sowing_date` | — | `exposed_critical_stages`, `covered_critical_stages`, `total_critical_stages`, `crop_day_convention`, `observation_period`, `critical_stages[]` |
| `GET` | `/risk` | `latitude`, `longitude`, `crop`, `sowing_date` | `acreage` | `data_type: SINGLE_YEAR_HEURISTIC_SIMULATION`, `risks{dry_spell_probability, heavy_rain_probability, severe_drought_probability}`, `financial_analysis`, `limitations[]` |
| `GET` | `/alerts` | `latitude`, `longitude`, `crop`, `sowing_date` | — | `alert_count`, `critical_stages[]`, `alerts[]{severity, risk_type, crop, critical_crop_day, historical_event, message, ai_explanation}` |
| `GET` | `/recommendations` | `latitude`, `longitude`, `crop`, `sowing_date` | `acreage`, `water_source` | `recommendations[]{risk, priority, action, affected_crop_stages, historical_events, illustrative_planning_cost_inr, ...}`, varieties |
| `GET` | `/analyze` | `place`, `crop`, `sowing_date` | `acreage`, `water_source` | `location`, `weather_analysis`, `dry_spell_analysis`, `risk_alerts`, `farming_recommendations` |
| `GET` | `/ml/models` | — | — | `ml_runtime_available`, `models{dry_spell_14d, excess_rain_14d}` (versions, metrics, artifact presence) |
| `GET` | `/ml/predict-risk` | `latitude`, `longitude` | `target` (`dry_spell_14d\|excess_rain_14d`), `as_of_date` | `available`, `model_version`, `selected_model_name`, `calibrated`, `calibration_method`, `raw_probability`, `probability`, `decision_threshold`, `predicted_event`, `risk_band`, `explainer_method`, `shap_unit`, `shap_base_value`, `shap_prob_reconstruction_err`, `shap_top_drivers[]`, `timing_breakdown_ms`, `disclaimer` |
| `GET` | `/hybrid-risk` | `latitude`, `longitude`, `crop`, `sowing_date` | `acreage`, `as_of_date` | `observed_historical`, `live_forecast`, `heuristic_simulation`, `ml_predictions{dry_spell_14d, excess_rain_14d}`, `hybrid_synthesis{combined_weather_stress_index, stress_band, ...}` |

*Valid `VALID_WATER_SOURCES` (`recommendation_engine.py:11-18`):* `borewell`, `canal`, `well`, `rainwater harvesting`, `farm pond`, `other`.
*Supported `CROP_PROFILES`:* `Rice`, `Cotton`, `Maize`, `Groundnut`, `Red gram`.

### B. Additive V2 Endpoints (`38` routes, mounted at `/api/v2`)

- **Auth (M1 — public):**
  - `POST /api/v2/auth/register` (`email`, `password`, `display_name`, `preferred_lang`) → `TokenResponse {access_token, token_type, expires_in, user}`
  - `POST /api/v2/auth/token` (`email`, `password`) → `TokenResponse`
  - **Backend gap:** No `GET /api/v2/auth/me` or profile/password update endpoint.
- **Geography (M1 — public):**
  - `GET /api/v2/geo/villages` (`district`, `mandal`, `q`, `category`, `limit`, `offset`) → `VillageListResponse` (`10,455` LGD villages + `spatial_provenance`)
  - `GET /api/v2/geo/villages/{lgd_code}` (`object_id`) → `VillageDetailResponse` (bbox, area, soil profile/status, `field_level_calibrated: false`)
- **Farms (M1 — Bearer JWT, owner-scoped):**
  - `POST /api/v2/farms` → `FarmOut` (`201`)
  - `GET /api/v2/farms` (`include_archived`) → `FarmListResponse`
  - `GET /api/v2/farms/{farm_id}` → `FarmOut`
  - **Backend gap:** No `PATCH /api/v2/farms/{farm_id}` or `DELETE` (archive) endpoint.
- **Monsoon Onset & Season Planning / Optimizer (M2):**
  - `GET /api/v2/weather/monsoon-onset` (public: `latitude`, `longitude`, `year`, `as_of_date`, `baseline_start`, `baseline_end`)
  - `GET /api/v2/farms/{farm_id}/season-plan` (JWT: `version`)
  - `POST /api/v2/farms/{farm_id}/season-plan/reassess` (JWT: `ReassessRequest {candidate_sowing_dates, as_of_date, include_live_forecast, include_ml_signals, dry_run, reason}`)
  - `GET /api/v2/farms/{farm_id}/season-plan/history` (JWT: `limit`, `offset`)
  - `PATCH /api/v2/farms/{farm_id}/season-plan/tasks/{task_id}` (JWT: `{status: pending|due|completed|skipped, note}`)
  - `POST /api/v2/farms/{farm_id}/optimize` (JWT: `OptimizeRequest`)
- **Scenario Simulation & Cost-Benefit (M3):**
  - `GET /api/v2/farms/{farm_id}/scenarios/analogs` (JWT: `analog_regime`, `baseline_start`, `baseline_end`)
  - `POST /api/v2/farms/{farm_id}/scenarios/simulate` (JWT: `SimulateScenarioRequest {scenario_preset, custom_perturbation, analog_years, candidate_sowing_dates, compare_varieties, irrigation_strategies, weight_preset, seed, dry_run}`)
  - `POST /api/v2/farms/{farm_id}/cost-benefit` (JWT: `CostBenefitRequest`)
  - `GET /api/v2/economics/market-snapshot-info` (public: `commodity`)
- **Alerts, Notifications & Admin Jobs (M4):**
  - `GET /api/v2/alerts` (JWT: `farm_id`, `hazard_type`, `severity`, `status`, `limit`, `offset`)
  - `GET /api/v2/alerts/{alert_id}` (JWT)
  - `POST /api/v2/alerts/{alert_id}/acknowledge` (JWT: `{action: acknowledge|dismiss}`)
  - `GET /api/v2/notifications` (JWT: `unread_only`, `severity`, `farm_id`, `limit`, `offset`)
  - `POST /api/v2/notifications/{notification_id}/read` (JWT)
  - `POST /api/v2/notifications/read-all` (JWT: `farm_id`)
  - `GET /api/v2/notifications/preferences` (JWT) — hazards: `DELAYED_MONSOON_ONSET`, `DRY_SPELL_ML_14D`, `EXCESS_RAIN_ML_14D`, `FORECAST_HEAVY_RAIN_7D`, `HEAT_STRESS_FORECAST_7D`, `SEASON_PLAN_CHANGE`
  - `PUT /api/v2/notifications/preferences` (JWT: `{enabled_hazards, min_severity, allow_mute_critical, quiet_hours_start_ist, quiet_hours_end_ist}`)
  - `GET /api/v2/jobs/runs` & `POST /api/v2/jobs/reassess` (`X-Admin-Key` — server/admin only, **never expose key in browser**)
- **Web Push (M5):**
  - `GET /api/v2/push/vapid-public-key` (public, `503` if unconfigured)
  - `POST /api/v2/push/subscriptions`, `GET /api/v2/push/subscriptions`, `DELETE /api/v2/push/subscriptions/{subscription_id}`, `GET /api/v2/push/deliveries` (JWT)
  - `POST /api/v2/push/dispatch` (`X-Admin-Key` — server/admin only)
- **Water Intelligence (M6):**
  - `GET /api/v2/water/coverage` (public)
  - `GET /api/v2/water/stations` (public: `district`)
  - `GET /api/v2/water/stations/{station_code}/sensors` (public: `active_only`, `include_redundant`)
  - `GET /api/v2/water/stations/{station_code}/telemetry` (public: **`data_type` required**, `start_date`, `end_date`, `canonical_unit`, `trend_days`, `limit`)
  - `GET /api/v2/farms/{farm_id}/water-context` (JWT)

---

## Part 3 — Frontend-to-Backend Mapping (10 Pages)

| # | Page | Target Backend APIs | Current Status | Notes / Gaps |
|---|---|---|---|---|
| 1 | **Dashboard** | `GET /health`, `GET /districts`, `GET /hybrid-risk`, `GET /api/v2/farms`, `GET /api/v2/farms/{id}/season-plan`, `POST /api/v2/farms/{id}/season-plan/reassess`, `GET /api/v2/notifications` | Implemented with mock data + requires backend integration | KPI cards show `—`; `SeasonPlanner` is local-only and `readForecastIssue()` throws; wire real ML probs, active alerts count, and persisted plan history (JWT mode). |
| 2 | **Farm Analysis** | `GET /districts`, `GET /api/v2/geo/villages`, `GET /api/v2/geo/villages/{lgd_code}`, `GET /analyze`, `POST /api/v2/farms`, `GET /api/v2/farms`, `GET /api/v2/farms/{id}/water-context` | Implemented with mock data + requires backend integration | Fix `/analyze` (`place`, water source values, numeric `acreage`), switch village autocomplete to V2 LGD (`10,455` villages), add save-farm button (JWT), show `water-context` with separate coverage/proximity flags. |
| 3 | **Weather Intelligence** | `GET /weather`, `GET /weather/historical` (`include_records=true`), `GET /weather/forecast`, `GET /dry-spells`, `GET /api/v2/weather/monsoon-onset`, `GET /api/v2/water/stations*` | Implemented with mock data + requires backend integration | Fix `WeatherChart` when `boundary === -1`; plot real IMD/NASA/Open-Meteo series (note: forecast has no humidity); add Monsoon Onset panel + M6 historical water station browser. |
| 4 | **Crop Calendar** | `GET /crop-stages`, `GET /dry-spells`, `GET /api/v2/farms/{id}/season-plan`, `PATCH /api/v2/farms/{id}/season-plan/tasks/{task_id}` | Implemented with mock data + requires backend integration | Replace hardcoded `stageEnds` with `/crop-stages` (plus M2 persistent plan tasks & status toggles when signed in). |
| 5 | **Risk Assessment** | `GET /risk`, `GET /hybrid-risk`, `GET /ml/predict-risk`, `GET /api/v2/farms/{id}/scenarios/analogs`, `POST /api/v2/farms/{id}/scenarios/simulate` | Implemented with mock data + requires backend integration | Keep observed, forecast, heuristic (`SINGLE_YEAR_HEURISTIC_SIMULATION`), and ML (`ML_PROBABILISTIC_PREDICTION`) strictly separate. Wire M3 analogue years & custom scenario simulator. |
| 6 | **Alerts & Advisories** | `GET /alerts` (guest), `GET /api/v2/alerts`, `GET /api/v2/alerts/{id}`, `POST /api/v2/alerts/{id}/acknowledge`, `GET /api/v2/notifications`, `POST /api/v2/notifications/{id}/read`, `POST /api/v2/notifications/read-all` | Requires backend integration + additional frontend dev | Current `feeds.ts` adapter fails on V1 `/alerts`. Dual mode: V1 historical dry-spell alerts for guests; V2 persistent alerts + acknowledge/dismiss + DB-backed read state for signed-in users. |
| 7 | **Recommendations** | `GET /recommendations`, `GET /crop-varieties`, `POST /api/v2/farms/{id}/optimize`, `POST /api/v2/farms/{id}/cost-benefit`, `GET /api/v2/economics/market-snapshot-info` | Implemented with mock data + requires backend integration | Wire verified PJTSAU/ICRISAT varieties (`Cotton` null duration handled cleanly!), M2 decision optimizer (weights + factor breakdown), and M3 cost-benefit calculator (explicit user-entered inputs). |
| 8 | **Model Explainability** | `GET /ml/models`, `GET /ml/predict-risk` (`dry_spell_14d`, `excess_rain_14d`) | Requires backend integration + additional frontend dev | Build horizontal diverging SHAP bar chart from `shap_top_drivers[]` displaying `explainer_method`, `shap_unit`, `shap_base_value`, `shap_prob_reconstruction_err`, and `low_resolution_note` for `excess_rain_14d` v2.0.0. |
| 9 | **Data & Sources** | `GET /health`, `GET /districts`, `GET /ml/models`, `GET /api/v2/water/coverage`, `GET /api/v2/economics/market-snapshot-info` | Requires backend integration | Replace `"Not confirmed"` cells with live status from `/health`, `/ml/models`, M6 water coverage (`3/33` districts, `groundwater_available: false`, `is_live_telemetry: false`), and market snapshot staleness metadata. |
| 10 | **Settings** | `POST /api/v2/auth/register`, `POST /api/v2/auth/token`, `GET/PUT /api/v2/notifications/preferences`, `GET /api/v2/push/vapid-public-key`, `GET/POST/DELETE /api/v2/push/subscriptions`, `GET /health` | Partially implemented + additional frontend dev | Add Sign in / Register UI (replace Guest modal), persist theme/units/context in `localStorage`, sync M4 notification preferences & quiet hours (JWT). **Not yet supported by backend:** `GET /auth/me`, profile edit, password change, farm edit/delete. Browser push requires HTTPS + Service Worker + user gesture. |

---

## Part 4 — Recommended Integration Architecture

1. **API Client Layer (`src/lib/api/`):**
   - Split transport (`client.ts`) supporting `GET`/`POST`/`PUT`/`PATCH`/`DELETE`, JSON bodies, `Authorization: Bearer <token>`, `AbortSignal`, per-endpoint timeout (`8s` general, `25s` for `/weather/historical`, `/hybrid-risk`, `/analyze` which may call Open-Meteo/NASA/Gemini!), and typed `ApiError` (`status`, `detail`, `requestId`).
   - Add domain modules: `v1.ts` (18 frozen GET routes), `v2Auth.ts`, `v2Geo.ts`, `v2Farms.ts`, `v2Planning.ts`, `v2Scenarios.ts`, `v2Alerts.ts`, `v2Water.ts`, `types.ts`.
   - Keep `VITE_API_BASE_URL` env-driven; default `""` falls back to clearly labeled demo mode.
2. **Environment & Dev Proxy (Zero Backend Changes Needed):**
   - Add `frontend/.env.example` documenting `VITE_API_BASE_URL=http://127.0.0.1:8000`.
   - In `vite.config.ts` (or CLI `--port 5173`), run dev server on port **`5173`** (already allowed by backend `DEFAULT_DEV_ORIGINS`) **or** add a Vite `/api` dev proxy to `127.0.0.1:8000`.
   - Never place `V2_ADMIN_API_KEY`, `JWT_SECRET`, or `PUSH_ENCRYPTION_KEYS` in frontend env vars.
3. **Authentication & JWT Handling:**
   - Auth context (`AuthContext.tsx`) storing `access_token` + `user` snapshot in `sessionStorage` (safer default than `localStorage` for XSS blast radius; or user-opt-in `localStorage`).
   - Handle `401` globally by clearing token and showing a non-destructive sign-in prompt (guest V1 features remain usable!).
   - Persist UI preferences (`dark`, `imperial`, last district/crop) in `localStorage`.
4. **Routing & State Structure:**
   - Keep existing lightweight hash routing (`#dashboard` … `#settings`) for Phase 1–5 — avoids adding `react-router-dom` unnecessarily and preserves Figma Make compatibility.
   - Modularize `App.tsx` incrementally into `src/pages/*`, `src/components/*`, and `src/contexts/{AuthContext,WorkspaceContext}.tsx`.
5. **Loading, Error & Fallback States:**
   - Add React `ErrorBoundary` around page routes.
   - Distinguish: (a) loading skeleton, (b) `503` service/ML unavailable (`ml_runtime_available: false`), (c) offline demo fallback (explicit `"Demo data"` badge), (d) partial failure (e.g., Gemini fallback, `live_forecast` unavailable).
   - Never silently swap failed live calls for fake numbers.
6. **Data Fetching & Caching:**
   - Lightweight in-memory TTL cache (or `@tanstack/react-query` if team prefers — **optional**, not strictly required) keyed by `(endpoint, params, userId)`: `districts`/`crop-varieties`/`water/coverage` (`10 min`), `/ml/models` (`5 min`), `/weather/forecast` (`5 min`), `/farms` (invalidate on create).
7. **Charts:**
   - Fix `WeatherChart` SVG bug (`boundary === -1`) and reuse clean SVG components (no heavy library strictly required; or install `recharts` only if interactive multi-axis historical/SHAP charts become complex). Add a dedicated diverging horizontal SVG bar chart for SHAP drivers.
8. **Responsive & Accessibility:**
   - Preserve existing Figma Make design tokens, dark mode, skip link, focus rings, and mobile 5-tab bar. Add horizontal scroll wrappers for wide backend tables (varieties, telemetry, plan history) and responsive `min-w-0` guards.

---

## Part 5 — Phased Implementation Plan

*(Strictly preserves Figma Make visual design, `backend/` remains 100% untouched.)*

### Dependencies
- **Required new dependencies:** **None** (install existing `package.json` deps via `pnpm install` only).
- **Optional (only if approved):** `lucide-react` (not needed — inline `Icon` map already exists), `recharts` (not needed if extending existing SVG charts), `@tanstack/react-query` (optional caching ergonomics).

### Phases

1. **Phase 0 — Workspace Setup & Clean Extraction Baseline**
   - Run `pnpm install` in `frontend/` (generates `pnpm-lock.yaml`).
   - Add `frontend/.env.example` (and local `frontend/.env.local`).
   - Set dev server port `5173` (matches backend CORS). Keep `frontend/*.zip` untouched or gitignore them before committing.
2. **Phase 1 — Typed API Client & Modular Shell (No Visual Redesign)**
   - Create `src/lib/api/{client,types,v1,v2Auth,v2Geo,v2Farms,v2Planning,v2Scenarios,v2Alerts,v2Water}.ts`.
   - Create `src/contexts/{AuthContext,WorkspaceContext}.tsx` + `src/components/ErrorBoundary.tsx`.
   - Fix `App.tsx` global `districts` (33 from `/districts`), `crops` (5 from `/crop-varieties`), `water_source` (`VALID_WATER_SOURCES`), and `localStorage` prefs.
3. **Phase 2 — Core V1 Live Pages (Guest-Ready)**
   - Wire `Data & Sources` (`/health`, `/ml/models`, `/api/v2/water/coverage`, `/api/v2/economics/market-snapshot-info`).
   - Wire `Weather Intelligence` (`/weather`, `/weather/historical`, `/weather/forecast`, `/dry-spells`, `/api/v2/weather/monsoon-onset`, M6 water stations/telemetry with mandatory `data_type`), fixing `WeatherChart` `boundary === -1`.
   - Wire `Crop Calendar` (`/crop-stages`), `Model Explainability` (`/ml/models`, `/ml/predict-risk` + diverging SHAP chart), `Risk Assessment` (`/risk`, `/hybrid-risk`, `/ml/predict-risk`), and `Recommendations` (`/recommendations`, `/crop-varieties`).
   - Fix `Farm Analysis` (`/analyze` using `place`, LGD village autocomplete via `/api/v2/geo/villages`) and V1 `/alerts` adapter (`src/feeds.ts`).
4. **Phase 3 — V2 Authentication, Farms & Persistent Workspace**
   - Add Sign in / Register UI in `Settings` + profile modal.
   - Wire `POST /api/v2/farms`, `GET /api/v2/farms`, `GET /api/v2/farms/{id}/water-context` (keeping `district_station_coverage_available`, `nearby_station_available`, and `within_coverage_radius` visually distinct).
   - Wire M2 `SeasonPlanner` (`season-plan`, `reassess`, `history`, `tasks/{task_id}` PATCH, `optimize`).
5. **Phase 4 — M3 Simulation, Cost-Benefit & M4 Alerts / Inbox**
   - Wire `scenarios/analogs`, `scenarios/simulate` (preset + custom perturbations), `cost-benefit`.
   - Wire V2 `/alerts`, `/alerts/{id}/acknowledge`, `/notifications`, `/notifications/*/read`, `/notifications/read-all`, and `GET/PUT /notifications/preferences`.
6. **Phase 5 — M5 Web Push (Optional, HTTPS Origin Only)**
   - Add `public/sw.js`, explicit user-gesture permission button in `Settings`, `/push/vapid-public-key`, `/push/subscriptions` registration/revocation, and `/push/deliveries` status list.
7. **Phase 6 — Verification & Polish**
   - `pnpm run build` + `npx tsc --noEmit` + responsive checks (desktop `1440px`, tablet `768px`, mobile `390px`), light & dark mode, guest mode + authenticated JWT flow, offline/503 graceful degradation, and live E2E smoke test against `uvicorn app_v2:app --port 8000`.

### Exact File Changes Planned (Future Implementation — NOT Modified Today)
- **Modify:** `frontend/src/App.tsx` (split incrementally), `frontend/src/api.ts` (re-export/replace with modular client), `frontend/src/feeds.ts`, `frontend/src/planning.ts`, `frontend/src/demo.ts` (strictly fallback demo only), `frontend/vite.config.ts` (port `5173` / proxy note).
- **Create:** `frontend/.env.example`, `frontend/src/lib/api/*.ts`, `frontend/src/contexts/{AuthContext,WorkspaceContext}.tsx`, `frontend/src/components/{ErrorBoundary,ShapChart,AuthModal,WaterContextPanel}.tsx`, `frontend/src/pages/*.tsx` (10 extracted pages), and `frontend/public/sw.js` (Phase 5 only).
- **Backend changes required:** **None** for Phases 0–5 (optional future additive endpoints: `GET /api/v2/auth/me`, `PATCH/DELETE /api/v2/farms/{farm_id}`).

### Testing Strategy
- **Unit tests (Vitest or `tsc` + pure adapter tests):** V1/V2 payload adapters, water-source normalization, `WeatherChart` edge cases (`boundary === -1`), SHAP unit/sign rendering.
- **Integration / E2E smoke tests against live `app_v2:app`:** Guest V1 flow (`#dashboard`, `#analysis`, `#weather`, `#calendar`, `#risk`, `#alerts`, `#recommendations`, `#models`, `#sources`), Auth JWT flow (`register` → `create farm` → `water-context` → `reassess` → `simulate` → `cost-benefit` → `alerts` → `preferences` → `sign out`), `401`/`503`/offline degradation checks.
- **Build check:** `pnpm exec tsc --noEmit` and `pnpm run build` exit `0`.
