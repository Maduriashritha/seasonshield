# SeasonShield — Location-Specific Data Accuracy Audit & Fix Report

> **Date:** `2026-12-19`
> **Severity:** Critical agricultural data correctness issue (diagnosed via full Frontend → Context → API → Service → DB trace)
> **Backend / Frozen V1:** **`0` backend files modified.** All 3 protected ML model SHA-256 hashes exact match. Nothing staged, committed, or pushed.

---

## 1. Root Causes Identified

### Verified Frontend Root Causes (Fixed)
1. **IMD ↔ LGD District Name Mismatch (`8 / 33` districts failed lookup):**
   - `GET /districts` (IMD CSV) uses abbreviated/alternate spellings while `villages_lgd` (LGD shapefile) uses official LGD names:
     - `B. KOTHAGUDEM` → `BHADRADRI KOTHAGUDEM`
     - `J. BHUPALPALLY` → `JAYASHANKAR BHUPALPALLI`
     - `JANGAON` → `JANGOAN`
     - `KUMARAM BHEEM` → `KUMURAM BHEEM`
     - `M. MALKAJGIRI` → `MEDCHAL_MALKAJGIRI`
     - `PEDDAPALLE` → `PEDDAPALLI`
     - `RANGAREDDY` → `RANGA REDDY`
     - `Y. BHUVANAGIRI` → `YADADRI BHUVANAGIRI`
   - Selecting any of those 8 districts returned **`0` villages** from `GET /api/v2/geo/villages?district=...` and triggered `Coordinates unavailable`.
2. **`category=RURAL` Default Excluded `HYDERABAD` (`0` RURAL, `17` URBAN polygons):**
   - `useResolvedCoords` and `FarmAnalysisPage` omitted `category=ALL`, so **Hyderabad always returned `0` villages** and failed coordinate resolution.
3. **Stale `workspace.farm` Leaked Across District Changes:**
   - Changing the top-bar district dropdown cleared `village`, `latitude`, and `longitude` in local `context`, **but `WorkspaceContext.setDistrict()` never cleared `farm`**. All 6 farm-bound V2 views (`season-plan`, `tasks`, `scenarios/*`, `v2 alerts`, `water-context`, `optimize`, `cost-benefit`) continued querying the previous saved farm's ID after switching districts.
4. **Transient Demo Coords & Legacy Nalgonda Fallback:**
   - `useResolvedCoords` transiently returned hardcoded 5-district `demo.ts` coordinates while waiting for LGD lookup, causing double requests with wrong initial coordinates (`WARANGAL`, `KARIMNAGAR`, `KHAMMAM`).
   - Unused legacy `Analysis` component in `App.tsx:293` contained `?? districts[0]` (silently falling back to Nalgonda); `buildInspectorQuery()` used only the 5-district `resolveCoords` map; `DashboardPage` did not display `coordError`.
5. **Uncovered Water Station Ambiguity (`WeatherIntelligencePage`):**
   - For uncovered districts (`30/33`), the notice text did not explicitly say `"Data unavailable for <district>"` or warn that selecting a station shows external-district records. Switching into a covered district (`KARIMNAGAR`, `NIRMAL`, `NIZAMABAD`) did not automatically jump to that district's station.

### Checked & Cleared (NOT Bugs — Genuine Source Data Resolution / Seasonality)
- **Backend hardcoded Nalgonda defaults:** **`0` found** across `backend/*.py`, `backend/services/*.py`, and `backend/v2/**/*.py`.
- **ML `dry_spell_14d` values seeming close on `2026-12-14` (`0.9027–0.9402`):** **Genuine Telangana dry winter season!** Re-tested on `2025-07-20` (monsoon): `WARANGAL = 0.1185`, `NALGONDA = 0.1332`, `ADILABAD = 0.1858`, `HYDERABAD = 0.1943` (clearly distinct). Added a seasonal note on [ModelExplainabilityPage.tsx](./frontend/src/pages/ModelExplainabilityPage.tsx).
- **Hyd / Medchal-Malkajgiri sharing `1103.5 mm`:** Both centroids fall inside the same **`0.25°` (~25 km) IMD grid cell `[17.5, 78.5]`** and share the nearest `HYDERABAD` NASA POWER ML reference point (`2.5 km` vs `14.3 km`).
- **Market prices (`Rice` → `0` rows):** `telangana_market_prices.csv` (`460` rows, `18/12/2026`) uses **`'Paddy(Common)'`** and **`'Paddy(Fine/Superfine/Grade A)'`**, not `'Rice'`. Cotton returns `26` rows (`Cotton` + `Cotton Seed`).

---

## 2. Was Nalgonda Hardcoded?
- **Initial default only:** `WorkspaceContext.tsx:79` uses `'Nalgonda'` strictly as the initial default when `localStorage` is empty (now normalized immediately to `'NALGONDA'` from `/districts`).
- **Silent fallback removed:** Removed `?? districts[0]` from legacy `Analysis` in `App.tsx`, removed transient `demo.ts` fallback coordinates during live API mode in `useResolvedCoords`, and cleared stale `workspace.farm` whenever switching districts.

---

