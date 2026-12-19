# SeasonShield — Public Repository Plan (Option B: Sanitized Branch)

**Prepared:** 2026-12-19  
**Target Repository:** `https://github.com/Maduriashritha/seasonshield`  
**Target Owner:** `Maduriashritha` (declared by user — **NOT yet authenticated/verified locally**)  
**Local Original Branch:** `master` @ `66e76bb` (to remain **100% untouched**)  
**Frozen Production Tag:** `backend-v1.0.0` → `17d95486eb390bb8c2508d97b474b2e6b0c65976` (to remain **100% untouched**)  
**Action Taken:** **PLAN ONLY — Zero files staged, committed, pushed, or deleted.**

---

## 1. GitHub Account Authentication Check

| Check | Result | Action Required |
|---|---|---|
| Local `git config user.name` | `<local-git-author-name>` | Informational only (does not prove auth owner) |
| Local `git config user.email` | `319067259+Maduriashritha@users.noreply.github.com` | Informational only (does not prove auth owner) |
| `gh` CLI installed? | **No** | Install official GitHub CLI (`winget install --id GitHub.cli`) **or** create repo in browser while logged in as `Maduriashritha` |
| Windows Credential Manager (`cmdkey /list`) | **No GitHub credentials stored** | No cached account to accidentally push under |
| `git remote -v` | **Empty** | No remote configured yet |

**How to authenticate safely (when approved):**
1. Option 1 (recommended): Install `gh` (`winget install --id GitHub.cli`), run `gh auth login` (browser OAuth — no password or PAT pasted in chat), then verify `gh api user --jq .login` prints **`Maduriashritha`**.
2. Option 2: Create empty repository `seasonshield` manually at `https://github.com/new` while signed in as **`Maduriashritha`** (do not initialize with README/license), then push via Git Credential Manager browser prompt.

If any other username appears, **STOP** and switch accounts before creating or pushing.

---

## 2. Option B Strategy — Clean Orphan Branch (`public-main`)

Simply running `git rm` on the two >100 MB CSVs on `master` **will NOT pass GitHub push** because GitHub checks every historical blob (`GH001`).

Instead, **without modifying `master` or rewriting local history**:
1. Preserve local `master` (all commits through `66e76bb` + tag `backend-v1.0.0` + both raw CSVs on disk) **completely untouched**.
2. Create an orphan branch `public-main` (zero parent commits → **zero oversized historical blobs**).
3. Stage **only** the approved sanitized tree (excluding the two >100 MB CSVs, secrets, build artifacts, ZIPs, and unneeded `.figma` scripts).
4. Verify before pushing:
   - `git rev-list --objects --all` restricted to `public-main` has **0 blobs > 100 MB** (largest blob: `RF25_ind2025_rfp25.csv` at `48.85 MB`).
   - Neither `telangana_water_data.csv` nor `water_level_and_dicharge_scada_hourly_telangana_2026.csv` appears anywhere in `public-main`'s history.
   - `0` secrets / `.env` files exist in `public-main`.
   - Frozen Backend V1 files (`backend/main.py`, `backend/services/*`, all 3 ML model `.joblib` files) are **byte-for-byte identical** to `backend-v1.0.0` / `master`.
5. Push `public-main:main` to `https://github.com/Maduriashritha/seasonshield.git` so the GitHub default branch is `main` with a spotless history.

*(Local `master` keeps full P0–P4 + M1–M6 commit lineage on disk forever.)*

---

## 3. Exact Files to Include vs Exclude

