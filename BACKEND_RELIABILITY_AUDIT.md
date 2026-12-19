# SeasonShield Backend Reliability Audit

> **Audit Mode:** Strictly **READ-ONLY** — zero production code, ML models, API contracts, datasets, or P0–P4 artifacts were modified.
> **Base commit:** `0591219` (`master`, clean working tree before this document)
> **Production model SHA-256 verified unchanged:**
> - `dry_spell_14d_model.joblib` (`v3.0.0`): `9e5523beea862739bb6a863a30adeca1dea530bfd29c057b27362f7d0346888a`
> - `excess_rain_14d_model.joblib` (`v2.0.0`): `8db664139c74d62614dbb240e809ed8e2cc135b49f1937debabe183b6ca6fa53`

---

## 1. Architecture Overview

FastAPI service ([backend/main.py](backend/main.py), `v1.4.0`) serving **16 GET routes** across 5 tags, designed to run cleanly in two isolated Python environments:
- **`.venv-ml` (Python `3.12.14`):** Full stack including `scikit-learn`, `xgboost`, `lightgbm`, `flaml`, `shap`, and `joblib`.
- **`.venv` (Python `3.14.7`):** Core FastAPI/pandas backend with graceful ML degradation (`available: false`, zero startup crashes).

### Request Flow Trace
| Route Group | Entrypoint → Services → Data/External Dependencies |
|---|---|
| System (`/`, `/health`) | `main.py` → `RAINFALL_FILE.exists()`, `gemini_service.is_gemini_configured()` |
| Reference (`/districts`, `/villages`, `/crop-varieties`) | `main.py` → `crop_varieties.py` (`@lru_cache`) → `processed/crop_varieties_clean.csv`, `enriched/crop_varieties_verified.json`, `processed/telangana_district_rainfall.csv` |
| Location (`/location`) | `main.py` → `location_service.py` (`@lru_cache`) → OSM Nominatim |
| Weather (`/weather`, `/weather/historical`, `/weather/forecast`) | `main.py` → `weather_data.py` (`@lru_cache`, 50 km IMD grid guard) or `historical_weather.py` (file cache → NASA POWER → stale cache → Open-Meteo Archive → IMD 2025 fallback) |
| Risk & Advisories (`/dry-spells`, `/crop-stages`, `/risk`, `/alerts`, `/recommendations`, `/analyze`) | `main.py` → `weather_data.py` → `dry_spell_analysis.py` → `crop_stage_analysis.py` → `alert_engine.py` → `gemini_service.py` (batched, retried, `OrderedDict` cache) → `recommendation_engine.py` → `crop_varieties.py` |
| ML Intelligence (`/ml/models`, `/ml/predict-risk`, `/hybrid-risk`) | `main.py` → `ml_service.py` (`@lru_cache` bundles + `_TREE_EXPLAINER_CACHE`) → NASA POWER / Open-Meteo ET0 / local CSV snapshots → `ml/features.py` → `dry_spell_14d` (`v3.0.0`, `LinearLogOddsExact`) & `excess_rain_14d` (`v2.0.0`, cached `TreeExplainer`) |

---

