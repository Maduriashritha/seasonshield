# SeasonShield — Live TCP Runtime Verification Report (`app_v2:app`)

> **Date:** `2026-12-19`
> **Environment:** `.venv-ml` (`Python 3.12.14`)
> **Server Command:** `uvicorn app_v2:app --host 127.0.0.1 --port 8097`
> **Transport:** Real loopback TCP sockets (`http.client.HTTPConnection` to `127.0.0.1:8097`)
> **Database Isolation:** Ephemeral migrated scratch SQLite DB (`10,455` LGD polygons loaded via ETL in `5.23s`), deleted on teardown — dev DB untouched.
> **Code Changes:** **Zero** (no defects discovered). **Git:** Nothing committed.

---

## 1. Live TCP Probe Results

| Check | Request | HTTP Status | Observed Evidence | Result |
|---|---|---:|---|---|
| Startup & v1 health | `GET /health` | `200` | Ready in `5.97s`, `status: "healthy"`, `X-Request-ID: 8283c69efdf5`, `X-Content-Type-Options: nosniff` | **PASS** |
| Frozen v1 endpoint | `GET /districts` | `200` | `X-Request-ID: 9ab46a860732` | **PASS** |
| Frozen v1 contract | `GET /openapi.json` | `200` | `info.version: "1.4.0"`, exact **18** frozen paths unchanged | **PASS** |
| v2 CORS preflight (`POST`) | `OPTIONS /api/v2/farms` | `200` | `Allow-Origin: http://localhost:5173`, `Allow-Methods: GET, POST, PUT, PATCH, DELETE, OPTIONS`, `Allow-Headers: ... Authorization, ... Content-Type, X-Request-ID`, `Allow-Credentials: true` | **PASS** |
| v1 CORS unchanged (`POST`) | `OPTIONS /districts` | `400` | `Allow-Methods: GET, OPTIONS` (`POST` disallowed) | **PASS** |
| v2 village search (Adilabad) | `GET /api/v2/geo/villages?district=ADILABAD&limit=2` | `200` | `total: 502`, returned `2`, sample `Ankapur`, `soil_status: "DISTRICT_RURAL_PROXY"`, `field_level_calibrated: false`, `X-Request-ID: 4b4b33a5cde8` | **PASS** |
| v2 village search (Hyderabad) | `GET /api/v2/geo/villages?district=HYDERABAD&category=ALL&limit=1` | `200` | `total: 17`, `soil_status: "UNKNOWN_URBAN_MASKED"` | **PASS** |
| v2 auth register | `POST /api/v2/auth/register` | `201` | `token_type: "bearer"`, `user.email: "live.probe@example.com"` | **PASS** |
| v2 auth login | `POST /api/v2/auth/token` | `200` | `expires_in: 3600` | **PASS** |
| v2 unauth guard | `GET /api/v2/farms` (no token) | `401` | Unauthorized as expected | **PASS** |
| v2 farm creation | `POST /api/v2/farms` (Bearer JWT) | `201` | `crop: "Rice"`, `nearest_grid_key: "19.50,78.50"`, `soil_status: "DISTRICT_RURAL_PROXY"`, `field_level_calibrated: false` | **PASS** |
| v2 farm retrieval | `GET /api/v2/farms` (Bearer JWT) | `200` | `total: 1` | **PASS** |

---

## 2. Server Shutdown
- Server stopped via `proc.terminate()` (`server_exit_code: 1`, standard Windows `TerminateProcess` exit code).
- Follow-up TCP connection check confirmed **`port_closed_after_shutdown: true`** (`127.0.0.1:8097` closed; no orphan process left listening).
- Ephemeral scratch SQLite DB (`-wal`, `-shm`) removed cleanly.

---

## 3. Verified Frozen v1.4.0 OpenAPI Paths (18/18 Exact Match)
`/`, `/alerts`, `/analyze`, `/crop-stages`, `/crop-varieties`, `/districts`, `/dry-spells`, `/health`, `/hybrid-risk`, `/location`, `/ml/models`, `/ml/predict-risk`, `/recommendations`, `/risk`, `/villages`, `/weather`, `/weather/forecast`, `/weather/historical`.

---

## 4. Protected Model SHA-256 Hashes (Unchanged)

| Artifact | SHA-256 | Match |
|---|---|---|
| `backend/models/ml/dry_spell_14d_model.joblib` (`v3.0.0`) | `9e5523beea862739bb6a863a30adeca1dea530bfd29c057b27362f7d0346888a` | **EXACT** |
| `backend/models/ml/excess_rain_14d_model.joblib` (`v2.0.0`) | `8db664139c74d62614dbb240e809ed8e2cc135b49f1937debabe183b6ca6fa53` | **EXACT** |
| `backend/models/ml/backups/p2_baseline/dry_spell_14d_model.joblib` (`v2.0.0` backup) | `4a91636dbf29b944b6ac0c73ddcad2f5c3112ee3dcbfce92807a50418677c912` | **EXACT** |

---

## 5. Git Status (Uncommitted)
- Tracked modified: `.gitignore` (`3 insertions`)
- Untracked additive artifacts: `SEASONSHIELD_ADVANCED_BACKEND_ROADMAP.md`, `MILESTONE_1_COMPLETION_REPORT.md`, `LIVE_RUNTIME_VERIFICATION_REPORT.md`, `backend/app_v2.py`, `backend/requirements-v2.txt`, `backend/v2/`, `backend/tests/test_v2/`.
- **Verdict:** All live TCP checks passed with zero defects discovered. Milestone 1 is ready for commit approval.
