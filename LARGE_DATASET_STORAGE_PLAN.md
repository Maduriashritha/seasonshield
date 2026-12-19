# SeasonShield — Large Dataset Storage Plan

**Prepared:** 2026-12-19  
**Decision Selected:** **Option B** (Exclude the two >100 MB raw SCADA CSVs from the public Git history; preserve originals locally and on `master`).

---

## 1. Oversized Dataset Inventory (> 100 MB)

| File | Exact Bytes | Decimal MB | Binary MiB | Relationship |
|---|---:|---:|---:|---|
| `backend/data/water_level_and_dicharge_scada_hourly_telangana_2026.csv` | `162,387,214` | `162.39 MB` | `154.86 MiB` | Authoritative raw NHP SCADA dump (`627,633` rows × `22` cols; 90% duplicate core keys; `LF` + `'0'`) |
| `backend/data/processed/telangana_water_data.csv` | `164,206,074` | `164.21 MB` | `156.60 MiB` | Value-identical copy (`0` diffs across all columns, `max_abs_diff = 0.0`; `CRLF` + `'0.0'`) |

### Other Large Tracked Datasets (< 100 MB — Included in Public Repo)
| File | Size (Decimal MB) | Size (Binary MiB) | Runtime Usage |
|---|---:|---:|---|
| `backend/data/RF25_ind2025_rfp25.csv` | `48.85 MB` | `46.58 MiB` | Historical IMD gridded rainfall |
| `backend/data/TELANGANA/TELANGANA.shp` (+ `.dbf` `5.74 MB`) | `38.13 MB` | `36.36 MiB` | LGD village polygon shapefile (for indexing `villages_lgd`) |
| `backend/data/rainfall_districtwise_daily_imd.csv` | `14.35 MB` | `13.69 MiB` | District-level daily IMD rainfall |
| `backend/data/ml/nasa_power_telangana_12districts_2010_2025.csv` | `5.80 MB` | `5.53 MiB` | ML historical fallback snapshot |
| `backend/data/processed/telangana_gridded_rainfall_2025.csv` | `3.70 MB` | `3.53 MiB` | 2025 gridded rainfall |
| `backend/models/` (all artifacts combined) | `1.42 MB` | `1.35 MiB` | Frozen production ML models |

- Total `backend/data/` on disk: **`467.75 MB`**
- Total tracked repo size **excluding** the two >100 MB CSVs: **`134 MB`** (well under GitHub's limits; largest single blob is `48.85 MB` < `100 MB`).

---

## 2. Exact Backend References (Runtime vs Offline)

Verified via full-repo `git grep` + untracked M6 source inspection:

| File | Line(s) | Classification | Purpose |
|---|---|---|---|
| `backend/services/prepare_datasets.py` | 109, 117 | **Offline script only** | Copies/prepares raw CSV into `processed/telangana_water_data.csv`. **Not imported** by `main.py` or `app_v2.py`. |
| `backend/v2/etl/load_water_telemetry.py` | 43–46 | **Offline ETL only** | Streams raw CSV in `100,000`-row chunks, validates keys/units/1AW–1AX parity, and idempotently populates 3 PostgreSQL/SQLite tables. **Not imported** by `router_m6.py`, `water_intelligence.py`, or `app_v2.py`. |
| `backend/data/PROVENANCE.md` | 35 | Documentation | Records dataset provenance and duplication findings. |
| `backend/v2/water_intelligence.py` | — | **Runtime (DB only)** | Reads **solely** from `water_stations`, `water_station_sensors`, and `water_daily_telemetry` tables in PostgreSQL/SQLite. Zero CSV reads. |
| `backend/v2/router_m6.py` | — | **Runtime (DB only)** | Serves all 5 M6 Water Intelligence endpoints from the DB. Zero CSV reads. |

### Production Runtime Verdict
- **Are the two 162–164 MB CSVs required at production API runtime?** **NO.**
- **Is any agricultural or M6 Water Intelligence functionality lost by excluding them from Git and Docker?** **NO** — provided the production PostgreSQL database is seeded **once** from the local copy (running `python -m v2.etl.load_water_telemetry` against `V2_DATABASE_URL`, or loading the compact `5` stations / `545` sensors / `2,654` daily rollup rows!).
- In fact, excluding them shrinks the Docker build context by **`326.6 MB`** and avoids wasting RAM/disk inside the cloud container.

---

## 3. Recommended Production Seeding & External Archive Strategy

### A. Production Database Seeding (Immediate — Zero Extra Cost)
1. Run Alembic migrations `0001` → `0005` against Supabase PostgreSQL from your local machine (or deploy job).
2. Run the existing idempotent loaders locally against `V2_DATABASE_URL`:
   - Village geometry loader (`10,455` LGD polygons from local `TELANGANA.shp`).
   - `python -m v2.etl.load_water_telemetry` (reads local `water_level_and_dicharge_scada_hourly_telangana_2026.csv`, writes only **`5` stations, `545` sensors, `2,654` daily rows** — `< 1 MB` in PostgreSQL!).
3. Total production PostgreSQL footprint: **`~9 MB`** (out of Supabase Free's `500 MB` limit — `< 2%` used!).

### B. External Archival Storage (For Reproducibility / Future Re-ETL)
If you want the raw `162.39 MB` authoritative CSV downloadable externally for contributors or CI re-ingestion:

| Option | Free Limit | Max Single File | Egress Cost | Notes |
|---|---|---|---|---|
| **GitHub Releases asset** *(Recommended if public redistribution is allowed)* | Unlimited (public repo) | **2 GiB** | Free | Upload `water_level_and_dicharge_scada_hourly_telangana_2026.csv.gz` (~10–20 MB compressed!) + SHA-256 checksum. Verify redistribution license first. |
| **Cloudflare R2** | **10 GB/mo** free | 5 GiB single-part / 5 TiB multi | **$0 egress** | S3-compatible; best if you want a **private** bucket for reproducible cloud ETL without public redistribution. |
| **Supabase Storage** | **1 GB** free | 50 MB default on Free (higher requires Pro) | 5 GB/mo | Default 50 MB upload cap on Free tier makes **raw** 162 MB CSV unsuitable unless gzipped < 50 MB. |

### Optional Note on `telangana_water_data.csv` (`164.21 MB`)
Because `load_water_telemetry.py` verified cell-by-cell (`0` diffs, `max_abs_diff = 0.0`) that `processed/telangana_water_data.csv` is an identical copy of the raw CSV (differing only in `CRLF` + `'0.0'`), **only the raw file** needs external archival — never duplicate both.

---

## 4. Retrieval / Reproducibility Verification Plan

1. **Runtime verification (production API):** Hit `GET /api/v2/water/stations`, `GET /api/v2/water/stations/{code}/telemetry?data_type=...`, and farm water-context endpoints on the deployed backend after seeding Supabase PostgreSQL — confirm `5` stations, `545` sensors, `2,654` daily rows, and zero file-system dependencies.
2. **Offline ETL verification:** Keep original CSVs locally untouched; if archived on GitHub Releases / R2, verify downloaded file SHA-256 matches the local original before running `load_water_telemetry.py`.
3. **Zero silent fallback:** Never fabricate or truncate telemetry rows; missing telemetry remains explicitly flagged.