## 3. Exact Code Changes (Frontend Only)
- **Created:** [locations.ts](./frontend/src/lib/locations.ts) — canonical `IMD_TO_LGD_DISTRICT` map, `toLgdDistrictName()`, `matchDistrictOption()`, `districtsEqual()`.
- **Updated:**
  - [liveData.ts](./frontend/src/lib/liveData.ts) — `useResolvedCoords` queries `category=ALL` using `toLgdDistrictName()`, never fires wrong transient `demo.ts` coordinates in live mode, and surfaces explicit `"Data unavailable"` errors.
  - [WorkspaceContext.tsx](./frontend/src/contexts/WorkspaceContext.tsx) — normalizes initial district to `/districts` list; clears stale `farm` and `village` when switching districts via `districtsEqual()`.
  - [FarmAnalysisPage.tsx](./frontend/src/pages/FarmAnalysisPage.tsx) — syncs form draft with global context changes; queries `toLgdDistrictName(draft.district)` with `category=ALL`.
  - [DashboardPage.tsx](./frontend/src/pages/DashboardPage.tsx) — renders explicit `coordError` / `resolving` states instead of silent `—`.
  - [WeatherIntelligencePage.tsx](./frontend/src/pages/WeatherIntelligencePage.tsx) — auto-switches to matching station when entering a covered district; clarifies `"Data unavailable for <district>"` on uncovered districts.
  - [ModelExplainabilityPage.tsx](./frontend/src/pages/ModelExplainabilityPage.tsx) — adds dry-season note explaining high winter `dry_spell_14d` probabilities.
  - [App.tsx](./frontend/src/App.tsx) — passes live `resolvedCoords` to `ApiInspector`, syncs normalized `workspace.district`, removes `?? districts[0]` fallback.

---

## 4. Before-and-After Verification (Real Headless Chrome on `http://localhost:5173`)

### All 33 IMD → LGD District Mapping Check
- **`RESOLVED: 33 / 33` · `MISSING: 0`**

### Controlled 7-District + Round-Trip Chrome Regression Test

| Switch Target | BEFORE Fix (`cdp_loc.mjs`) | AFTER Fix (`task-1663`) | IMD 2025 Rain | Ref District |
|---|---|---|---|---|
| `NALGONDA` | `16.6632, 79.5078` | `16.6632, 79.5078` (`ok`) | `827.6 mm` | `NALGONDA (50.7 km)` |
| `HYDERABAD` | **`ERROR: Coordinates unavailable`** | `17.3850, 78.5099` (`category=ALL`) | `1103.5 mm` | `HYDERABAD (2.5 km)` |
| `M. MALKAJGIRI` | **`ERROR: Coordinates unavailable`** | `17.5096, 78.5183` (`MEDCHAL_MALKAJGIRI`) | `1103.5 mm`* | `HYDERABAD (14.3 km)` |
| `WARANGAL` | Wrong initial req `17.9689, 79.5941` | Exact LGD `17.8948, 79.8573` | `1895.6 mm` | `WARANGAL (29 km)` |
| `KARIMNAGAR` | Wrong initial req `18.4386, 79.1288` | Exact LGD `18.2073, 79.2345` | `1371.1 mm` | `KARIMNAGAR (28 km)` |
| `KHAMMAM` | Wrong initial req `17.2473, 80.1514` | Exact LGD `17.0038, 80.3025` | `1550.8 mm` | `KHAMMAM (31.5 km)` |
| `ADILABAD` | `19.5771, 78.5778` | Exact LGD `19.6710, 78.5772` | `1643.2 mm` | `ADILABAD (4.8 km)` |
| `NALGONDA` (return) | `827.6 mm` | **`827.6 mm`** (exact original) | `827.6 mm` | `NALGONDA (50.7 km)` |

*(\*Legitimately shares `0.25°` IMD grid cell `[17.5, 78.5]` with neighboring Hyderabad.)*

---

## 5. District-Wise Data Coverage Summary
- **IMD 2025 Rainfall (`0.25°` ~25 km):** `33 / 33` districts.
- **LGD Village/Urban Geometry (`10,455` polygons):** `33 / 33` districts (via `category=ALL` + IMD→LGD map).
- **SoilGrids v2 (non-lab district rural proxy):** **`11` districts** (`ADILABAD`, `BHADRADRI KOTHAGUDEM`, `JOGULAMBA GADWAL`, `KARIMNAGAR`, `KHAMMAM`, `MAHABUBNAGAR`, `MEDAK`, `NALGONDA`, `NIZAMABAD`, `RANGA REDDY`, `WARANGAL`); **`1` urban masked** (`HYDERABAD`); **`21` not sampled** (`UNAVAILABLE_NOT_SAMPLED`).
- **ML Models (`12` district reference points):** `12` representative points mapped by nearest distance (`field_level_calibrated: false`).
- **NHP Surface-Water Telemetry (non-live Mar–Aug 2026 snapshot):** **`5` stations / `3` districts** (`KARIMNAGAR`, `NIRMAL`, `NIZAMABAD`); **`30` districts uncovered**.
- **Groundwater:** **`0` records** (`groundwater_available: false`).

---

## 6. Build, Regression & Protected Asset Verification
- `tsc --noEmit`: **PASS (`exit 0`, 0 errors)**
- `vite build`: **PASS (`exit 0`, `398 ms`, `43 modules`)**
- **10-page Chrome regression (`task-1664`):** See final response summary (completed with live servers running on `:8000` and `:5173`).
- **Backend untouched:** `git diff --stat -- backend/` shows only pre-existing M6 edits (`backend/app_v2.py` `+2`, `backend/v2/db/models.py` `+93`).
- **Protected model SHA-256 hashes:** All **3/3 EXACT match**.
- **Git staged changes:** **None.**
