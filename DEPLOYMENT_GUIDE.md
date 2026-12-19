# SeasonShield — Production Deployment Guide (Phase 10)

> **Status:** Deployment **PREPARATION ONLY** — no external hosting provider account, credentials, payment method, or DNS configuration is attached to this environment. Do not deploy with a development SQLite file or local `.env` secrets.

---

## 1. Architecture & Recommended Hosting Targets

| Layer | Technology | Recommended Host Options | Expected Cost Tier |
|---|---|---|---|
| **Frontend SPA** | React 19 + TypeScript + Vite 8 (`frontend/dist/`) | **Vercel**, **Cloudflare Pages**, or **Netlify** | Free tier available |
| **Backend API (V1 + V2)** | FastAPI `app_v2:app` (`Python 3.12`, ML libs + `pywebpush`) | **Render**, **Railway**, **Fly.io**, or VM/container (**Docker** / Cloud Run) | Paid tier recommended (~2 GB RAM for `scikit-learn`/`xgboost`/`lightgbm`/`shap`) |
| **Database (V2)** | SQLAlchemy + Alembic (`0001 → 0005`) | **Managed PostgreSQL** (Neon / Supabase / Render Postgres / RDS) | Free/starter tier available |

*(No existing `Dockerfile`, `vercel.json`, `render.yaml`, or `netlify.toml` exists in the repo yet — keep deployment config additive when you choose your host.)*

---

## 2. Required Environment Variables (Configure in Host Secret Manager)

### Frontend (`frontend/` — public build-time only)
```dotenv
VITE_API_BASE_URL=https://<your-production-backend-domain>
```
> **NEVER** set `GEMINI_API_KEY`, `JWT_SECRET`, `V2_ADMIN_API_KEY`, `VAPID_PRIVATE_KEY`, or `PUSH_ENCRYPTION_KEYS` in frontend env vars.

### Backend (`backend/` — server secrets only)
```dotenv
# Core & CORS (exact HTTPS frontend origin, no wildcard)
ALLOWED_ORIGINS=https://<your-production-frontend-domain>
V2_ALLOWED_ORIGINS=https://<your-production-frontend-domain>
LOG_LEVEL=INFO

# Database (PostgreSQL recommended for production)
V2_DATABASE_URL=postgresql+psycopg://<user>:<pass>@<host>:5432/<dbname>?sslmode=require

# Authentication (generate random >= 32 chars each)
JWT_SECRET=<random-64-char-secret>
V2_TOKEN_EXPIRE_MINUTES=60
V2_ADMIN_API_KEY=<random-64-char-secret>

# Gemini Explanations (optional; app degrades gracefully if omitted)
GEMINI_API_KEY=<your-gemini-api-key>
GEMINI_MODEL=gemini-3.5-flash-lite

# Optional Milestone 5 Browser Web Push (fail-closed 503 if unset)
VAPID_PUBLIC_KEY=<base64url-vapid-public>
VAPID_PRIVATE_KEY=<vapid-private>
VAPID_SUBJECT=mailto:<ops-email@example.com>
PUSH_ENCRYPTION_KEY=<fernet-key>
```

---

## 3. Build, Migration & Startup Commands

### Frontend Build
```bash
cd frontend
pnpm install --frozen-lockfile
pnpm run build
# Output directory: frontend/dist (SPA fallback: rewrite unknown routes to /index.html)
```

### Backend Install & Migrations
```bash
python3.12 -m venv .venv-ml
.venv-ml/bin/pip install -r requirements-ml.txt -r backend/requirements-v2.txt

# Apply Alembic migrations 0001 -> 0005 safely
cd backend
alembic -c v2/migrations/alembic.ini upgrade head

# One-time idempotent offline data loaders (if populating a fresh PostgreSQL DB)
python -m v2.etl.load_villages_lgd
python -m v2.etl.load_water_telemetry
```

### Backend Production Start
```bash
cd backend
uvicorn app_v2:app --host 0.0.0.0 --port ${PORT:-8000} --workers 2
```
*(Ensure protected ML artifacts under `backend/models/ml/` and datasets under `backend/data/` are bundled or mounted read-only in the container.)*

### Scheduled Background Jobs (Option A — Cron / Scheduler)
```bash
# Daily reassessment runner
cd backend && python -m v2.reassessment_runner

# Optional Web Push dispatcher (only if M5 VAPID + Fernet keys configured)
cd backend && python -m v2.push_dispatcher --limit 100
```

---

## 4. Manual Steps Requiring Your Approval / Accounts
1. Choose hosting providers (frontend + backend + managed PostgreSQL) and sign in.
2. Create the production PostgreSQL database and set `V2_DATABASE_URL`.
3. Generate and store `JWT_SECRET`, `V2_ADMIN_API_KEY`, and optional `GEMINI_API_KEY` / `VAPID_*` / `PUSH_ENCRYPTION_KEY` in the backend secret manager.
4. Set `VITE_API_BASE_URL` on the frontend host and deploy `frontend/dist`.
5. Set `ALLOWED_ORIGINS` and `V2_ALLOWED_ORIGINS` on the backend host to the exact deployed frontend HTTPS URL.
6. Run `alembic upgrade head` + one-time LGD & water ETL loaders against the production DB.
7. Execute the **Phase 11 live production verification checklist**:
   - `GET https://<backend>/health` → `200 healthy`
   - `GET https://<backend>/openapi.json` → `1.4.0`, `18` paths
   - Register, log in, create farm, check all 10 pages, test live Open-Meteo/NASA/Gemini responses, verify zero console errors & strict CORS.