### Included in `public-main`
- **Root config & deployment:** `.gitignore`, `.env.example`, `.dockerignore`, `Dockerfile`, `render.yaml`, `requirements.txt`, `requirements-ml.txt`
- **Backend V1 (frozen, unmodified):** `backend/main.py`, `backend/services/*`, `backend/models/*` (`1.42 MB` total, including all 3 protected `.joblib` artifacts), `backend/data/*` **except** the two >100 MB SCADA CSVs (see exclusions below).
- **Backend V2 (M1–M6 complete):** `backend/app_v2.py`, `backend/requirements-v2.txt` (with `psycopg[binary]>=3.2,<4.0`), `backend/.env.example`, `backend/v2/**` (incl. migrations `0001`–`0005`, `etl/load_water_telemetry.py`, `water_intelligence.py`, `schemas_m6.py`, `router_m6.py`), `backend/tests/**` (incl. `test_milestone6.py`).
- **Frontend (all 10/10 live pages preserved):** `frontend/index.html`, `frontend/package.json`, `frontend/pnpm-lock.yaml`, `frontend/tsconfig.json`, `frontend/vite.config.ts`, `frontend/vercel.json`, `frontend/.env.example`, `frontend/INTEGRATION.md`, `frontend/public/*`, `frontend/src/**`.
- **Single required `.figma` file (see note below):** **`frontend/.figma/make/site.json`** (`310` bytes).
- **Approved documentation & reports:** `BACKEND_FREEZE.md`, `MILESTONE_1..6_*.md`, `PHASE_0_1..3_*.md`, `FRONTEND_INTEGRATION_AUDIT.md`, `FULL_APPLICATION_TEST_REPORT.md`, `SECURITY_REVIEW_REPORT.md`, `LOCALHOST_TESTING_REPORT.md`, `LOCATION_DATA_ACCURACY_AUDIT.md`, `DEPLOYMENT_GUIDE.md`, `DEPLOYMENT_READINESS_AUDIT.md`, `GITHUB_SECURITY_AUDIT.md`, `PUBLIC_REPOSITORY_PLAN.md`, `LARGE_DATASET_STORAGE_PLAN.md`, `PRODUCTION_HOSTING_COST_COMPARISON.md`, `SEASONSHIELD_FINAL_COMPLETION_REPORT.md`.

> [!IMPORTANT]
> **`frontend/.figma/` Finding (Build Dependency Confirmed):**  
> `frontend/vite.config.ts` line 7 directly executes:  
> `import siteConfiguration from './.figma/make/site.json'`  
> - **All 10 other files** inside `frontend/.figma/` (`README.md`, `analyze-routes`, `deploy`, `deploy-preview`, `deploy.json`, `dev`, `dev.json`, `format`, `install`, `langserver`) are **NOT** needed and will be **EXCLUDED** from the public repo (preserved locally).  
> - Only the 10-line metadata file `frontend/.figma/make/site.json` (`310` bytes, zero secrets/scripts) is required for `vite build` / `vite dev` to succeed without modifying `vite.config.ts`. Alternatively, approve moving its 10 lines into `frontend/vite.config.ts` / `frontend/site.json` if you prefer excluding `frontend/.figma/` 100%.

### Explicitly Excluded from `public-main` (Preserved Locally!)
| Excluded Path / Pattern | Size | Reason |
|---|---:|---|
| `backend/data/processed/telangana_water_data.csv` | `164.21 MB` | Exceeds GitHub 100 MB limit; offline-only duplicate of raw SCADA CSV |
| `backend/data/water_level_and_dicharge_scada_hourly_telangana_2026.csv` | `162.39 MB` | Exceeds GitHub 100 MB limit; offline-only ETL input (loaded into PostgreSQL) |
| `backend/.env` | secret | Local credentials (`GEMINI_API_KEY`, `JWT_SECRET`) |
| `frontend/.env.local` | local env | Local backend URL |
| `frontend/node_modules/` | large | Reproducible via `pnpm install --frozen-lockfile` |
| `frontend/dist/` | generated | Reproducible via `pnpm run build` |
| `frontend/*.zip` | archive | Original Figma Make ZIP backups |
| `frontend/.figma/**` **except** `site.json` | ~2.3 KB | Figma Make platform helper scripts (unused by Vite/Vercel) |
| `backend/data/v2/*.db` (`-wal`, `-shm`) | `8.94 MB` | Local dev SQLite DB (prod uses PostgreSQL) |
| `.venv/`, `.venv-ml/`, `backend/venv/` | large | Local Python environments |
| `__pycache__/`, `*.pyc`, `.pytest_cache/`, `backend/data/cache/` | cache | Local runtime caches |
| `SEASONSHIELD_ADVANCED_BACKEND_ROADMAP.md` | doc | Intentionally kept separate across M1–M6 |

