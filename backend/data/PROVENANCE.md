# SeasonShield Dataset Provenance & Quality Register

All original files under `backend/data/` and `backend/data/processed/` are **preserved untouched**. New enriched or cached datasets are stored separately under `backend/data/enriched/` and `backend/data/cache/`.

## 1. Active Runtime Datasets

| File | Source | Coverage | Rows × Cols | Quality Status | Notes |
|---|---|---|---|---|---|
| `processed/telangana_gridded_rainfall_2025.csv` | IMD 0.25° gridded rainfall (`RF25_ind2025_rfp25.csv`) | `2025-01-01` to `2025-12-31`, 362 grid cells (`15.5–20.0°N`, `77.0–81.75°E`) | `132,130 × 4` | Clean (0 nulls, 0 dupes, 0 negatives, 0 `-999` sentinels) | Primary offline observed rainfall source. Unclipped bounding box (includes adjacent border cells). |
| `processed/crop_varieties_clean.csv` | PJTSAU official variety pages & seasonal agro-advisories | 14 Telangana Kharif varieties across 5 crops | `14 × 10` | `duration_days` is 100% null in original file | Preserved untouched; enriched at read time by `enriched/crop_varieties_verified.json`. |
| `enriched/crop_varieties_verified.json` | PJTSAU / ICAR / ICRISAT published references | Same 14 varieties | 14 records | Verified with explicit `duration_confidence` labels | Cotton hybrid intentionally left `null` (varies by hybrid). Never fabricated. |
| `processed/telangana_district_rainfall.csv` | IMD district-wise daily rainfall | `2026-08-19` to `2026-12-18`, 33 Telangana districts | `3,993 × 22` | 0 nulls/dupes/negatives; missing `2026-10-31` | Used for verified Telangana district listing (`/villages` & `/districts`). Contains messy headers/`\r` in original CSV. |

## 2. Live / Cached External Weather Sources (P1)

| Source | Endpoint Type | Data Classification | Variables Fetched | Cache Location |
|---|---|---|---|---|
| **NASA POWER** (Primary historical) | `https://power.larc.nasa.gov/api/temporal/daily/point` (Community: `AG`) | `HISTORICAL_NASA_POWER` | `PRECTOTCORR` (mm), `T2M_MAX`, `T2M_MIN` (°C), `RH2M` (%), `ALLSKY_SFC_SW_DWN` (MJ/m²/day) | `backend/data/cache/nasa_power_*.json` |
| **Open-Meteo** (Complementary historical & forecast) | `https://archive-api.open-meteo.com/v1/archive` & `https://api.open-meteo.com/v1/forecast` | `HISTORICAL_OPEN_METEO` / `LIVE_FORECAST_OPEN_METEO` | `precipitation_sum` (mm), `temperature_2m_max/min` (°C), `et0_fao_evapotranspiration` (mm) | `backend/data/cache/open_meteo_*.json` |

- Sentinel missing values (`-999`, `-99`, `null`, `NaN`) are strictly converted to `None` / dropped when computing aggregates, never silently treated as `0 mm`.
- Duplicate dates are deduplicated before storage and analysis.
- When external APIs are unavailable (offline, timeout, HTTP 429/5xx), the service falls back gracefully to cached data or clearly labeled local `OBSERVED_2025` IMD data rather than inventing observations.

## 3. Preserved Legacy / Unused Datasets (Documented Known Issues)

| File | Size | Status & Known Issues |
|---|---:|---|
| `RF25_ind2025_rfp25.csv` | 48.8 MB | Full-India 2025 source CSV (`1,811,860` rows, 0 nulls in `RAINFALL_mm`). |
| `RF25_ind2024_rfp25.csv` | 0 B | Empty placeholder file (corrupted/incomplete download). Preserved, not used. |
| `rainfall_districtwise_daily_imd.csv` | 14.4 MB | All-India raw source for `telangana_district_rainfall.csv`. |
| `rainfall_statewise_daily_imd.csv` / `processed/telangana_state_rainfall.csv` | 841 KB / 21.7 KB | Missing `2026-10-31` and `2026-12-08` in Telangana subset. |
| `rainfall_manual_daily_telangana-sw_ap_1991_2020.csv` / `processed/manual_rainfall_clean.csv` | 129–133 KB | Filename says `1991_2020`, actual span `2002-08-01` to `2015-09-29`, only 2 Khammam stations (pre-bifurcation `Andhra Pradesh`). **Minimum rainfall = 0.2 mm** (zero-rain days omitted → unsuitable for dry-spell detection). |
| `gwl_manual_quarterly_telangana_gw_ts_2026_2030.csv` | 243 B | Header-only (`0` data rows). Not used. |
| `water_level_and_dicharge_scada_hourly_telangana_2026.csv` / `processed/telangana_water_data.csv` | 162–164 MB | `627,633` rows across 5 stations / 3 districts; **90.0% (`564,927` rows) duplicated** on core timestamp/station/parameter keys; mixed units (`cusec`, `mm`, `m`, `ft`, `m3/sec`). Processed file is an unfiltered copy of raw. |
| `9ef84268-d588-465a-a308-a864a43d0070.csv` / `processed/telangana_market_prices.csv` | 1.7 MB / 47 KB | Single-day Agmarknet snapshot (`2026-12-18` only; `460` Telangana rows across 90 commodities / 29 districts). Reference only, not time-series. |
| `telangana_crop_varieties_cultivation.{csv,json,xlsx}` | 8–11 KB | Original raw PJTSAU exports. Preserved untouched. |
| `TELANGANA/TELANGANA.*` | ~44.1 MB | Telangana boundary shapefile bundle. Not yet clipped in runtime ETL. |

