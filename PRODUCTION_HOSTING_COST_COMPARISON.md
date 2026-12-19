# SeasonShield — Production Hosting & Cost Comparison

**Prepared:** 2026-12-19  
**Scope:** Empirical evaluation of the `$0/mo` demo architecture vs paid production tiers, including **actual measured RSS memory & startup latency** from `.venv-ml`.  
**No paid plans have been activated and no cloud resources have been created.**

---

## 1. Actual Measured Backend Footprint (`.venv-ml`, Python 3.12.14)

Measured empirically by importing `backend/app_v2.py` and exercising live endpoints (single worker):

| Stage | Elapsed Time | Current RSS | Peak Working Set |
|---|---:|---:|---:|
| Baseline Python 3.12.14 | — | `14.3 MB` | `14.3 MB` |
| `import app_v2` (FastAPI V1 + V2 M1–M6 + SQLAlchemy) | `3.10 s` | `145.5 MB` | `145.5 MB` |
| `GET /health` (first request warmup + DB check) | `2.20 s` | `245.9 MB` | `245.9 MB` |
| `GET /weather/historical` (fallback local snapshot) | `0.26 s` | `253.6 MB` | `269.9 MB` |
| `GET /ml/predict-risk` (`dry_spell_14d` + **SHAP loaded**) | `0.18 s` | `266.3 MB` | `279.7 MB` |
| `GET /ml/predict-risk` (`excess_rain_14d` + **SHAP loaded**) | `0.08 s` | `268.2 MB` | `279.7 MB` |
| `GET /hybrid-risk` (`crop=rice`) | `0.12 s` | `268.7 MB` | `279.7 MB` |
| `GET /api/v2/water/stations` (DB query) | `0.06 s` | `270.0 MB` | `279.7 MB` |

### Key Runtime Findings
- **Loaded heavy libs at runtime:** `shap` (`True`), `pandas`, `numpy`, `scikit-learn`, `scipy`, `sqlalchemy`, `google-genai`.
- **NOT loaded at inference time:** `xgboost` (`False`), `lightgbm` (`False`) — production models are `dry_spell_14d` v3.0.0 (Logistic Regression) and `excess_rain_14d` v2.0.0 (FLAML/ExtraTrees), though `requirements-ml.txt` still installs them for full environment parity.
- **Database size:** `8.79 MB` SQLite (`19` tables, `10,455` villages, `5` water stations, `545` sensors, `2,654` daily rows).
- **Models directory size:** `1.42 MB` total.
- **Docker build status:** Docker CLI `29.8.2` is installed, **but Docker Desktop daemon is NOT currently running** locally → Docker image build test is **NOT RUN** (can run immediately once Docker Desktop is started).

---

## 2. Evaluation of the `$0/mo` Demo Architecture

**Stack:** Vercel Hobby (`$0`) + Supabase Free (`$0`) + Render Free (`$0`)

| Assessment Dimension | Verdict | Exact Technical Evidence & Limitation |
|---|---|---|
| **ML & SHAP memory (`512 MB` RAM limit)** | **MARGINAL / RISK** | Measured single-worker peak is **`~280 MB`** on Windows (~**`230 MB` headroom** on Linux `512 MB` cgroup). Works **only** with `--workers 1`. Concurrent SHAP + pandas bursts or glibc fragmentation can push past `512 MB` → `SIGKILL` / HTTP `502`. **2 workers (~540 MB) will immediately OOM.** |
| **Backend startup time** | **ACCEPTABLE (slow cold)** | Python import + first `/health` warmup took **`~5.3 s`** on local SSD CPU; on Render Free's **0.1 shared CPU**, cold start after spin-down is typically **`30–60 s`** (plus container wake latency). |
| **Dataset storage & download** | **PASS (with Option B)** | Runtime needs **`~108 MB`** of smaller datasets/shapefiles (`RF25`, `TELANGANA.shp`, IMD, NASA fallback) inside the image (`134 MB` repo excl. 2 large CSVs); the two `162–164 MB` SCADA CSVs are loaded **offline** into PostgreSQL. |
| **Database storage** | **PASS** | `~9 MB` used vs Supabase Free **`500 MB`** cap (**< 2% utilized**). |
| **Persistent storage** | **PASS (via Supabase)** | Render Free filesystem is **ephemeral** — acceptable because all persistent state lives in Supabase PostgreSQL. Local SQLite is never used in production. |
| **Cold starts** | **LIMITATION** | Render Free sleeps after **15 min idle**; Supabase Free **auto-pauses after 7 days** of zero DB requests (data preserved; 1-click resume). |
| **API reliability** | **DEMO ONLY** | Render explicitly advises **against production workloads** on Free instances (no uptime SLA, 0.1 CPU, sleep, tight RAM). |
| **Commercial use terms** | **NOT ALLOWED on Vercel Hobby** | **Vercel Hobby (`$0`) strictly prohibits commercial use** (Section 4 ToS — personal/non-commercial only). Render Free & Supabase Free permit commercial use within quotas, subject to Acceptable Use Policies. |

