# SeasonShield Production Backend Freeze

> **Status:** **FROZEN — READY FOR FRONTEND INTEGRATION**
> No further backend code or model modifications should be made on this baseline without a new versioned release branch/PR.

## Freeze Metadata
- **Freeze Date:** `2026-12-19` (`IST`, UTC `2026-12-18`)
- **Branch:** `master`
- **Frozen Backend Commit:** `17d95486eb390bb8c2508d97b474b2e6b0c65976` (`17d9548`)
- **Commit Message:** `SeasonShield: finalize and freeze production backend`
- **Git Tag:** `backend-v1.0.0` (annotated tag pointing to `17d95486eb390bb8c2508d97b474b2e6b0c65976`)
- **API Version:** `1.4.0`
- **Production Python Environment:** `.venv-ml` (`Python 3.12.14`, `requirements-ml.txt`)
- **Non-ML Compatibility Environment:** `.venv` (`Python 3.14.7`, `requirements.txt`, graceful `available: false` degradation)

## Active Production GET Routes (18)

| # | Route | Tag / Purpose |
|---:|---|---|
| 1 | `GET /` | System status & API version (`1.4.0`) |
| 2 | `GET /health` | Dataset, varieties, districts, cache writability, ML runtime/artifact & Gemini readiness |
| 3 | `GET /districts` | 33 verified Telangana districts (IMD dataset) |
| 4 | `GET /villages` | Placeholders removed; returns verified Telangana districts |
| 5 | `GET /crop-varieties` | Verified PJTSAU/ICRISAT crop varieties (`crop` filter optional) |
| 6 | `GET /location` | OSM Nominatim geocoding (`404` miss, `503` outage, 1s throttle) |
| 7 | `GET /weather` | Observed 2025 full-year IMD 0.25° gridded rainfall (50 km Telangana guard) |
| 8 | `GET /weather/historical` | Multi-year historical weather (NASA POWER → bounded stale cache → Open-Meteo → IMD 2025 fallback) |
| 9 | `GET /weather/forecast` | Short-range live Open-Meteo forecast (`1–16` days) |
| 10 | `GET /dry-spells` | Kharif (Jun–Oct) consecutive dry spells (`>= 5` days) in observed 2025 rainfall |
| 11 | `GET /crop-stages` | Critical crop-stage dry-spell overlap (DAS Day-0, `±3d` window) |
| 12 | `GET /risk` | Single-year heuristic 500-run rainfall risk simulation |
| 13 | `GET /alerts` | Historical dry-spell alerts with batched, cached, grounded Gemini explanations |
| 14 | `GET /recommendations` | Preparedness recommendations + verified crop varieties |
| 15 | `GET /analyze` | Composite location → weather → dry-spells → alerts → recommendations |
| 16 | `GET /ml/models` | ML runtime availability, `active_target_versions`, and validation summaries |
| 17 | `GET /ml/predict-risk` | Calibrated 14-day weather-risk prediction with exact/cached SHAP explanations (`dry_spell_14d` \| `excess_rain_14d`) |
| 18 | `GET /hybrid-risk` | Separated observed, forecast, heuristic, ML (single shared feature build), and hybrid stress index |

## Production ML Models & SHA-256 Checksums

| Artifact Path | Target | Version & Model | SHA-256 |
|---|---|---|---|
| `backend/models/ml/dry_spell_14d_model.joblib` | `dry_spell_14d` | `3.0.0` (`logistic_regression`, `platt_sigmoid`, `LinearLogOddsExact`) | `9e5523beea862739bb6a863a30adeca1dea530bfd29c057b27362f7d0346888a` |
| `backend/models/ml/excess_rain_14d_model.joblib` | `excess_rain_14d` | `2.0.0` (`flaml_automl` / `ExtraTreesClassifier`, cached `TreeExplainer`) | `8db664139c74d62614dbb240e809ed8e2cc135b49f1937debabe183b6ca6fa53` |
| `backend/models/ml/backups/p2_baseline/dry_spell_14d_model.joblib` | Rollback backup | `2.0.0` (original P2 `dry_spell_14d` backup) | `4a91636dbf29b944b6ac0c73ddcad2f5c3112ee3dcbfce92807a50418677c912` |

## Automated Test Results (Recorded at Freeze)

| Environment | Python | Result | Duration |
|---|---|---|---:|
| `.venv-ml` | `3.12.14` | `100 passed, 0 failed, 2 benign warnings` | `9.09s` |
| `.venv` | `3.14.7` | `87 passed, 13 skipped, 0 failed, 0 warnings` | `5.32s` |

## Known Limitations & Deployment Requirements

1. **Reverse-proxy rate limiting required for public hosting:** No in-app HTTP rate limiter (`slowapi` intentionally omitted); place behind Nginx, Caddy, or an API gateway with TLS and request throttling.
2. **Environment pin guidance:** Deploy production using `.venv-ml` (`Python 3.12.14`, `pandas 2.3.3`, `numpy 2.2.6`). `.venv` (`Python 3.14.7`, `pandas 3.1.2`) is verified for non-ML graceful degradation only.
3. **Secrets configuration:** Copy `.env.example` to `backend/.env` and set `GEMINI_API_KEY`, `GEMINI_MODEL`, `ALLOWED_ORIGINS` (your frontend origin(s)), and `LOG_LEVEL`. Never commit `backend/.env`.
4. **Domain scope:** `/weather`, `/dry-spells`, `/crop-stages`, and `/risk` reflect single-year **2025** observed IMD rainfall (`~25 km`); no district yield-loss ground truth is bundled; `excess_rain_14d` remains the P2 `v2.0.0` model; active production models use 0 SoilGrids features.
5. **Pre-cloud checks still pending (non-blocking for frontend integration):** Fresh clean-machine reinstall of `requirements-ml.txt`, live TCP sweep across non-`/health` routes outside sandbox, live external upstream sweep (NASA POWER, Open-Meteo, Nominatim, Gemini), sustained HTTP load test, and optional Dockerfile/CI setup.

## Starting the Frozen Backend

```powershell
# Recommended production runtime (Python 3.12 with full ML + SHAP)
cd backend
..\.venv-ml\Scripts\python.exe -m uvicorn main:app --host 0.0.0.0 --port 8000 --workers 1
```

- **Interactive OpenAPI docs:** `http://localhost:8000/docs`
- **Health check:** `http://localhost:8000/health`
- **Related reports:** `BACKEND_RELIABILITY_AUDIT.md`, `BACKEND_FINAL_COMPLETION_REPORT.md`

---

*Research artifacts for P0–P4 remain isolated and preserved under `backend/data/ml*`, `backend/ml/p3`, `backend/ml/p4`, `backend/models/ml_p3`, and `backend/models/ml_p4`. No P4 experimental APIs are exposed in production.*