## 4. Known Domain Data Gaps
- No bundled **district crop-yield** ground truth dataset yet (required before training supervised yield-loss ML in P2; no direct keyless REST/CSV endpoint exists for post-2014 Telangana district-level Kharif yields without portal login/API key). Supervised yield-loss modeling is explicitly deferred.
- `models/profiles.py` contains `VILLAGE_PROFILES` labeled as simulated demo assumptions; they are **not** served as verified village measurements.

## 5. P2 ML Multi-District Datasets & Trained Model Artifacts

All P2 ML datasets are stored separately under `backend/data/ml/` (manifest: `backend/data/ml/acquisition_manifest.json`). Original P0/P1 datasets remain untouched.

| File | Source | Coverage | Rows × Cols | Quality Status | Notes |
|---|---|---|---|---|---|
| `ml/nasa_power_telangana_12districts_2010_2025.csv` | NASA POWER Daily Point API (Community: `AG`) | `2010-01-01` to `2025-12-31`, 12 districts | `70,128 × 10` | Clean (0 nulls, 0 dupes) | Primary daily rainfall, temp, RH, and solar input for ML features and forward targets. |
| `ml/open_meteo_telangana_12districts_2016_2025.csv` | Open-Meteo Historical Weather API (ERA5) | `2016-01-01` to `2025-12-31`, 12 districts | `43,836 × 6` | Clean (0 nulls, 0 dupes) | Provides FAO-56 `om_et0_mm`. **Coverage gap:** 2010–2015 has no ET0 rows and is median-imputed during training. |
| `ml/soilgrids_telangana_12districts.csv` | ISRIC SoilGrids v2 REST API (`0-5cm`, `5-15cm` mean) | 12 districts | `12 × 16` | **Sparse (11/12 districts null)** | Only `RANGAREDDY` returned non-null values (HTTP 200 with empty/masked pixels on the other 11 headquarters coordinates). Excluded by the `>= 80%` non-null filter in `backend/ml/features.py`, so **0 soil features** are used in current trained models. |

### Trained Model Artifacts (`backend/models/ml/`)
- Report: `training_report.json` (model version `2.0.0`, trained `2026-12-18T19:34:19Z` in `.venv-ml`, Python `3.12.14`, 30 features, 26,304 Kharif rows across 12 districts).
- Validation protocol: Train `2010–2021` (19,728 rows), Validation `2022–2023` (3,288 rows), Untouched Test `2024–2025` (3,288 rows), 4-fold spatial `GroupKFold` by district (`2010–2023`), SHAP `TreeExplainer`.
- Models benchmarked per target: `seasonshield_rule_baseline`, `dummy_prior`, `logistic_regression`, `random_forest`, `xgboost`, `lightgbm`, `flaml_automl`.
- `dry_spell_14d_model.joblib`: selected `flaml_automl` (`lgbm`, uncalibrated, threshold `0.325`). Val PR-AUC `0.6680`, Test PR-AUC `0.2859` vs Rule `0.2227` / Dummy `0.2302` / LogReg `0.3007`; Test Brier `0.1807`; 4-fold spatial mean PR-AUC `0.5993`.
- `excess_rain_14d_model.joblib`: selected `flaml_automl` (`extra_tree`, `n_estimators=4`, `max_leaves=5`, uncalibrated, threshold `0.075`). Val PR-AUC `0.5060`, Test PR-AUC `0.1287` vs Rule `0.0948` / Dummy `0.0721` / Random Forest `0.2006`; Test Brier `0.0670`; 4-fold spatial mean PR-AUC `0.1571`.
- Note: Both targets exhibit notable 2022–2023 → 2024–2025 temporal shift; `excess_rain_14d` in particular uses a very small 4-tree `extra_tree` ensemble chosen on validation PR-AUC. Predictions are strictly labeled `ML_PROBABILISTIC_PREDICTION` and not crop yield-loss forecasts.
