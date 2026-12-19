# SeasonShield — Deployment Readiness Audit

**Audit Date:** 2026-12-19  
**Repository Branch:** `master` (HEAD: `66e76bb` — Milestone 5)  
**Frozen Backend Baseline:** tag `backend-v1.0.0` → `17d95486eb390bb8c2508d97b474b2e6b0c65976` (API `1.4.0`, 18 GET routes)  
**Status:** **CONDITIONAL — 3 Deployment Blockers Require User Decision Before GitHub Push & Cloud Deployment**

---

## 1. Architecture Summary

| Layer | Technology & Version | Entrypoint / Location | Current State |
|---|---|---|---|
| **Frontend** | React `^19.0.0`, TypeScript `^5.7.0`, Vite `^8.1.7` (resolved `8.4.4`), Tailwind CSS `^4.0.0`, `pnpm` (`pnpm-lock.yaml`) | `frontend/` (`vite.config.ts`, port `5173`) | Phases 0–3 complete, **10/10 pages live**, production build verified (`tsc --noEmit` exit `0`, `vite build` exit `0` / `381.07 kB` JS, `112.41 kB` gzip). **Uncommitted.** |
| **Backend V1 (Frozen)** | FastAPI `1.4.0`, Python `3.12.14` (`.venv-ml`), `scikit-learn`, `xgboost`, `lightgbm`, `shap`, `pandas` | `backend/main.py` (18 GET routes) | Frozen at `backend-v1.0.0`. Unmodified. All 3 protected ML model SHA-256 hashes match exactly. |
| **Backend V2 (M1–M5)** | Additive FastAPI routers (`/api/v2/*`), SQLAlchemy `2.1.10`, Alembic `1.20.1`, PyJWT `2.15.1`, `pyshp`, `pyproj`, `pywebpush` `2.5.0` | `backend/app_v2.py` (reuses V1 routes) | Committed on `master` through `66e76bb` (migrations `0001`–`0004`). |
| **Backend V2 (M6)** | Water Intelligence (`WaterStation`, `WaterStationSensor`, `WaterDailyTelemetry`, ETL, 5 API routes) | `backend/v2/router_m6.py`, migration `0005` | Implemented & verified (`138 passed` `.venv-ml`, `87 passed, 19 skipped` `.venv`). **Uncommitted.** |
| **Database** | SQLite (dev: `backend/data/v2/seasonshield_v2.db`, `8.79 MB` / `8.38 MiB`, 19 tables, `10,455` LGD villages, `5` stations, `545` sensors, `2,654` daily rows) → **PostgreSQL (prod target)** | `backend/v2/db/` + Alembic `0001`→`0005` | Dev DB at `0005_milestone6_water_intelligence`. **Missing PostgreSQL driver in requirements files (Blocker #3).** |
| **AI Grounding** | Gemini API (`gemini` via `GEMINI_API_KEY` / `GEMINI_MODEL`) | Backend service layer only | Live verified on `GET /alerts` (`200`, `1,375 ms`, `ai_explanation_is_fallback: false`). Not exposed to frontend. |

---

## 2. Verification Snapshot (Local Pre-Deployment)

- **Frontend pages verified in headless Chrome CDP (10/10):** Dashboard, Farm Analysis, Weather Intelligence (+ `LiveWeatherChart`), Crop Calendar, Risk Assessment, Alerts & Advisories, Recommendations, Model Explainability, Data & Sources, Settings.
- **Responsive viewports verified:** `1440×900`, `768×1024`, `390×844` — `0` console errors, `0` page errors, `0` horizontal overflows, `0` unexpected failed requests across `104` live API hits (only expected fail-closed `503` on unconfigured `/api/v2/push/vapid-public-key`).
- **Authentication verified (API + UI):** register `201`, duplicate `409`, bad password `401`, login `200`, unauthenticated/invalid token `401`, UI sign-out clears `sessionStorage`.
- **Location accuracy verified (`LOCATION_DATA_ACCURACY_AUDIT.md`):** `33/33` IMD → LGD districts resolve (`0` missing); 8 consecutive district switches tested with `hasCoordError: false` and exact round-trip back to Nalgonda (`827.6 mm`).
- **Automated backend test suites (M6 verification):**
  - `.venv-ml`: `138 passed, 0 failed, 3 pre-existing warnings` (`84.75s`)
  - `.venv`: `87 passed, 19 skipped, 0 failed` (`5.64s`)
- **Honest data disclosures preserved:** `field_level_calibrated: false`, historical SCADA marked non-live, uncovered water districts explicitly flagged, winter dry-season `dry_spell_14d` (`0.90–0.94` in Dec) contextualized, market CSV commodity naming preserved.
- **Protected ML model SHA-256 hashes (3/3 exact match):**
  - `dry_spell_14d_model.joblib` (`v3.0.0`): `9E5523BEEA862739BB6A863A30ADECA1DEA530BFD29C057B27362F7D0346888A`
  - `excess_rain_14d_model.joblib` (`v2.0.0`): `8DB664139C74D62614DBB240E809ED8E2CC135B49F1937DEBABE183B6CA6FA53`
  - `backups/p2_baseline/dry_spell_14d_model.joblib` (`v2.0.0`): `4A91636DBF29B944B6AC0C73DDCAD2F5C3112EE3DCBFCE92807A50418677C912`
- **Live localhost daemons currently running:** FastAPI V2 on `http://127.0.0.1:8000` and Vite on `http://localhost:5173`.

---

## 3. Deployment Blockers (Must Resolve Before Push / Deploy)

### Blocker #1 — Two Tracked CSVs Exceed GitHub's 100 MB Hard File Limit (`GH001`)
Both files are **already tracked** in Git history on `master` and exceed GitHub's 100 MB (`104,857,600` bytes) hard limit. Pushing `master` as-is will be rejected by GitHub.

| Tracked File | Exact Size (bytes) | Size (Decimal MB) | Size (Binary MiB) | Status |
|---|---|---|---|---|
| `backend/data/processed/telangana_water_data.csv` | `164,206,074` | `164.21 MB` | `156.60 MiB` | **Exceeds 100 MB — BLOCKS PUSH** |
| `backend/data/water_level_and_dicharge_scada_hourly_telangana_2026.csv` | `162,387,214` | `162.39 MB` | `154.86 MiB` | **Exceeds 100 MB — BLOCKS PUSH** |

Note: Both CSVs are value-identical raw/processed SCADA source dumps; production PostgreSQL only needs the **`2,654` daily rollup rows** populated via `backend/v2/etl/load_water_telemetry.py`. Local `git-lfs/3.7.1` is installed.

- **Option A — Git LFS (`git lfs migrate`):** Tracks both files in LFS. Requires rewriting Git history (approval needed) and checking GitHub LFS storage/bandwidth quota (free tier limits apply).
- **Option B — Recommended (Clean public branch / external storage):** Publish a clean branch or rewrite-free orphan release excluding those two raw >100 MB CSVs (host raw archives externally if needed, keep ETL script + small processed/metadata fixtures).

Other large tracked files (**under** GitHub's 100 MB limit — allowed, though large):
- `backend/data/RF25_ind2025_rfp25.csv` — `48.85 MB` (`46.58 MiB`)
- `backend/data/TELANGANA/TELANGANA.shp` — `38.13 MB` (`36.36 MiB`)
- `backend/data/rainfall_districtwise_daily_imd.csv` — `14.35 MB` (`13.69 MiB`)
- `.git/` directory total size: `32.57 MB`

### Blocker #2 — Missing Hosting / GitHub CLIs, No Remote, Unverified GitHub Account Owner
- Installed CLIs: `docker` (Desktop), `git-lfs/3.7.1`.
- **Not installed:** `gh`, `vercel`, `railway`, `render`, `supabase`, `flyctl`.
- `git remote -v`: **empty** (no remote configured).
- Local Git author config (`<local-git-author-name> <319067259+Maduriashritha@users.noreply.github.com>`) must **not** be assumed to be the target repository owner. User must confirm which GitHub account should own `seasonshield` and authenticate interactively.

### Blocker #3 — Missing PostgreSQL Driver in Requirements Files
`backend/requirements-v2.txt` currently lists only:
```text
sqlalchemy==2.1.10
alembic==1.20.1
pyjwt==2.15.1
pyshp==3.2.0
pyproj==3.8.0
pywebpush==2.5.0
py-vapid==1.9.6
http-ece==1.2.3
```
No PostgreSQL DBAPI driver (`psycopg[binary]` or `psycopg2-binary`) is declared in `requirements.txt`, `requirements-ml.txt`, or `backend/requirements-v2.txt`. Adding `psycopg[binary]` (SQLAlchemy 2.1 native driver) to `backend/requirements-v2.txt` is required before deploying against Supabase PostgreSQL.

Also note: no deployment manifests (`Dockerfile`, `render.yaml`, `frontend/vercel.json`) have been added yet; SPA rewrite rules (`vercel.json` or fallback) should be added once deployment is approved.

---

## 4. Environment Variables Inventory (Names Only — Zero Values Exposed)

### Backend (16 Environment Variables)
| Variable | Purpose | Production Requirement |
|---|---|---|
| `DATABASE_URL` | Optional V1/shared database URL override | Optional if `V2_DATABASE_URL` is set |
| `V2_DATABASE_URL` | SQLAlchemy/Alembic connection string for V2 DB | **Required** (Supabase PostgreSQL URL) |
| `JWT_SECRET` | HS256 JWT signing secret | **Required** (cryptographically random, >= 32 bytes) |
| `V2_TOKEN_EXPIRE_MINUTES` | JWT access token TTL | Recommended explicit value |
| `ALLOWED_ORIGINS` | V1 CORS allowed origins | **Required** (production Vercel URL) |
| `V2_ALLOWED_ORIGINS` | V2 CORS allowed origins | **Required** (production Vercel URL) |
| `V2_ADMIN_API_KEY` | Fail-closed admin API key for M4 automation endpoints | Optional / required if invoking admin endpoints |
| `GEMINI_API_KEY` | Google Gemini API key for grounded explanations | Optional (falls back cleanly if unset) |
| `GEMINI_MODEL` | Gemini model identifier | Optional (uses code default if unset) |
| `LOG_LEVEL` | Application logging verbosity | Optional (e.g., `INFO`) |
| `VAPID_PUBLIC_KEY` | M5 Web Push VAPID public key | Optional (endpoints fail closed `503` if unset) |
| `VAPID_PRIVATE_KEY` | M5 Web Push VAPID private key | Optional (secret) |
| `VAPID_SUBJECT` | M5 Web Push contact URI (`mailto:...` or `https://...`) | Optional |
| `PUSH_ENCRYPTION_KEY` | M5 Fernet encryption key for push subscriptions | Optional (secret) |
| `PUSH_ENCRYPTION_KEYS` | M5 MultiFernet key ring for rotation | Optional (secret) |
| `PUSH_ENCRYPTION_KEY_VERSION` | Active encryption key version tag | Optional |

### Frontend (1 Environment Variable)
| Variable | Purpose | Production Requirement |
|---|---|---|
| `VITE_API_BASE_URL` | Base URL of deployed FastAPI V2 backend (no trailing slash) | **Required** (set in Vercel project env vars) |

---

## 5. Verified Cloud Provider Pricing & Suitability

| Component | Provider / Tier | Cost | Verified Specs / Limits | Suitability for SeasonShield |
|---|---|---|---|---|
| **Frontend** | Vercel Hobby | `$0/mo` | 100 GB bandwidth, 1M edge requests, 4 CPU-hrs; **strictly non-commercial personal use only** | Suitable for personal/academic demo; upgrade to **Pro (`$20/user/mo`)** for commercial use |
| **Backend** | Render Free | `$0/mo` | **512 MB RAM / 0.1 CPU**, sleeps after 15 min idle (30–60s cold start) | **High OOM risk** with `scikit-learn` + `xgboost` + `lightgbm` + `shap` + `pandas` |
| **Backend** | Render Starter | `$7/mo` | **512 MB RAM / 0.5 CPU**, always on | Always on, but **512 MB RAM remains tight** for the ML stack |
| **Backend** | **Render Standard** | **`$25/mo`** | **2 GB RAM / 1 CPU**, always on | **Recommended** for reliable FastAPI + ML + SHAP inference |
| **Database** | **Supabase Free** | **`$0/mo`** | **500 MB DB** (our DB is `8.79 MB`!), 1 GB storage, 5 GB egress, Supavisor pooling; **auto-pauses after 7 days idle** (data retained) | **Recommended** for initial launch; note 7-day inactivity pause (1-click resume) |

*(Render Free PostgreSQL expires after 30 days and is not recommended.)*

### Recommended Cost Options
- **Option 1 — Demo / Academic Low-Cost (`$0/mo`):** Vercel Hobby (non-commercial) + Supabase Free + Render Free *(expect cold starts and verify memory footprint; may OOM on SHAP endpoints)*.
- **Option 2 — Reliable ML Production (`$25/mo`):** Vercel Hobby (or Pro `$20/mo` if commercial) + Supabase Free + **Render Standard (`$25/mo`, 2 GB RAM)**.

---

## 6. Pending User Decisions (Approval Gate)

No files have been staged, committed, modified for deployment, or pushed. Approval is required on:
1. Target GitHub account & authentication (`gh auth login` or browser creation).
2. Resolution for the two >100 MB tracked CSVs (**Option A: Git LFS** vs **Option B: clean public branch/release excluding raw >100 MB CSVs**).
3. Adding `psycopg[binary]` to `backend/requirements-v2.txt` plus deployment config files (`Dockerfile` / `render.yaml` / `frontend/vercel.json`).
4. Hosting tier choice (`$0` demo attempt vs `$25/mo` Render Standard + Supabase Free + Vercel Hobby/Pro).
5. Explicit approval to stage, commit (proposed split below), and push to GitHub.