## 2. Existing Backend Strengths
1. **Strong input validation baseline:** FastAPI `Query` constraints (`ge/le/gt`, ISO regex) + `validate_coordinates` + `normalize_crop_name` correctly reject `NaN`/`Inf` acreage (`422`), `Inf` lat (`422`), invalid calendar dates like `2025-02-30` / `2025-13-45` (`400`), unsupported crops/water sources (`400`), and blank crops (`400`).
2. **Safe error mapping (`main.py:67-83`):** `_handle_service_error` maps `ValueError → 400`, `FileNotFoundError → 503`, unhandled errors → sanitized `500` (no filesystem path leaks or tracebacks).
3. **Graceful ML degradation:** `.venv` (Python `3.14.7`) runs cleanly with zero ML libraries installed and returns structured `available: false` payloads.
4. **Honest provenance separation:** Clear `data_type` markers distinguish `OBSERVED_2025`, `HISTORICAL_NASA_POWER`, `LIVE_FORECAST_OPEN_METEO`, `SINGLE_YEAR_HEURISTIC_SIMULATION`, and `ML_PROBABILISTIC_PREDICTION`.
5. **Secrets hygiene:** `backend/.env` is **not** tracked in git (`git ls-files` returned empty); `gemini_service.py` lazy-loads the client and redacts `GEMINI_API_KEY` from error strings.
6. **Good CORS guard:** `ALLOW_CREDENTIALS = "*" not in ALLOWED_ORIGINS` prevents unsafe wildcard + credentials combinations.
7. **Mathematically exact explainability:** `dry_spell_14d` uses `LinearLogOddsExact` (`0.0` reconstruction error) and `excess_rain_14d` uses a cached `TreeExplainer` (`0.0` reconstruction error).
8. **Resilient weather & Gemini clients:** Retries via `tenacity` on transient `429/5xx`/timeouts, batched Gemini explanations, explicit `-999/-99` NASA sentinel cleaning, and zero-placeholder `/villages`.

---

## 3. Identified Problems (Evidence-Backed)

> **Critical issues found:** **`0`** — no remote code execution, secret leakage, broken startup, or data-corrupting crash exists in the current backend.

