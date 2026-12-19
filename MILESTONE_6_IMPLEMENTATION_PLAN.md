# SeasonShield Backend V2 — Milestone 6 Implementation Plan (Water Intelligence)

> **Milestone:** Milestone 6 of 6 — Water Intelligence (Stage-1 Historical NHP Surface-Water Telemetry Only)
> **Mode:** **READ-ONLY AUDIT & PLANNING ONLY (External-Review Ready)** — zero source code, datasets, models, or migrations modified; zero packages installed; zero files staged or committed.
> **Approved Baselines:** `backend-v1.0.0` (`17d95486eb390bb8c2508d97b474b2e6b0c65976`) · M1 (`7001eba`) · M2 (`e8961f5`) · M3 (`0acf078`) · M4 (`475d23e`) · M5 (`66e76bb450ea65e9fb3e8b8600c69a6dbb467357`)
> **Date:** `2026-12-19`

---

## 1. Repository State Verification
- **Branch:** `master`
- **HEAD:** `66e76bb` (`feat(backend): complete SeasonShield v2 milestone 5 browser push notifications`)
- **History intact:** `66e76bb` (M5) → `475d23e` (M4) → `0acf078` (M3) → `e8961f5` (M2) → `7001eba` (M1) → `2897646` (freeze manifest) → `17d9548` (`backend-v1.0.0`)
- **`backend-v1.0.0` tag:** `17d95486eb390bb8c2508d97b474b2e6b0c65976` (unchanged)
- **Working tree:** Only `?? MILESTONE_6_IMPLEMENTATION_PLAN.md` and intentionally excluded `?? SEASONSHIELD_ADVANCED_BACKEND_ROADMAP.md`.

---

## 2. Complete Empirical Water Dataset Audit

### 2.1 Files Discovered Under `backend/data/`
| File | Size | Rows | Format / Status |
|---|---:|---:|---|
| `backend/data/processed/telangana_water_data.csv` | `164,206,074` B (`~164 MB`) | `627,633` | Primary ETL input (`22` columns, `0` nulls) |
| `backend/data/water_level_and_dicharge_scada_hourly_telangana_2026.csv` *(sic: `dicharge`)* | `162,387,214` B (`~162 MB`) | `627,633` | Raw NHP hourly SCADA export (same row count & 22 columns) |
| `backend/data/gwl_manual_quarterly_telangana_gw_ts_2026_2030.csv` | `243` B | **`0` data rows** | **Header-only empty file** (`21` columns, zero measurements) |

### 2.2 Schema & Data Types (`telangana_water_data.csv`, 22 Columns, `0` Nulls)
- **String (`object`):** `Station Code`, `Station Name`, `Station Type`, `State`, `District`, `Reservoir`, `FFS Type`, `Project Name`, `Telemetric`, `Agency Name`, `Regional Office`, `Circle Office`, `Divisional Office`, `Subdivisional Office`, `Data Acquisition Time`, `Data Type`, `Description`, `Parameter Type`, `Unit`.
- **Numeric (`float64`):** `Latitude`, `Longitude`, `Data Value` (`min=0.0`, `max=495001.38`, `neg_count=0`).

### 2.3 SCADA Sensor Deduplication Audit (Prior Assumption Disproved)
Earlier high-level audits reported `~90%+` duplicates using the coarse key `(Station Code, Data Acquisition Time, Parameter Type)`. Sensor-level verification proves that was a **key-granularity bug**:

| Key Checked | Duplicate Rows | % of Total | Interpretation |
|---|---:|---:|---|
| `(Station Code, Timestamp, Parameter Type)` | `616,110` | `98.16%` | **Coarse collision** — collapses `109` distinct SCADA sensor codes into only 2 labels (`RES_HGH`, `RES_WLEV`). |
| `(Station Code, Timestamp, Description)` | `28,790` | `4.59%` | Dual-unit sensors share identical description text (e.g., `1AW` `cusec` & `1AX` `m3/sec` both say `Cumulative Gate Discharge`). |
| **`(Station Code, Timestamp, Data Type)`** | **`0`** | **`0.00%`** | **True sensor key: zero duplicates, zero conflicting values, zero unit conflicts per `Data Type`.** |
| Exact full row | `0` | `0.00%` | Zero exact full-row duplicates. |