---

## 4. Proposed Commit Split on `public-main`

Because `public-main` is a clean orphan branch (no >100 MB history), we can create **3 clean logical commits** on it (total working tree size excluding the 2 CSVs: ~`134 MB` across datasets/shapefile/source/frontend):

1. **`feat: initial SeasonShield sanitized public release (Backend V1 frozen + V2 M1-M6)`**
   - `backend/` (frozen V1 + V2 M1–M6 + migrations `0001`–`0005` + tests + models + runtime datasets excl. 2 large CSVs)
   - `requirements.txt`, `requirements-ml.txt`, `.gitignore`, `.env.example`, `.dockerignore`, `Dockerfile`, `render.yaml`
2. **`feat(frontend): add React 19 + Vite SeasonShield application (10/10 live pages)`**
   - `frontend/` (incl. `vercel.json`, `.env.example`, `pnpm-lock.yaml`, `site.json` only from `.figma/`)
3. **`docs: add SeasonShield verification, audit, and deployment plans`**
   - Root milestone, phase, security, location accuracy, and deployment markdown reports.

*(Note: Verify exact `git add` list before committing; no `git add .` or `git add -A`.)*

---

## 5. Verification Checklist Before Push (To Run After Approval)

- [ ] Confirm `gh api user --jq .login` == **`Maduriashritha`** (or browser login verified).
- [ ] Verify original `master` HEAD is still `66e76bb` and tag `backend-v1.0.0` still resolves to `17d95486eb390bb8c2508d97b474b2e6b0c65976`.
- [ ] Verify largest blob in `public-main` is `< 50 MB` (`RF25_ind2025_rfp25.csv` = `48.85 MB`), strictly `< 100 MB`.
- [ ] Verify `git ls-tree -r public-main` contains **0** references to `.env`, `.env.local`, `*.db`, `*.zip`, `node_modules/`, `dist/`, or the two excluded CSVs.
- [ ] Verify all 3 protected ML model SHA-256 hashes match exactly on `public-main`.
- [ ] Verify `backend/main.py` matches `backend-v1.0.0`.
- [ ] Verify `frontend/` production build passes from `public-main` (`pnpm run build`).
- [ ] Verify zero secrets in `public-main` commit diff.
- [ ] Check public repository visibility & dataset attribution note (`README.md` recommended before public launch).

---

## 6. Exact GitHub Repository Creation Plan

1. Authenticate as `Maduriashritha` (browser OAuth).
2. Create **empty** repository:
   - Owner: `Maduriashritha`
   - Name: `seasonshield`
   - Visibility: Public (confirm dataset redistribution attribution checklist in `GITHUB_SECURITY_AUDIT.md` first)
   - No template files (no README / `.gitignore` / License auto-generated on GitHub)
3. Add remote pointing to `https://github.com/Maduriashritha/seasonshield.git`.
4. Push **only** `public-main:main` (`git push -u origin public-main:main`). **Never** push local `master`.

---

## 7. Approval Needed

Please reply confirming:
1. Whether to keep **`frontend/.figma/make/site.json` only** (minimal 310-byte file, zero edits to `vite.config.ts`) OR inline it into `vite.config.ts` to exclude 100% of `.figma/`.
2. Approval to create the orphan branch `public-main` with the 3 commits above (keeping `master` untouched).
3. Whether you will authenticate via `gh auth login` or create the empty repo in the browser as `Maduriashritha`.
4. Approval to push `public-main:main` once all pre-push checks pass.