### Summary Table
| ID | Severity | Area | Location | Problem |
|---|---|---|---|---|
| **H-1** | **High** | Data Integrity / Validation | `services/ml_service.py:152-157, 202-207` | Silent `as_of_date` substitution (`1990-01-01` & `2099-01-01` return `HTTP 200` with `2025-12-31`!) and live NASA calls for future dates |
| **H-2** | **High** | Validation / Consistency | `services/ml_service.py:351`, `services/historical_weather.py:351` | Missing Telangana 50 km region guard on `/ml/predict-risk` & `/weather/forecast` (unlike other endpoints) |
| **H-3** | **High** | Concurrency / Thread Safety | `services/gemini_service.py:27-28, 45-56, 78-89`, `services/ml_service.py:44, 289-293` | Unlocked mutable globals (`OrderedDict` cache, lazy `_client`, `_TREE_EXPLAINER_CACHE`) inside FastAPI's multi-threaded sync pool |
| **H-4** | **High** | Performance / I/O | `services/ml_service.py:134, 197, 216, 467-468` | Reloads multi-MB CSV snapshots from disk on **every** offline inference (`5.8 MB` NASA + `4.2 MB` ET0) and `/hybrid-risk` runs the entire fetch + feature pipeline **twice** |
| **H-5** | **High** | Cache Reliability | `services/historical_weather.py:82-88, 420-425` | Non-atomic cache writes (risk of truncated JSON on concurrent write/crash) + unbounded stale-cache age (`max_age_seconds=0`) |
| **M-1** | **Medium** | HTTP Semantics | `main.py:171-175, 367-371`, `services/location_service.py:62-67` | Geocoding outages/403/timeouts return `HTTP 404 Not Found` instead of `503 Service Unavailable`; `None` misses are cached indefinitely; no 1 req/s Nominatim rate limit |
| **M-2** | **Medium** | Resilience / Latency | `services/historical_weather.py:99, 249-294` | New `httpx.get()` TCP/TLS connection per call (no pooled client); `20s × 3 retries` can stall sync worker threads `~66s` (multiplied inside `/hybrid-risk`) |
| **M-3** | **Medium** | Security / Abuse Guard | `main.py` (`requirements.txt:32`) | Zero HTTP rate limiting on Gemini/Nominatim/external-API routes; missing basic security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`) |
| **M-4** | **Medium** | Dependency Compatibility | `requirements.txt`, `.venv` vs `.venv-ml` | Unbounded upper pins caused **major version drift**: `pandas` **`3.1.2`** (`.venv`) vs **`2.3.3`** (`.venv-ml`), `numpy` `2.5.5` vs `2.2.6`, `google-genai` `3.11.1` vs `3.12.0` |
| **M-5** | **Medium** | Error Handling / Gemini | `services/gemini_service.py:23, 92-98, 203-211, 222` | One malformed batch `id` aborts the entire batch; single-call path doesn't guard `response.text is None`; `_sanitize_error` misses URL-encoded/alternate `key=...`; hardcoded default model `gemini-3.5-flash-lite` |
| **M-6** | **Medium** | Metadata / Docstring Drift | `main.py:53, 449`, `services/ml_service.py:123, 131, 406` | `/ml/models` top-level `model_version` shows `"2.0.0"` despite `dry_spell_14d` being `"3.0.0"`; docstrings claim `"SoilGrids data"` is used (0 soil features used); `ml_service.py:131` still points at sparse P2 SoilGrids CSV |
| **M-7** | **Medium** | Observability / Health | `main.py:95-103`, `services/recommendation_engine.py:161-162` | `/health` checks only `RAINFALL_FILE` (ignores other CSVs, ML artifacts, ML runtime, cache writability); bare `except Exception` in `recommendation_engine.py` silently swallows variety-load failures |
| **L-1** | **Low** | Response Consistency | `services/weather_data.py:165`, `services/dry_spell_analysis.py:92`, `services/ml_service.py:409` | Minor rounding/naming differences (`grid_location` vs unrounded `location` vs `round(lat, 4)` `location`) |
| **L-2** | **Low** | Observability | `main.py`, `services/ml_service.py:398`, `services/gemini_service.py` | No `X-Request-ID` / structured logs; `inference_ms` lumps network/CSV I/O with model + SHAP time; no Gemini cache hit/miss logging |
| **L-3** | **Low** | Warnings / Test Gaps | `tests/`, `services/ml_service.py` | P2 rollback `LGBMClassifier` emits sklearn feature-name `UserWarning`; missing edge-case tests listed in Section 5 |

---

## 4. Detailed Evidence & Recommended Fixes

### H-1: Silent `as_of_date` Substitution (`backend/services/ml_service.py:152-157, 202-207`)
- **Live read-only proof:**
  - `GET /ml/predict-risk?latitude=17.5&longitude=78.5&as_of_date=2099-01-01` → attempted live NASA POWER request for `20981117–20990101`, failed with `403`, then returned **`HTTP 200`** with `effective_as_of_date: "2025-12-31"`.
  - `GET /ml/predict-risk?latitude=17.5&longitude=78.5&as_of_date=1990-01-01` → returned **`HTTP 200`** with `effective_as_of_date: "2025-12-31"`.
- **Root cause:** `if len(sub) < 30: sub = snap[...].copy()` silently replaces out-of-range dates with the latest row instead of raising `ValueError`.
- **Recommended fix:** Reject future `as_of_date > utc_today` with `ValueError` (`400`); in local snapshot fallback, raise `ValueError` if fewer than 30 trailing rows exist on/before `as_of_date` rather than substituting `2025-12-31`; add additive `staleness_days` metadata when `as_of_date=None` falls back to snapshot.
- **Expected impact:** Eliminates silent wrong-date predictions and prevents pointless external API calls for future dates.

### H-2: Missing Telangana Region Guard (`backend/services/ml_service.py:351`, `backend/services/historical_weather.py:351`)
- **Evidence:** Both endpoints call `validate_coordinates` (global `[-90,90] × [-180,180]`), whereas `/weather`, `/dry-spells`, `/crop-stages`, `/risk`, `/alerts`, `/recommendations`, and `/hybrid-risk` enforce `MAX_GRID_DISTANCE_KM = 50.0` via `_find_nearest_grid_cell`.
- **Recommended fix:** Call the existing Telangana grid distance check (or add a lightweight bounding check helper reusing `MAX_GRID_DISTANCE_KM`) in `predict_weather_risk` so out-of-region coordinates consistently return `HTTP 400`. (For `/weather/forecast`, confirm whether global forecast is intentional; if not, apply the same guard.)
- **Expected impact:** Consistent geographic error contract; prevents Delhi/ocean coordinates from silently borrowing `ADILABAD`/`JOGULAMBA GADWAL` features.

### H-3: Thread-Safety of Mutable Globals (`backend/services/gemini_service.py:27-28, 45-89`, `backend/services/ml_service.py:44, 289-293`)
- **Evidence:** FastAPI executes sync `def` route handlers concurrently in AnyIO's threadpool. `_explanation_cache` (`OrderedDict.move_to_end`/`popitem`), `_client` initialization, and `_TREE_EXPLAINER_CACHE` mutate without locks.
- **Recommended fix:** Add module-level `threading.Lock()` guarding `_get_client()`, `_cache_get()`/`_cache_set()`, and `_TREE_EXPLAINER_CACHE` lookup/insertion (keep cache bounded via `OrderedDict` or `@lru_cache`).
- **Expected impact:** Eliminates intermittent race crashes under concurrent load with negligible overhead (`< 0.01 ms`).

### H-4: Repeated Multi-MB CSV Reloads & Duplicate Work in `/hybrid-risk` (`backend/services/ml_service.py:134, 197, 216, 451-468`)
- **Evidence:**
  - `nasa_power_telangana_12districts_2010_2025.csv` (`5.80 MB`), `open_meteo_et0_2010_2025_p3.csv` (`4.23 MB`), and `soilgrids_telangana_12districts.csv` (`944 B`) are re-parsed with `pd.read_csv()` on **every** offline call.
  - `compute_hybrid_risk` calls `predict_weather_risk` twice (`dry_spell_14d`, `excess_rain_14d`), fetching/loading weather and running `build_feature_matrix` **2× per request**.
  - `main.py:/analyze` triggers `detect_dry_spells` redundantly (`analyze` → `detect_dry_spells` → `generate_alerts` → `analyze_crop_stage_risk` → `detect_dry_spells`).
- **Recommended fix:**
  1. Cache loaded ML snapshot DataFrames once in memory with `@lru_cache(maxsize=1)` (same pattern already used in `weather_data.py:67`).
  2. Add an internal `_build_point_features(lat, lon, as_of_date)` helper reused by both targets inside `compute_hybrid_risk`.
- **Expected impact:** Cuts offline `/ml/predict-risk` warm latency from **~186–205 ms → ~5–15 ms** (`>10×` faster) and halves network/CPU cost of `/hybrid-risk`.

### H-5: Non-Atomic Cache Writes & Unbounded Stale Fallback (`backend/services/historical_weather.py:82-88, 420-425`)
- **Evidence:** `_write_cache` overwrites the target JSON file in-place (`open("w")`). A concurrent reader or abrupt kill produces truncated JSON. `_read_cache(cpath, max_age_seconds=0)` serves arbitrarily stale files forever.
- **Recommended fix:** Write to a temp file in `CACHE_DIR` (`tempfile.NamedTemporaryFile(dir=CACHE_DIR, delete=False)`) then `os.replace(tmp, path)`. Optionally cap stale fallback age (e.g., 180 days) and report `cache_age_seconds`.
- **Expected impact:** Eliminates cache corruption under concurrency while keeping offline resilience.

### M-1: Geocoding Error Semantics & Poisoned `None` Cache (`backend/main.py:171-175, 367-371`, `backend/services/location_service.py:12-28, 62-67`)
- **Evidence (confirmed in live probe):** Nominatim `HTTP 403` produced `{"success": False, "message": "Location service is temporarily unavailable."}` which `main.py` converted to **`HTTP 404 Not Found`** instead of `503`. Also `@lru_cache` caches `None` permanently and does not catch `OSError`/SSL exceptions or pace requests to OSM's 1 req/s limit.
- **Recommended fix:** Add an error-type field (`error_type: "NOT_FOUND" | "UNAVAILABLE" | "INVALID"`) so `main.py` returns `404` vs `503` accurately; bypass caching on `None`/transient errors; add a lightweight per-process 1s throttle lock around Nominatim calls.
- **Expected impact:** Accurate HTTP status codes, prevents transient outages from permanently poisoning lookups, and avoids Nominatim IP blocks.

### M-2: `httpx` Connection Pooling & Worst-Case Timeout Budget (`backend/services/historical_weather.py:97-109`)
- **Evidence:** Calling `httpx.get(...)` opens a fresh TLS session per call; `20s × 3 retries` + backoff can tie up a FastAPI worker thread for `>60s` (multiplied inside `/hybrid-risk`).
- **Recommended fix:** Use a shared lazy `httpx.Client(timeout=..., limits=...)` (with shorter timeout like `8s` for best-effort forecast/ML enrichment inside `/hybrid-risk`, keeping `20s` for explicit historical queries).
- **Expected impact:** Faster live weather calls and bounded worst-case tail latency.

### M-3: Missing Rate Limiting & Security Headers (`backend/main.py`)
- **Evidence:** `slowapi` is commented out in `requirements.txt:32`; no `X-Content-Type-Options`, `X-Frame-Options`, or `Referrer-Policy` headers are set.
- **Recommended fix:** Add lightweight security-header middleware and configure optional `slowapi` (or reverse-proxy rate limits) on `/alerts`, `/recommendations`, `/analyze`, `/location`, and `/weather/*`.
- **Expected impact:** Protects Gemini quota and external free-tier APIs from accidental or malicious bursts.

### M-4: Major Dependency Drift (`requirements.txt` vs `.venv` / `.venv-ml`)
- **Measured live:**
  | Package | `.venv` (Py `3.14.7`) | `.venv-ml` (Py `3.12.14`) | Notes |
  |---|---:|---:|---|
  | `pandas` | **`3.1.2`** | **`2.3.3`** | Major version mismatch! (`requirements.txt` lacks `<3.0`) |
  | `numpy` | `2.5.5` | `2.2.6` | Minor skew (`requirements.txt` lacks upper bound) |
  | `google-genai` | `3.11.1` | `3.12.0` | Minor skew |
  | `scipy` | — | `1.18.1` | `requirements-ml.txt` lacks upper bound |
- **Recommended fix:** Add upper-bound compatibility pins (`pandas>=2.2,<3.0` or explicitly test/document Py 3.14 pandas 3 compatibility) and generate lockfiles (`uv pip compile` / `pip freeze`) for reproducible builds.
- **Expected impact:** Prevents silent breaking changes on fresh installs and aligns runtime behavior across both environments.

### M-5: `gemini_service.py` Batch Robustness & Redaction (`backend/services/gemini_service.py`)
- **Recommended fix:** Wrap `int(entry["id"])` in `try/except (TypeError, ValueError)` per entry inside `_parse_batch_json` so one bad ID doesn't drop valid explanations; guard `explain_farming_risk` against `response.text is None`; extend `_sanitize_error` to redact regex patterns like `([?&]key=)[^&\s]+`; verify `GEMINI_MODEL` env default against active Google GenAI model catalog.
- **Expected impact:** Higher partial-success resilience and stronger key-leak protection.

### M-6: Metadata & Docstring Accuracy (`backend/main.py:53, 449`, `backend/services/ml_service.py:123, 131, 406`)
- **Recommended fix:** Update `/ml/models` top-level metadata to clarify per-target versions (`dry_spell_14d: v3.0.0`, `excess_rain_14d: v2.0.0`); clarify docstrings that 0 SoilGrids features are used by active production models; remove/bypass the unused sparse P2 SoilGrids read in `_nearest_soil_row` (or guard until soil features are promoted).
- **Expected impact:** Prevents developer/consumer confusion without breaking any existing API field.

### M-7: Shallow `/health` & Silent Bare `except` (`backend/main.py:95-103`, `backend/services/recommendation_engine.py:161-162`)
- **Recommended fix:** Keep existing `/health` keys untouched and optionally add additive fields (`varieties_available`, `districts_available`, `ml_runtime_available`, `ml_artifacts_present`, `cache_writable`); log a `logger.warning(...)` in `recommendation_engine.py:161` instead of silently swallowing errors.
- **Expected impact:** Real readiness visibility and easier debugging when datasets go missing.

### L-1 to L-3: Minor Consistency, Observability & Test Hygiene
- Document/align `grid_location` vs `location` precision across services (preserve existing field names for backward compatibility).
- Add lightweight `X-Request-ID` middleware and split `inference_ms` into additive timing breakdown (`feature_fetch_ms`, `predict_ms`, `explain_ms`) + Gemini cache hit/miss counters.
- Add missing edge-case tests (Section 5).

---

## 5. Automated Test Results & Coverage Gaps

### Current Test Suite Runs (Read-Only, Verified During Audit)
- **`.venv-ml` (Python `3.12.14`):** **`85 passed, 0 failed, 2 benign warnings`** (`25.42s`)
  - *Warnings:* `X does not have valid feature names, but LGBMClassifier was fitted with feature names` (from P2 rollback bundle & P4 experimental `excess_rain_14d` artifact).
- **`.venv` (Python `3.14.7`):** **`74 passed, 11 skipped, 0 failed, 0 warnings`** (`10.38s`)

### Missing High-Value Edge-Case Tests
1. Out-of-range `as_of_date` (`1990-01-01`, `2099-01-01`) on `/ml/predict-risk` and `/hybrid-risk`.
2. Non-Telangana coordinates (`28.6, 77.2` Delhi; `0.0, 0.0`) on `/ml/predict-risk` and `/weather/forecast`.
3. Geocoding outage (`GeocoderServiceError` / `403` / timeout) returning `503` vs genuine miss returning `404`.
4. Concurrent calls hitting `gemini_service._explanation_cache` and `historical_weather._write_cache`.
5. Corrupted/truncated JSON recovery in `backend/data/cache/`.
6. `gemini_service._parse_batch_json` with one invalid `id` alongside valid entries + `response.text=None`.
7. `recommendation_engine.generate_recommendations` logging on variety-file failure.
8. `/ml/predict-risk` graceful fallback when `shap` raises inside `_explain_single_prediction`.

---

## 6. Prioritized Hardening Plan (For Future Approval)

| Phase | Items | Effort | Risk | Expected Impact |
|---|---|---|---|---|
| **Batch 1 — Correctness & Safety** | **H-1** (`as_of_date` validation), **H-2** (Telangana guard on `/ml/predict-risk`), **H-3** (`threading.Lock` on caches/client), **H-5** (atomic cache writes) | 0.5–1 day | Low | Eliminates silent wrong-date/out-of-region predictions, race conditions, and cache corruption |
| **Batch 2 — Performance & Resilience** | **H-4** (in-memory ML CSV cache + shared `/hybrid-risk` feature build), **M-1** (`503` geocoding status + `None` bypass + 1s pacing), **M-2** (pooled `httpx.Client` + tighter timeouts) | 0.5–1 day | Low | `>10×` faster offline ML latency, halves `/hybrid-risk` work, accurate error codes, bounded tail latency |
| **Batch 3 — Hygiene, Security & Tests** | **M-3** (security headers + rate limiting), **M-4** (upper-bound pins & lockfile docs), **M-5** (Gemini batch partial parse + redaction), **M-6/M-7** (metadata/health/logging), **L-1..L-3** + 8 new edge-case tests | 1 day | Low | Reproducible installs, safer external API usage, full regression coverage |

---

*No production files, models, APIs, or datasets were modified during this audit.*