**Mandatory ETL Deduplication Rule:**
- Validate uniqueness strictly on **`(Station Code, Data Acquisition Time, Data Type)`** — **never** on `(Station Code, Timestamp, Parameter Type)` or `Description`.
- Fail fast or quarantine (logging counts & reason, never silently dropping) if any future dataset refresh introduces duplicate `(Station Code, Data Acquisition Time, Data Type)` rows or conflicting units inside a single `Data Type`.

### 2.4 Date Coverage, Measurement Units & Redundant Sensor Pair
- **Temporal span (all 5 stations):** `2026-03-25 16:00:00` → `2026-08-19 12:00:00` (**`146.83` days**, `1,242` unique global timestamps; `1,127–1,188` timestamps per station).
  - **Non-live safeguard:** Always tagged `data_type: "HISTORICAL_NHP_SCADA_SNAPSHOT_2026"` and **`is_live_telemetry: false`**.
- **Units across sensors (`0` unit conflicts inside any individual `Data Type`):**
  - `cusec`: `310,936` rows · `mm`: `190,021` rows · `m`: `86,370` rows · `ft`: `34,548` rows · `m3/sec`: `5,758` rows.
- **Confirmed dual-unit redundancy (`1AW` vs `1AX`):**
  - `1AW` (`Cumulative Gate Discharge`, `cusec`, `5,758` rows, median `20,477.5`) ≡ `1AX` (`Cumulative Gate Discharge`, `m3/sec`, `5,758` rows, median `579.8573`; check: `20477.5 × 0.028316846592 = 579.8582`).

### 2.5 Zero-Value & Inactive Sensor Audit
- Only **`27` of `109` `Data Type` codes** record any non-zero value overall (`82` codes are `100%` zero; overall non-zero rate = **`5.42%`**).
- Level sensor zero rates by station:
  - Dams (`SC-DA-TLNG-KN`, `SC-DA-TLNG-LM`, `SC-DA-TLNG-SR`): `1AL` (`Inflow level`, `ft`) and `1AP` (`DownStream Level Dam/Barrage`, `ft`) are `0.0%` zero (populated); `1AT` is `100.0%` zero.
  - Head regulator (`SC-RG-TLNG-KN`): `1AT` (`DownStream Level Canal`, `ft`) is `0.0%` zero (populated); `1AL` and `1AP` are `100.0%` zero.
  - Canal regulator (`SC-CA-TLNG-LM`): `1AL`, `1AP`, and `1AT` are all `100.0%` zero.
- `PFI` (`Pond Level`, `ft`, `3,443` non-zero rows) is populated across the 3 dams.

> **Safeguard — Zero Readings Are NOT Missing Without Evidence:**
> Raw `0.0` readings are **preserved as numeric zeros**, never converted to `NULL`/`NaN` or declared "missing" without external sensor-fault evidence (e.g., a closed gate genuinely reads `0.0 mm` / `0.0 cusec`). Instead, sensors with `nonzero_count == 0` across a station's snapshot are classified with **`data_quality_flag = "CONSTANT_ZERO_UNVERIFIED"`** (`zero_fraction = 1.0`, preserving `obs_count`, `min=0.0`, `max=0.0`) so consumers see transparently that constant zero could reflect closed gates, unassigned channels, or unreported measurements. Constant-zero channels are excluded from default *trend headlines* unless explicitly requested (`include_constant_zero=true`).

### 2.6 Station Metadata & Geographic Coverage (`3/33` Districts Only)
| Station Code | Station Name | Derived `station_role` | District | Lat | Lon | Rows | Unique TS |
|---|---|---|---|---:|---:|---:|---:|
| `SC-CA-TLNG-LM` | Lower Manair Canal Head Regulator | `CANAL_REGULATOR` | `KARIMNAGAR` | `18.396712` | `79.133206` | `126,441` | `1,161` |
| `SC-DA-TLNG-LM` | Lower Manair Dam_2 | `DAM` | `KARIMNAGAR` | `18.396712` | `79.133206` | `126,551` | `1,162` |
| `SC-DA-TLNG-KN` | Kaddam Narayan Reddy Dam | `DAM` | `NIRMAL` | `19.106870` | `78.787530` | `122,628` | `1,127` |
| `SC-RG-TLNG-KN` | Kaddam Narayan Reddy Head Regulator | `HEAD_REGULATOR` | `NIRMAL` | `19.110109` | `78.793346` | `122,736` | `1,127` |
| `SC-DA-TLNG-SR` | Sri Ram Sagar Dam | `DAM` | `NIZAMABAD` | `18.966394` | `78.344783` | `129,277` | `1,188` |