### Exact Limitation & Upgrade Trigger
- **Try `$0/mo` FIRST only for non-commercial demo/evaluation** (e.g. academic showcase / private testing).
- **Upgrade backend to Render Standard (`1c-2g`, `$25/mo`, `2 GB RAM / 1 vCPU`, always-on)** if ANY of these occur:
  - Render logs show exit code `137` / `Memory limit exceeded (512 MB)`.
  - Concurrent users trigger timeouts on 0.1 CPU or cold-start delays (`30–60 s`) are unacceptable.
  - You enable `>1` Uvicorn worker or run periodic reassessment jobs alongside web traffic.
- **Upgrade Vercel to Pro (`$20/user/mo`)** if SeasonShield is ever used commercially (monetized, ads, client/company product).

---

## 3. Side-by-Side Hosting & Monthly Cost Comparison

| Tier | Frontend | Backend Compute | PostgreSQL DB | Monthly Cost | RAM / CPU (API) | Commercial Use? | Cold Starts / Pause | Recommended For |
|---|---|---|---|---:|---|---|---|---|
| **Tier 1: Demo (`$0`)** | Vercel Hobby (`$0`, 100 GB BW) | Render Free (`$0`, `--workers 1`) | Supabase Free (`$0`, 500 MB) | **`$0/mo`** | `512 MB` / `0.1 CPU` *(tight)* | **NO** (Vercel Hobby ToS) | Render: 15 min sleep; Supabase: 7-day pause | Non-commercial testing & academic demos |
| **Tier 2: Always-On Budget** | Vercel Hobby (`$0`) | Render `0.5c-512mb` Starter (`$7/mo`) | Supabase Free (`$0`, 500 MB) | **`$7/mo`** | `512 MB` / `0.5 CPU` *(still tight!)* | **NO** (Vercel Hobby ToS) | API always on; Supabase 7-day pause | Eliminates sleep, but **still risky at 512 MB RAM** |
| **Tier 3: Reliable ML Production** *(Recommended)* | Vercel Hobby (`$0`) **or** Pro (`$20/mo`*) | **Render Standard `1c-2g` (`$25/mo`)** | Supabase Free (`$0`, 500 MB) | **`$25/mo`** *(non-comm)* / **`$45/mo`** *(comm)* | **`2 GB` / `1 CPU`** | Yes w/ Vercel Pro (`$20/mo`) | API always on; Supabase 7-day pause (upgrade to Pro `$25/mo` for daily backups & no pause) | Live public farmers / reliable ML & SHAP |
| **Tier 4: Full Commercial Prod** | Vercel Pro (`$20/mo`) | Render Standard `1c-2g` (`$25/mo`) | Supabase Pro (`$25/mo`, 8 GB, backups) | **`$70/mo`** | **`2 GB` / `1 CPU`** + 1 GB DB compute | **YES** | Always on + daily backups | Commercial SaaS launch |
| **Alt: Railway (Usage-Based)** | Vercel Hobby/Pro | Railway Hobby (`$5/mo` incl. credit; ~`$25–40/mo` for 1 vCPU / 2 GB always-on) | Supabase Free (`$0`) | **`~$25–40/mo`** *(metered)* | Up to `48 GB` cap, billed/sec | Yes (Railway paid) | Always on | Flexible burst RAM if traffic spikes |

*(Render Free PostgreSQL is **not** listed because it expires after 30 days. Render Hobby workspace is `$0/mo` + compute; 5 GB outbound bandwidth included, `$0.15/GB` overage.)*

---

## 4. Recommended Path Forward (Approval Required)

1. Start by deploying **Tier 1 (`$0/mo`)** for **live cloud validation** (non-commercial) — test real Linux RSS usage on Render Free with `/health`, `/ml/predict-risk` (both models + SHAP), `/hybrid-risk`, `/alerts`, auth, and M6 water telemetry against **Supabase Free**.
2. Monitor Render Free memory metrics during live verification; if memory nears `512 MB` or cold starts hurt UX, approve upgrading **only the backend** to **Render Standard (`$25/mo`, `2 GB RAM`)**.
3. If/when commercializing SeasonShield, upgrade **Vercel Hobby → Pro (`$20/mo`)** and **Supabase Free → Pro (`$25/mo`)**.

**Zero paid services will be created or activated without your explicit approval.**
