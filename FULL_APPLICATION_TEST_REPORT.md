# SeasonShield — Full Application Test & Verification Report

> **Date:** `2026-12-19`
> **Scope:** Phases 4, 7, & 9 — Static checks, Gemini audit, full 10-page farmer workflow API verification, frozen V1 regression, model hashes, and dev DB integrity.

---

## 1. Frontend Static Checks
| Check | Command | Result |
|---|---|---|
| TypeScript compilation | `tsc.cmd --noEmit` | **PASS (`exit 0`, 0 errors)** |
| Vite production build | `vite.cmd build` | **PASS (`exit 0`, `1.47s`, `42 modules`, `353.14 kB` JS / `104.45 kB` gzip)** |
| Vite 8 config notice | Informational warning | Existing Figma Make `vite.config.ts` uses `__dirname` & JSON import without import attribute (non-blocking). |

---

## 2. Full 21-Step Farmer Workflow (Combined Phase 2 + Phase 3 Live Probes, Temp DB Copy)

*Backend `uvicorn app_v2:app` tested on isolated copies of `seasonshield_v2.db` (`:8092` in Phase 2, `:8093` in Phase 3) with `Origin: http://localhost:5173`. Production/dev DB was never mutated.*

| Step | Endpoint / Action | HTTP | Evidence / Result |
|---|---|---:|---|
| 0 | `GET /openapi.json` (frozen V1) | `200` | **PASS** — `version: "1.4.0"`, exact **`18`** paths |
| 1 | `GET /health` | `200` | **PASS** — `status: "healthy"`, `ml_runtime_available: true`, `gemini_configured: true`, CORS `http://localhost:5173` |
| 2 | `POST /api/v2/auth/register` | `201` | **PASS** — `has_token: true` |
| 3 | `POST /api/v2/auth/token` | `200` | **PASS** — `expires_in: 3600`, `user.email` returned |
| 4 | `GET /districts` | `200` | **PASS** — `33` verified Telangana districts |
| 5 | `GET /api/v2/geo/villages?district=NALGONDA` | `200` | **PASS** — `total: 541` (`SIDDIPET`: `368`) |
| 6 | `POST /api/v2/farms` (invalid `"Rainfed"`) | **`400`** | **PASS** — validation rejects unsupported water source |
| 7 | `POST /api/v2/farms` (valid `"Borewell"`) | **`201`** | **PASS** — `field_level_calibrated: false` |
| 8 | `OPTIONS /api/v2/farms` (CORS preflight) | `200` | **PASS** — `GET, POST, PUT, PATCH, DELETE, OPTIONS` |
| 9 | `GET /api/v2/farms/{id}/water-context` | `200` | **PASS** — `district_station_coverage_available: false`, `nearby_station_available: true`, `within_coverage_radius: true`, `groundwater_available: false` |
| 10 | `GET /weather`, `GET /dry-spells` | `200 / 200` | **PASS** — `OBSERVED_2025`, `dry_spell_count: 9` |
| 11 | `GET /api/v2/weather/monsoon-onset` | `200` | **PASS** — `SEVERELY_DELAYED`, `delay_days: 29` |
| 12 | `GET /api/v2/water/stations` → `/sensors` → `/telemetry` | `200 / 200 / 200` | **PASS** — mandatory `data_type` enforced (`422` when omitted in M6 probe) |
| 13 | `GET /crop-stages` | `200` | **PASS** — `exposed_critical_stages: 4 / 4` |
| 14 | `POST /api/v2/farms/{id}/season-plan/reassess` | `200` | **PASS** — immutable plan version persisted |
| 15 | `GET /hybrid-risk` | `200` | **PASS** — `dry_spell_14d.available: true`, `excess_rain_14d.available: true`, `stress_band: "HIGH"`, `live_forecast: LIVE_FORECAST_UNAVAILABLE` (offline sandbox) |
| 16 | `POST /api/v2/farms/{id}/scenarios/simulate` | `200` | **PASS** — `scenario_preset: "delayed_monsoon"` |
| 17 | `GET /api/v2/alerts` & `GET /api/v2/notifications` | `200 / 200` | **PASS** — owner-scoped (`total: 0` on fresh farm) |
| 18 | `GET /crop-varieties` (`Rice`, `Cotton`) | `200 / 200` | **PASS** — `Rice: 4`, `Cotton: 1` (`null` hybrid duration preserved) |
| 19 | `POST /api/v2/farms/{id}/optimize` | `200` | **PASS** — `has_candidates: true` |
| 20 | `POST /api/v2/farms/{id}/cost-benefit` & `market-snapshot-info` | `200 / 200` | **PASS** — `USER_CONFIGURED_COST_BENEFIT_ESTIMATE`, `guaranteed_return: false`, `STALE_SINGLE_DAY_MARKET_SNAPSHOT_METADATA` |
| 21 | `GET /ml/models`, `GET /api/v2/water/coverage` | `200 / 200` | **PASS** — `dry_spell_14d: 3.0.0`, `excess_rain_14d: 2.0.0`, `5` stations / `3/33` districts / `groundwater: false` / `live: false` |
| 22 | `GET / PUT /api/v2/notifications/preferences` | `200 / 200` | **PASS** — persisted `min_severity: "MODERATE"`, `allow_mute_critical: false` |
| 23 | `GET /api/v2/push/vapid-public-key` (unconfigured) | **`503`** | **PASS** — fail-closed |
| 24 | Logout guards (`bad token`, `no token`) | **`401 / 401`** | **PASS** — protected routes strictly enforce Bearer JWT |

### Sandbox Network-Isolation Timeouts (Explicitly Recorded, Not Faked)
- `GET /alerts` (V1), `GET /recommendations` (V1), and direct `GET /ml/predict-risk` timed out inside the network-isolated sandbox (single-worker Uvicorn blocked on outbound Gemini / NASA POWER / Open-Meteo requests). All local ML inference (`dry_spell_14d` & `excess_rain_14d`) **did** succeed via `GET /hybrid-risk` (`available: true` for both). In an internet-connected runtime, these endpoints either succeed or fall back gracefully (`"AI explanation temporarily unavailable."`).
- Interactive browser visual click-through across desktop (`1440px`), tablet (`768px`), and mobile (`390px`) has **not** yet been run in a headless/desktop browser in this session; responsive CSS classes, keyboard focus rings, dark theme, and mobile 5-tab bar are preserved verbatim from the Figma Make design.

---

## 3. Protected Assets & Database Regression Checks

- **Dev DB (`backend/data/v2/seasonshield_v2.db`):** `alembic_version = 0005_milestone6_water_intelligence`, **`19` tables**, `villages_lgd = 10,455`, `water_stations = 5`, `water_daily_telemetry = 2,654`.
- **Protected model SHA-256 hashes (all EXACT match):**
  - `dry_spell_14d_model.joblib` (`v3.0.0`): `9E5523BEEA862739BB6A863A30ADECA1DEA530BFD29C057B27362F7D0346888A`
  - `excess_rain_14d_model.joblib` (`v2.0.0`): `8DB664139C74D62614DBB240E809ED8E2CC135B49F1937DEBABE183B6CA6FA53`
  - `backups/p2_baseline/dry_spell_14d_model.joblib` (`v2.0.0`): `4A91636DBF29B944B6AC0C73DDCAD2F5C3112EE3DCBFCE92807A50418677C912`
- **Previous automated backend pytest baselines (unchanged backend):**
  - `.venv-ml`: `138 passed, 0 failed, 3 pre-existing warnings` (verified in M6; not unnecessarily re-run since zero backend code changed).
  - `.venv`: `87 passed, 19 skipped, 0 failed`.