### 2.7 Documented Data Quality Defects
1. **Geographic sparsity:** Only **`5` stations across `3/33` districts** (`KARIMNAGAR`, `NIRMAL`, `NIZAMABAD`); **`30/33` districts have ZERO station coverage**.
2. **Groundwater dataset empty:** `gwl_manual_quarterly_telangana_gw_ts_2026_2030.csv` has `0` data rows → `groundwater_available: false`.
3. **Misleading source flag:** Every row reads `Reservoir = "No"`, even for dams. Preserve raw value in `source_reservoir_flag` and derive `station_role` explicitly from station-code prefix (`SC-DA-*` → `DAM`, `SC-CA-*` → `CANAL_REGULATOR`, `SC-RG-*` → `HEAD_REGULATOR`).
4. **Co-located coordinates:** `SC-CA-TLNG-LM` and `SC-DA-TLNG-LM` share `(18.3967124, 79.1332059)`.
5. **No capacity / allocation data:** Missing live-storage curves (TMC), FRL/MDDL levels, canal release schedules, command-area polygons, Mission Kakatiya tank storage, and farmer demand data.
6. **Snapshot staleness:** Ends `2026-08-19 12:00:00` (must always return `is_live_telemetry: false` and `last_observation_utc`).

---

## 3. Strictly Additive Architecture & Protected Baselines

All M6 additions live strictly under `backend/v2/` (plus `+2` lines in `backend/app_v2.py` and additive ORM classes in `backend/v2/db/models.py`). **Zero edits** to:
- `backend/main.py` and frozen V1 (`backend-v1.0.0`, `1.4.0`, exact `18` paths)
- `backend/services/*` (reused read-only: `calculate_distance()` in `weather_data.py`)
- All datasets (`telangana_water_data.csv`, `gwl_*.csv`, shapefiles, weather/ML CSVs)
- All ML models & SHA-256 hashes (`dry_spell_14d v3.0.0`, `excess_rain_14d v2.0.0`, P2 backup)
- All M1–M5 routers, services, schemas, tests, and migrations (`0001–0004`)
- `.venv` (Python 3.14.7) and `SEASONSHIELD_ADVANCED_BACKEND_ROADMAP.md`
- **Zero new Python dependencies required.**

```mermaid
flowchart TD
    CSV["telangana_water_data.csv (READ-ONLY, 627,633 rows)"] --> ETL["backend/v2/etl/load_water_telemetry.py (chunksize=100,000)"]
    GW["gwl_manual_quarterly_*.csv (0 rows)"] -. "explicitly UNAVAILABLE" .-> API
    ETL --> VAL["Sensor-key check + 1AW/1AX parity check + Unit normalization + Constant-zero tagging"]
    VAL --> T1[("water_stations (5 rows)")]
    VAL --> T2[("water_station_sensors (per station x data_type)")]
    VAL --> T3[("water_daily_telemetry (compact daily min/avg/max + orig & canonical units)")]

    T1 & T2 & T3 --> SVC["backend/v2/water_intelligence.py"]
    FARM["M1 farms (lat, lon, water_source)"] --> SVC
    SVC --> API["backend/v2/router_m6.py (/api/v2/water/* & /farms/{id}/water-context)"]
```

### 3.1 Unit Normalization Rules (Original Values & Units Always Preserved!)
| Physical Quantity | Source Unit | Factor to Canonical | Canonical Unit |
|---|---|---:|---|
| Length / Level / Gate Height | `mm` | `× 0.001` | `m` |
| Length / Level | `ft` | `× 0.3048` | `m` |
| Length / Level | `m` | `× 1.0` | `m` |
| Discharge / Flow | `cusec` | `× 0.028316846592` | `m3/sec` |
| Discharge / Flow | `m3/sec` | `× 1.0` | `m3/sec` |

*Unknown units fail fast with `ValueError` during ETL — never guessed or defaulted to `1.0`.*
*Every stored daily row keeps **both** `original_unit` (`value_min/avg/max`) **and** `canonical_unit` (`canonical_min/avg/max`).*

