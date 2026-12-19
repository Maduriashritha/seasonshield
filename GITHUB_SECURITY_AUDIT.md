# SeasonShield — GitHub Security & Publication Audit

**Audit Date:** 2026-12-19  
**Repository Branch:** `master` (HEAD: `66e76bb` — Milestone 5)  
**Remote Configured:** None (`git remote -v` is empty)  
**Publication Status:** **BLOCKED — Two >100 MB Tracked CSVs + Unverified GitHub Owner**

---

## 1. Secret & Credential Scan

| Scan Scope | Result | Notes |
|---|---|---|
| Working tree (`backend/`, `frontend/src/`, `frontend/dist/`, root docs) | **PASS (`0` hits)** | No hardcoded API keys, JWT secrets, passwords, or private keys detected. |
| Git commit history (all commits on `master`) | **PASS (`0` hits)** | No secret patterns detected in commit history. |
| `.env` files in Git history | **PASS** | Only `.env.example` has ever been committed. No `.env` or `.env.local` committed. |
| Frontend bundle (`frontend/dist/`) | **PASS (`0` hits)** | Contains only public client code; Gemini/JWT/DB/VAPID secrets never enter frontend builds. |

---

## 2. `.gitignore` Verification

Verified via `git check-ignore -v` against current [`.gitignore`](./.gitignore):

| Path | Status | Matching Rule |
|---|---|---|
| `backend/.env` | **IGNORED** (safe) | `.gitignore:7:.env` |
| `frontend/.env.local` | **IGNORED** (safe) | `.gitignore:8:.env.*` |
| `frontend/.env.example` | **ALLOWED** (safe to commit) | `.gitignore:9:!.env.example` |
| `frontend/node_modules/` | **IGNORED** (safe) | `.gitignore:16:frontend/node_modules/` |
| `frontend/dist/` | **IGNORED** (safe) | `.gitignore:17:frontend/dist/` |
| `frontend/*.zip` | **IGNORED** (rule present) | `.gitignore:18:frontend/*.zip` |
| `backend/data/v2/*.db` (`-wal`, `-shm`) | **IGNORED** (safe) | `.gitignore:13-15` |
| `.venv/`, `.venv-ml/`, `backend/venv/` | **IGNORED** (safe) | `.gitignore:1-3` |

*(No secrets are tracked; ensure `git status` is re-checked before every commit so no temporary DBs or env files slip in.)*

---

## 3. Git Author Identity & Ownership Check

Current local Git config:
- `user.name`: `<local-git-author-name>`
- `user.email`: `319067259+Maduriashritha@users.noreply.github.com`

> [!WARNING]
> Do **not** assume the local Git author email identifies the intended owner of the public GitHub repository. Before creating or pushing to any remote repository, confirm the exact authenticated GitHub username (e.g., via browser login or `gh auth status`) and verify repository ownership.

---

## 4. Large File Audit (GitHub 100 MB Hard Limit)

GitHub rejects any push containing a blob > `100 MB` (`GH001`).

| File | Bytes | Decimal MB | Binary MiB | Tracked in Git? | Action Required |
|---|---:|---:|---:|---|---|
| `backend/data/processed/telangana_water_data.csv` | `164,206,074` | `164.21` | `156.60` | **Yes** | **MUST resolve before push** (LFS or exclude) |
| `backend/data/water_level_and_dicharge_scada_hourly_telangana_2026.csv` | `162,387,214` | `162.39` | `154.86` | **Yes** | **MUST resolve before push** (LFS or exclude) |
| `backend/data/RF25_ind2025_rfp25.csv` | `48,847,710` | `48.85` | `46.58` | Yes | Under 100 MB (allowed; consider LFS/external later) |
| `backend/data/TELANGANA/TELANGANA.shp` | `38,130,240` | `38.13` | `36.36` | Yes | Under 100 MB (allowed) |
| `backend/data/rainfall_districtwise_daily_imd.csv` | `14,350,225` | `14.35` | `13.69` | Yes | Under 100 MB (allowed) |
| `backend/data/v2/seasonshield_v2.db` | `8,790,016` | `8.79` | `8.38` | Ignored | Not committed (generated via migrations + ETL) |

- Current `.git/` size: `32.57 MB` (compressed packfile).
- Local `git-lfs/3.7.1` is installed.
- Note: Even if the two >100 MB CSVs are removed with a normal `git rm`, they **remain in earlier commits on `master`** and GitHub will still reject pushing `master`'s full history. Resolving this requires either:
  - **Option A — Git LFS migration** (`git lfs migrate import`) — **rewrites Git history** (requires explicit approval + LFS quota awareness).
  - **Option B — Clean public branch / orphan release** (Recommended) — publishes the complete current codebase without the two raw >100 MB SCADA CSVs while keeping local `master` and its full history intact untouched on disk. Production DB only requires the `2,654` daily rollup rows loaded via ETL.

---

## 5. Dataset Redistribution & Attribution Checklist (Public Repo)

Before making the repository **public**, verify redistribution terms and add source attribution notes for bundled third-party datasets:

- [ ] **IMD gridded/district rainfall** (`RF25_ind2025_rfp25.csv`, `rainfall_districtwise_daily_imd.csv`) — confirm attribution and open-data license terms (India Meteorological Department).
- [ ] **NHP / Telangana SCADA water telemetry** (`162.39 MB` / `164.21 MB` CSVs) — confirm redistribution permission (especially if opting for Git LFS or external release hosting).
- [ ] **LGD `TELANGANA` administrative shapefile** (`TELANGANA.shp` + sidecars) — verify Government of India open data attribution (Local Government Directory).
- [ ] **PJTSAU / ICRISAT crop variety metadata** — verify source citation.
- [ ] **Agmarknet market price snapshot** — confirm attribution and snapshot date (`18/12/2026`).
- [ ] **Open-Meteo / NASA POWER / ISRIC SoilGrids v2** — verify attribution in `README.md` / Data & Sources page.

---

## 6. Working Tree Items Requiring Review Before Staging

- `frontend/.figma/` contains Figma Make export helper scripts and metadata (`analyze-routes`, `deploy`, `deploy-preview`, `deploy.json`, `dev`, `dev.json`, `format`, `install`, `langserver`, `site.json`, `README.md`). Decide whether to commit or exclude these export helpers.
- `SEASONSHIELD_ADVANCED_BACKEND_ROADMAP.md` has been intentionally kept separate/untracked across M1–M6 commits and should remain excluded unless explicitly requested.
- All prior audit/completion reports in root are untracked and clean for a docs commit.
- Frozen tag `backend-v1.0.0` (`17d95486eb390bb8c2508d97b474b2e6b0c65976`) and commits M1–M5 remain completely intact.