### 3.2 Redundant Sensor Handling (`1AW` and `1AX`)
- Keep **both** `1AW` (`cusec`) and `1AX` (`m3/sec`) in `water_station_sensors` with **`canonical_metric = "gate_discharge_rate"`** *(note: `cusec` and `m3/sec` measure instantaneous discharge rate, **not** cumulative water volume; the original raw SCADA description string `"Cumulative Gate Discharge"` is preserved verbatim in `description` alongside `original_unit` for provenance)*.
- Mark **`1AW.is_redundant_of = "1AX"`** (canonical metric source is `1AX` native SI `m3/sec`).
- During ETL, verify numerical parity per `(station_code, timestamp)` between `1AW × 0.028316846592` and `1AX` (tolerance `max(0.5 m3/sec, 0.5%)`), recording `parity_max_abs_diff` and `parity_mismatch_count` in the ETL summary!
- Default daily telemetry ingestion loads **non-redundant active sensors** (`is_redundant_of IS NULL` and `data_quality_flag == "ACTIVE"`); callers requesting `1AW` explicitly see `is_redundant_of: "1AX"` and receive transparent provenance pointing to `1AX`.

### 3.3 Water Trend Calculation Methodology (Deterministic & Guarded)
Calculated per `(station_code, data_type)` over a requested window (default: **last `14` recorded dates** inside the requested range or full snapshot end):
1. Select ordered daily rows where `canonical_avg` is finite and (unless `include_constant_zero=true`) sensor `data_quality_flag == "ACTIVE"`.
2. **Minimum sample guard:** If fewer than **`7`** distinct `obs_date` rows exist → return `trend_summary: null` with `trend_unavailable_reason: "INSUFFICIENT_OBSERVATION_DAYS (<7)"`.
3. Compute:
   - `first_date`, `last_date`, `sample_days_count`, `calendar_span_days = (last_date - first_date).days + 1`
   - `first_value = round(first.canonical_avg, 4)`, `last_value = round(last.canonical_avg, 4)`
   - `delta = round(last_value - first_value, 4)`
   - `slope_per_day = round(delta / max(calendar_span_days - 1, 1), 4)`
   - Deadband (`eps`): `0.05 m` for `canonical_unit == "m"`, `1.0 m3/sec` for `canonical_unit == "m3/sec"`
   - `direction`: `"RISING"` if `delta > eps`, `"FALLING"` if `delta < -eps`, else `"STABLE"`
4. Always attach `unit`, `is_live_telemetry: false`, `note: "Descriptive change across historical daily averages only; NOT reservoir % storage or future water forecast."`

### 3.4 Farm-to-Station Distance Calculation & Limitations
- Reuse frozen `services/weather_data.py:calculate_distance(farm.lat, farm.lon, station.lat, station.lon)` (great-circle Haversine km).
- Tie-breaking for co-located stations (`SC-DA-TLNG-LM` vs `SC-CA-TLNG-LM`): prefer `station_role == "DAM"` when distance difference `< 0.01 km`, while also listing `co_located_stations[]`.
- Proximity & coverage distinction (NEVER conflate district coverage with proximity!):
  - **`district_station_coverage_available`**: `True` **only** if `farm.district` (from `villages_lgd`) matches one of the `3` districts with an actual NHP station (`KARIMNAGAR`, `NIRMAL`, `NIZAMABAD`). A farm in an uncovered district MUST return `district_station_coverage_available: false` even if a neighbouring-district station lies `< 50 km` away!
  - **`nearby_station_available`**: `True` if any station exists within `<= 50.0 km` (even in a neighbouring district).
  - **`within_coverage_radius`**: `bool(distance_km <= 50.0)` (**strictly a spatial proximity indicator** — never district membership or hydraulic command-area membership).
- **Mandatory non-claim & limitations returned on every response:**
  - Straight-line Haversine distance ignores **canal command-area boundaries, river flow direction, watershed divides, elevation, and physical pipeline/canal connectivity**.
  - **Never implies** a nearby dam/regulator measures, supplies, or guarantees a farm's actual water availability.
  - Mandatory `spatial_provenance` block with **`field_level_calibrated: false`**, `user_entity_level: "FARM"`, `water_source_resolution: "5_NHP_SURFACE_WATER_STATIONS_3_DISTRICTS"`, `is_live_telemetry: false`.

---

## 4. Database Models & Migration (`backend/v2/migrations/versions/0005_milestone6_water_intelligence.py`)

Reversible (`down_revision = "0004_milestone5_web_push"`), `render_as_batch=True` on SQLite:

1. **`water_stations`** (`5` rows)
   - `station_code (String(32) PK)`, `station_name (String(120))`, `station_role (String(32))`, `source_reservoir_flag (String(8))`, `district (String(80), indexed)`, `state (String(40))`, `lat (Float)`, `lon (Float)`, `agency_name (String(80))`, `project_name (String(40))`, `telemetric (String(16))`, `first_ts_utc (DateTime(tz))`, `last_ts_utc (DateTime(tz))`, `unique_timestamps (Integer)`, `total_source_rows (Integer)`, `active_sensor_count (Integer)`, `constant_zero_sensor_count (Integer)`, `source_file (String(120))`, `etl_loaded_at_utc (DateTime(tz))`.
2. **`water_station_sensors`** (exact observed `(station_code, data_type)` pairs; up to `5 × 109 = 545` rows)
   - `id (String(36) PK)`, `station_code (FK CASCADE)`, `data_type (String(16))`, `description (String(160))`, `parameter_type (String(32))`, `original_unit (String(16))`, `canonical_unit (String(16))`, `canonical_metric (String(64))`, `is_redundant_of (String(16) nullable)`, `row_count (Integer)`, `nonzero_count (Integer)`, `zero_fraction (Float)`, `raw_min (Float)`, `raw_max (Float)`, `data_quality_flag (String(32))` (`ACTIVE` | `CONSTANT_ZERO_UNVERIFIED`).
   - Constraint: `UNIQUE(station_code, data_type)`.
3. **`water_daily_telemetry`** (compact daily aggregates for active non-redundant sensors only; keeps SQLite lean!)
   - `id (String(36) PK)`, `station_code (FK CASCADE)`, `data_type (String(16))`, `obs_date (Date)`, `obs_count (Integer)`, `nonzero_count (Integer)`, `original_unit (String(16))`, `value_min (Float)`, `value_avg (Float)`, `value_max (Float)`, `canonical_unit (String(16))`, `canonical_min (Float)`, `canonical_avg (Float)`, `canonical_max (Float)`, `source_file (String(120))`.
   - Constraints/Indexes: `UNIQUE(station_code, data_type, obs_date)`, `INDEX(station_code, obs_date)`.

---

## 5. Proposed Additive API Endpoints (`backend/v2/router_m6.py` Under `/api/v2/*`)

| Method & Route | Auth | Params / Validation | Key Response Fields & Error Codes |
|---|---|---|---|
| `GET /api/v2/water/coverage` | Public | — | `covered_districts` (`["KARIMNAGAR","NIRMAL","NIZAMABAD"]`), `covered_districts_count: 3`, `total_telangana_districts: 33`, `uncovered_districts_count: 30`, `stations_count: 5`, `groundwater_available: false`, `groundwater_source_rows: 0`, `reservoir_capacity_available: false`, `canal_schedule_available: false`, `is_live_telemetry: false`, `snapshot_date_range`, `limitations[]`, `spatial_provenance` (`field_level_calibrated: false`). |
| `GET /api/v2/water/stations` | Public | `district?` (max `80`) | `coverage_available: bool`, `total`, `stations[]` (with `station_role`, `source_reservoir_flag`, `active_sensor_count`, `constant_zero_sensor_count`, `is_live_telemetry: false`), `spatial_provenance`. For any of the 30 uncovered districts: `200`, `coverage_available: false`, `total: 0`, `stations: []`. |
| `GET /api/v2/water/stations/{station_code}/sensors` | Public | `active_only=true`, `include_redundant=false` | `station_code`, `total`, `sensors[]` (`data_type`, `description`, `original_unit`, `canonical_unit`, `is_redundant_of`, `nonzero_count`, `zero_fraction`, `raw_min`, `raw_max`, `data_quality_flag`). `404` unknown station. |
| `GET /api/v2/water/stations/{station_code}/telemetry` | Public | **`data_type` (REQUIRED, non-empty)**, `start_date?`, `end_date?`, `canonical_unit=true`, `trend_days=14` (`7..90`), `limit<=180` | Single-sensor daily series & trend ONLY (never mixes different `data_type` sensors or incompatible units in one trend!). Returns `data_type: "HISTORICAL_NHP_SCADA_SNAPSHOT_2026"`, `sensor_data_type`, `is_live_telemetry: false`, `sensor_meta`, `unit_shown`, `original_unit`, `canonical_unit`, `trend_summary` (`null` if `< 7` days or constant zero), `series[]`, `spatial_provenance`. `400` bad date range, `404` unknown station/sensor, `422` missing `data_type`. |
| `GET /api/v2/farms/{farm_id}/water-context` | Bearer JWT (owner) | — | `farm_id`, `farm_district`, `declared_water_source`, **`district_station_coverage_available`**, **`nearby_station_available`**, **`within_coverage_radius`** (`<= 50 km`), `nearest_station`, `co_located_stations[]`, `distance_km`, `distance_limitation_note`, `groundwater_available: false`, `reservoir_capacity_available: false`, `allocation_available: false`, `is_live_telemetry: false`, `snapshot_trends[]`, `advisories[]` (strictly descriptive when `nearby_station_available` is true, explicitly noting cross-district status when `district_station_coverage_available` is false; empty when neither), `limitations[]`, `spatial_provenance` (`field_level_calibrated: false`). `401` unauth, `403` IDOR, `404` missing farm. |

---

## 6. Reviewable Implementation Stages & Dependencies

| Stage | Scope | Files Created / Modified | DB Changes | Dependencies | Acceptance Criteria | Est. Effort |
|---:|---|---|---|---|---|---:|
| **6.1** | ORM models & Alembic `0005` | Edit `backend/v2/db/models.py`; New `backend/v2/migrations/versions/0005_milestone6_water_intelligence.py` | 3 additive tables | Existing M1–M5 DB | `0004 → 0005 → 0004 → 0005` round-trip preserves all M1–M5 data & `10,455` villages | `0.25 day` |
| **6.2** | Raw-vs-Processed Audit + Chunked Idempotent ETL | New `backend/v2/etl/load_water_telemetry.py` | Loads `5` stations, `water_station_sensors`, compact daily active series | `pandas`, `sqlalchemy`, Stage 6.1 | **Pre-ETL raw-vs-processed verification required** (do NOT assume equal row counts mean identical contents!): compute SHA-256 of both `telangana_water_data.csv` and `water_level_and_dicharge_scada_hourly_telangana_2026.csv`, compare parsed schemas, run row-by-row comparison on true sensor key `(Station Code, Data Acquisition Time, Data Type)`, analyze any data-value/metadata diffs, explicitly designate the authoritative ETL input, and document the `~1.8 MB` byte-size difference. Then chunked (`chunksize=100_000`) idempotent load: `0` sensor-key dupes; `1AW`/`1AX` parity verified & `1AW` flagged `is_redundant_of="1AX"` under `canonical_metric="gate_discharge_rate"`; zero readings preserved (never turned into `NULL`); exact unit conversions | `0.6 day` |
| **6.3** | Domain Service | New `backend/v2/water_intelligence.py` | None (read-only) | `services/weather_data.py:calculate_distance`, `village_intelligence.py` | Coverage summary, station/sensor lookups, deterministic trend (`>= 7` days, deadband), Haversine distance + DAM tie-break, `groundwater_available: false`, `is_live_telemetry: false`, `field_level_calibrated: false` | `0.4 day` |
| **6.4** | Schemas, Router & Mount | New `schemas_m6.py`, `router_m6.py`; Edit `app_v2.py` (`+2` lines) | None | Stage 6.3, `auth.py` | All 5 routes live under `/api/v2/*`; `400/401/403/404` enforced; frozen V1 & M1–M5 contracts untouched | `0.3 day` |
| **6.5** | Tests, Live TCP & Reports | New `backend/tests/test_v2/test_milestone6.py`, completion + final verification reports | None | Stages 6.1–6.4 | Full M6 tests + `.venv-ml` & `.venv` regression green + live TCP probe + 3 protected model SHA-256 checks | `0.4 day` |
| **Total** | **Stage-1 Water Intelligence** | **0 new packages** | **3 compact tables** | — | — | **`~1.95 dev days`** |

---

## 7. Testing Strategy (`backend/tests/test_v2/test_milestone6.py`)
1. **Migration round-trip:** `0004 → 0005 → 0004 → 0005` preserving existing M1–M5 rows & `10,455` villages.
2. **ETL unit & idempotency tests (small synthetic fixture CSV + real DB verification):**
   - Rejects duplicate `(Station Code, Timestamp, Data Type)` keys and unknown units.
   - Verifies exact conversion factors (`mm → m`, `ft → m`, `cusec → m3/sec`).
   - Verifies `1AW`/`1AX` parity calculation, `canonical_metric == "gate_discharge_rate"` (with verbatim original `description` preserved), and `is_redundant_of="1AX"` flagging.
   - Verifies raw-vs-processed verification report records both SHA-256 hashes, schema diff, key-level row/value/metadata diff summary, authoritative input choice, and explanation of the `~1.8 MB` size difference.
   - Verifies `0.0` readings stay numeric `0.0` (never `None`/`NaN`) and constant-zero channels get `CONSTANT_ZERO_UNVERIFIED`.
   - Verifies running ETL twice yields zero duplicate rows.
3. **Trend calculation tests:** `< 7` days → `trend_summary: null`; rising/falling/stable deadband boundaries; constant-zero sensor excluded from default trend headlines.
4. **Distance & farm-context tests:** Haversine distance accuracy, co-located `DAM` tie-break, **three-way coverage test:**
   - Covered district + `<= 50 km` → `district_station_coverage_available: true`, `nearby_station_available: true`, `within_coverage_radius: true`.
   - **Uncovered neighbouring district + `<= 50 km`** (e.g., border village in Jagtial/Siddipet/Mancherial near Lower Manair/Kaddam/SRSP) → **`district_station_coverage_available: false`**, `nearby_station_available: true`, `within_coverage_radius: true` (cross-district note explicitly attached!).
   - Uncovered distant district + `> 50 km` (e.g., Adilabad) → `district_station_coverage_available: false`, `nearby_station_available: false`, `within_coverage_radius: false`, `advisories: []`.
   - All cases return `groundwater_available: false`, `is_live_telemetry: false`, `field_level_calibrated: false`.
5. **API, auth & IDOR tests:** All 5 routes, **`422` when `data_type` is omitted on `GET /telemetry`**, single-sensor-only trend verification, `404` unknown station/sensor, `400` bad date range, `401` unauth, `403` cross-user farm IDOR, uncovered district `coverage_available: false` on `/stations`.
6. **Non-regression & live TCP:** Full `.venv-ml` & `.venv` suites green; frozen V1 (`1.4.0`, exact `18` paths) & M1–M5 untouched; all 3 protected model SHA-256 hashes exact; live TCP probe of all 5 new routes.

---

## 8. Final Acceptance Criteria
1. Zero new dependencies (`requirements-v2.txt` unchanged); zero edits to `backend/main.py`, services, datasets, ML models, or M1–M5 files (except additive `models.py` & `app_v2.py` `+2` lines).
2. Reversible Alembic `0005` migration verified with M1–M5 data & `10,455` villages intact.
3. Idempotent chunked ETL completes cleanly with `0` sensor-key duplicates, verified `1AW`/`1AX` parity, preserved original units & values, and zero readings never silently turned into missing.
4. All 5 additive `/api/v2/*` routes pass unit, API, IDOR, and live TCP checks.
5. Every response exposes `is_live_telemetry: false`, `groundwater_available: false` (where relevant), `field_level_calibrated: false`, and honest `3/33` district coverage caveats.
6. Zero fabricated groundwater, reservoir storage (TMC), canal release, or village allocation claims.
7. Full `.venv-ml` & `.venv` suites pass and all 3 protected model SHA-256 hashes match byte-for-byte.

---

## 9. Remaining Technical Risks
1. **Extreme geographic sparsity (`3/33` districts):** Most Telangana farmers will see `coverage_available: false` until external CWC/India-WRIS datasets are ingested in a future Stage-2 effort.
2. **Stale static snapshot (`2026-03-25` → `2026-08-19`):** Snapshot dates lie in 2026 with no live refresh feed.
3. **Unresolved semantic ambiguity on `CONSTANT_ZERO_UNVERIFIED` sensors (esp. `SC-CA-TLNG-LM`):** External NHP documentation is needed to distinguish closed gates from unequipped/unreported channels.
4. **No physical hydraulic/connectivity model:** Haversine proximity cannot confirm whether a farm lies in a dam's actual command area.
5. **Raw vs processed CSV discrepancy (`~1.8 MB` size difference):** Stage 6.2 must **not** assume equal row counts (`627,633`) mean identical contents — require SHA-256 hashes of both files, parsed schema comparison, full row-by-row comparison on `(Station Code, Data Acquisition Time, Data Type)`, value/metadata diff analysis, explicit authoritative input selection, and a documented explanation of the `~1.8 MB` byte-size difference.

---

*Ready for external review and explicit user approval before starting Milestone 6 implementation.*
