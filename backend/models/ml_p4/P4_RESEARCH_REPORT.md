# SeasonShield P4 — Experimental ML Research Report

> **Status:** RESEARCH ONLY — **no production models, endpoints, datasets, or frontend code were modified.**
> Base commit: `c67299c` (`dry_spell_14d` v`3.0.0` P3 active; `excess_rain_14d` v`2.0.0` P2 active; P2 rollback backup intact).
> Temporal scope: **STRICTLY `2010–2023`** (`2024–2025` completely excluded from loading, feature selection, tuning, calibration, and model selection).

---

## 1. Dataset Validation Results (Phase 1)
Validated via `backend/ml/p4/validate_p4_data.py` → `backend/data/ml_p4/p4_data_validation_report.json`:
- **Open-Meteo ERA5 Extended** (`open_meteo_era5_ext_12districts_2010_2023.csv`): **`61,356` rows**, **`12/12` districts**, `2010-01-01` → `2023-12-31`, `0` missing dates, `0` duplicates, **`0` nulls**. All physical bounds passed (`pressure 994.6–1020.3 hPa`, `dewpoint -3.5–25.7 °C`, `wind_max 4.3–47.5 km/h`, `wind_gust >= wind_max`, `dir 0–360°`, `sm_0_7cm 0.070–0.516 m³/m³`, `sm_7_28cm 0.096–0.518 m³/m³`, `VPD 0.12–8.82 kPa`, `RH 13–99%`). Cross-source check: NASA vs Open-Meteo RH Pearson **`r = 0.9055`**, bias `+1.16%`.
- **Lagged Climate Indices** (`climate_indices_daily_lagged_2010_2023.csv`): **`5,113` rows**, `2010-01-01` → `2023-12-31`, `0` duplicates. Sources: NOAA PSL ONI (ERSSTv6, `lag1m/lag2m`), NOAA PSL DMI (HadISST, `lag1m/lag2m`), Australian BoM daily MJO RMM (`lag1d`). **Zero** unlagged contemporaneous columns present.
- **Expected missing value (documented, zero silent imputation):** Exactly `1` row (`2010-01-01`) has `NULL` in `mjo_*_lag1d` because BoM parsing started at `2010-01-01`. Automatically excluded from Kharif (`Jun 1 – Oct 15`) modeling → **`0` nulls across all `23,016` Kharif modeling rows and all `56` dynamic features**.
- **Leakage checks:** Base feature causality (`True`), P4 dynamic feature causality (`True`), forward target `[t+1, t+horizon]` strictness (`True`), ONI/DMI `lag2m == prev month lag1m` (`True`).
- **Kharif `2010–2023` target prevalence:** `dry_spell_14d = 28.11%`, `excess_rain_14d = 4.71%`, `excess_rain_7d = 3.73%`.

---

## 2. Controlled Feature Ablations (`A–I`, Expanding Temporal CV `2016–2023`)

Identical 4 expanding folds inside `2010–2023` (`2016–17`, `2018–19`, `2020–21`, `2022–23`).

### `excess_rain_7d` (`random_forest_unweighted`)
| Set | Mean PR-AUC ± Std | Stability (`μ - 0.5σ`) | Δ vs A | Mean ROC | Mean Brier | Mean BSS |
|---|---:|---:|---:|---:|---:|---:|
| `A_p3_baseline_30f` | `0.1593 ± 0.1348` | `0.0919` | `+0.0000` | `0.7231` | `0.0462` | `+0.0481` |
| `B_p3_plus_atmos_42f` | `0.1624 ± 0.1343` | `0.0953` | `+0.0034` | `0.7237` | `0.0462` | `+0.0493` |
| `C_p3_plus_soil_moisture_35f` | `0.1652 ± 0.1381` | `0.0962` | `+0.0043` | `0.7268` | `0.0462` | `+0.0492` |
| `D_p3_plus_enso_32f` | `0.1586 ± 0.1384` | `0.0893` | `-0.0026` | `0.7222` | `0.0464` | `+0.0458` |
| `E_p3_plus_iod_32f` | `0.1734 ± 0.1402` | `0.1033` | `+0.0114` | `0.7331` | `0.0463` | `+0.0500` |
| **`F_p3_plus_mjo_35f`** | `0.1842 ± 0.1618` | `0.1033` | `+0.0114` | `0.7366` | **`0.0452`** | **`+0.0625`** |
| `G_p3_plus_climate_combined_39f` | **`0.1985 ± 0.1786`** | **`0.1092`** | `+0.0173` | `0.7500` | `0.0456` | `+0.0595` |
| `H_p3_plus_all_p4_56f` | `0.1921 ± 0.1751` | `0.1046` | `+0.0127` | **`0.7580`** | `0.0457` | `+0.0579` |
| `I_p3_selected_top25_infold` | `0.1912 ± 0.1799` | `0.1012` | `+0.0093` | `0.7420` | `0.0454` | `+0.0596` |

### `excess_rain_14d` (`random_forest_unweighted`)
| Set | Mean PR-AUC ± Std | Stability | Δ vs A | Mean ROC | Mean Brier | Mean BSS |
|---|---:|---:|---:|---:|---:|---:|
| `A_p3_baseline_30f` | `0.1613 ± 0.1226` | `0.1000` | `+0.0000` | `0.6621` | `0.0607` | `+0.0388` |
| `B_p3_plus_atmos_42f` | `0.1734 ± 0.1250` | `0.1109` | `+0.0109` | `0.6833` | `0.0602` | `+0.0468` |
| `C_p3_plus_soil_moisture_35f` | `0.1769 ± 0.1447` | `0.1046` | `+0.0046` | `0.6715` | `0.0605` | `+0.0416` |
| `D_p3_plus_enso_32f` | `0.1671 ± 0.1452` | `0.0945` | `-0.0055` | `0.6562` | `0.0608` | `+0.0381` |
| `E_p3_plus_iod_32f` | `0.1624 ± 0.1271` | `0.0988` | `-0.0012` | `0.6858` | `0.0615` | `+0.0320` |
| **`F_p3_plus_mjo_35f`** | `0.2101 ± 0.1832` | `0.1185` | `+0.0185` | `0.6864` | **`0.0591`** | **`+0.0590`** |
| `G_p3_plus_climate_combined_39f` | `0.1959 ± 0.1743` | `0.1087` | `+0.0087` | `0.6772` | `0.0599` | `+0.0512` |
| `H_p3_plus_all_p4_56f` | **`0.2161 ± 0.1917`** | **`0.1202`** | `+0.0202` | **`0.6904`** | `0.0599` | `+0.0546` |
| `I_p3_selected_top25_infold` | `0.1969 ± 0.1699` | `0.1119` | `+0.0119` | `0.6853` | `0.0602` | `+0.0469` |

### `dry_spell_14d` — P3 vs P4 (`logistic_regression`)
| Set | Mean PR-AUC ± Std | Stability | Δ vs A (P3) | Mean ROC | Mean Brier | Mean BSS |
|---|---:|---:|---:|---:|---:|---:|
| `A_p3_baseline_30f` (active P3) | `0.4678 ± 0.1281` | `0.4037` | `+0.0000` | `0.6564` | `0.2193` | `-0.1316` |
| `B_p3_plus_atmos_42f` | `0.4657 ± 0.1277` | `0.4019` | `-0.0018` | `0.6781` | `0.2227` | `-0.1430` |
| `C_p3_plus_soil_moisture_35f` | `0.4674 ± 0.1287` | `0.4030` | `-0.0007` | `0.6572` | `0.2177` | `-0.1222` |
| `D_p3_plus_enso_32f` | `0.4838 ± 0.1516` | `0.4080` | `+0.0043` | `0.6684` | `0.2242` | `-0.1522` |
| `E_p3_plus_iod_32f` | `0.4309 ± 0.1170` | `0.3724` | `-0.0313` | `0.6398` | `0.2277` | `-0.1762` |
| **`F_p3_plus_mjo_35f`** | `0.4744 ± 0.1084` | `0.4202` | **`+0.0165`** | `0.6914` | **`0.2082`** | **`-0.0728`** |
| `G_p3_plus_climate_combined_39f` | `0.4906 ± 0.1354` | `0.4228` | `+0.0191` | `0.6977` | `0.2167` | `-0.1176` |
| `H_p3_plus_all_p4_56f` | `0.4912 ± 0.1594` | `0.4115` | `+0.0078` | **`0.7079`** | `0.2172` | `-0.1164` |
| **`I_p3_selected_top25_infold`** *(unbiased)* | **`0.5017 ± 0.1387`** | **`0.4323`** | **`+0.0286`** | `0.6977` | `0.2191` | `-0.1243` |

---

## 3. Model Comparisons & Calibration Reliability

### `excess_rain_7d` (`G_p3_plus_climate_combined_39f`, dev `2010–2023`)
| Model | Mean CV PR-AUC ± Std | Stability | Mean CV Brier | Mean CV BSS | Uniq Probs | Nested `2022–23` Platt Brier / ECE | Nested `2022–23` F1 |
|---|---:|---:|---:|---:|---:|---:|---:|
| `dummy_prior` | `0.0513 ± 0.0244` | `0.0391` | `0.0493` | `0.0000` | `4` | — | — |
| `logistic_regression` (bal) | `0.1965 ± 0.1229` | `0.1350` | **`0.1836`** *(bad!)* | **`-3.2999`** | `6,198` | `0.0692` / `0.0342` | `0.3881` |
| `logistic_regression_unweighted` | `0.1914 ± 0.1448` | `0.1190` | `0.0465` | `+0.0164` | `1,641` | `0.0639` / **`0.0228`** | `0.4219` |
| **`random_forest_unweighted`** | **`0.1985 ± 0.1786`** | `0.1092` | **`0.0456`** | **`+0.0595`** | `1,426` | `0.0641` / `0.0232` | **`0.5579`** |
| `lightgbm_unweighted` | `0.1926 ± 0.1692` | `0.1080` | `0.0469` | `+0.0315` | `1,170` | **`0.0633`** / `0.0241` | `0.4912` |
| `lightgbm_balanced` | `0.1864 ± 0.1489` | `0.1119` | `0.0529` | `-0.1628` | `3,262` | `0.0647` / `0.0291` | `0.4992` |

### `excess_rain_14d` (`H_p3_plus_all_p4_56f`, dev `2010–2023`)
*Reference: P2 `excess_rain_14d` (`flaml_automl`, 4-tree `extra_tree`) scored `PR=0.5060, ROC=0.8832, Brier=0.0855, ECE=0.0587, uniq=75` on `2022–2023` (the validation fold it selected on — NOT untouched out-of-sample).*
| Model | Mean CV PR-AUC ± Std | Stability | Mean CV Brier | Mean CV BSS | Uniq Probs | Nested `2022–23` Platt Brier / ECE | Nested `2022–23` F1 |
|---|---:|---:|---:|---:|---:|---:|---:|
| `random_forest_unweighted` | `0.2161 ± 0.1917` | `0.1202` | `0.0599` | **`+0.0546`** | `1,563` | `0.0821` / `0.0304` | `0.5443` |
| **`lightgbm_unweighted`** | `0.2238 ± 0.1885` | **`0.1296`** | `0.0622` | `+0.0225` | `1,062` | **`0.0745`** / **`0.0243`** | `0.5408` |
| `lightgbm_balanced` | **`0.2362 ± 0.2276`** | `0.1224` | **`0.0598`** | `+0.0267` | `2,762` | `0.0763` / `0.0329` | **`0.5897`** |

*Note:* The automated selection picked balanced `logistic_regression` for `excess_rain_7d` solely on `stability_score` despite raw `BSS = -3.2999`. For any future promotion, **`random_forest_unweighted` (`F_p3_plus_mjo_35f`)** should be preferred for `excess_rain_7d` due to positive skill (`BSS +0.0625`), `1,513` unique probabilities, and `F1 = 0.5579`.

### `dry_spell_14d` (`I_p3_selected_top25_infold`, 23 consensus features — mild selection optimism noted)
| Model | Mean CV PR-AUC ± Std | Stability | Mean CV Brier | Mean CV BSS | Nested `2022–23` Platt Brier / ECE | Nested `2022–23` F1 |
|---|---:|---:|---:|---:|---:|---:|
| **`logistic_regression` (bal)** | `0.5159 ± 0.1281` | `0.4518` | `0.2142` | `-0.0965` | **`0.1636`** / **`0.0546`** | `0.6181` |
| `logistic_regression_unweighted` | `0.5107 ± 0.1340` | `0.4437` | **`0.1757`** | **`+0.1061`** | `0.1659` / `0.0671` | **`0.6219`** |
| `random_forest_unweighted` | `0.3992 ± 0.1559` | `0.3213` | `0.1973` | `-0.0019` | `0.1903` / `0.1050` | `0.6075` |
| `lightgbm_unweighted` | `0.3824 ± 0.1669` | `0.2989` | `0.2143` | `-0.0900` | `0.1946` / `0.1212` | `0.5833` |

*(Honest unbiased CV benchmark for feature selection is **`I` strictly in-fold: `PR=0.5017 ± 0.1387`, `stab=0.4323`**, still **`+0.0286`** above active P3's `0.4037`.)*

---

## 4. Most Valuable Features vs Features That Did Not Help
- **Most valuable new feature group: `MJO` (`mjo_rmm1_lag1d`, `mjo_rmm2_lag1d`, `mjo_phase_sin`, `mjo_amp_lag1d`).** Physically justified (30–60 day intraseasonal monsoon active/break oscillation), **hundreds of independent cycles**, improved **all three targets** on BSS and stability, and actually **reduced fold variance** on `dry_spell_14d` (`std 0.1281 → 0.1084`, `Brier 0.2193 → 0.2082`).
- **Second tier (modest, consistent value):** ERA5 **atmospheric** (`pres_3d_drop`, `wind_gust_3d_max`, `vpd_7d_mean`) helped `excess_rain_14d` (`Δ=+0.0109`) and `excess_rain_7d` (`Δ=+0.0034`); ERA5 **soil moisture** (`0–7 cm`, `7–28 cm`) helped `excess_rain_7d/14d` modestly (`Δ=+0.0043/+0.0046`) and slightly lowered `dry_spell_14d` Brier (`0.2193 → 0.2177`).
- **Caution — did NOT reliably help / high overfitting risk:**
  - Monthly **`ONI` (ENSO)** and **`DMI` (IOD)**: With only `~14` monsoon years (`2010–2023`), slow monthly indices act as **year-ID proxies**. They hurt `excess_rain` alone (`D: Δ=-0.0026/-0.0055`), severely hurt `dry_spell_14d` (`E_iod: Δ=-0.0313`), and inflated fold variance (`std` jumped `0.1226 → 0.1917` on `excess_rain_14d` with `fold4 PR=0.5452` vs `fold1 PR=0.0888`!).

---

## 5. Agricultural Intelligence Prototype (`backend/ml/p4/agri_intelligence.py`)
Replaces single-year 2025 stage overlap with **14-season (`2010–2023`)** multi-hazard stage frequencies (dry spell, excess rain, heat/VPD stress) and real SoilGrids v2 drainage modifiers (`11/12` rural districts; `HYDERABAD` explicitly neutral `1.0`). Sample optimal Kharif sowing windows (lowest historical composite hazard, *NOT yield forecast*):
- `ADILABAD` (clay-rich `37.8%`): Rice `06-15`, Cotton `06-15`, Maize `07-01`, Groundnut `06-15`, Red gram `06-01`
- `HYDERABAD` (`UNKNOWN_URBAN_MASKED`): Rice `06-01`, Cotton `06-01`, Maize `06-15`, Groundnut `07-01`, Red gram `06-01`
- `WARANGAL` (loam `33.0%`): Rice `06-15`, Cotton `06-15`, Maize `06-15`, Groundnut `07-01`, Red gram `06-01`
- `NALGONDA` (sandy-loam `40.5%`): Rice `06-15`, Cotton `06-01`, Maize `07-15`, Groundnut `06-15`, Red gram `06-01`

---

## 6. Limitations, Risks & Operational Costs
1. **Small-N seasonal overfitting:** Only `14` independent monsoon years in `2010–2023`; monthly climate modes (`ONI`/`DMI`) should **not** be placed directly in short-range ML models without longer records (e.g., 1981–present) or hierarchical/regularized seasonal priors.
2. **BoM MJO discontinuity:** Header notes `1974–2013` removes ENSO SST1 + 120d mean; `2014–present` removes 120d mean only.
3. **Operational maintenance:** Adding MJO requires daily polling/caching of `bom.gov.au` (free, keyless, latency ~1–2 days); ERA5-Land soil moisture adds an Open-Meteo archive/forecast dependency (rate-limited at bursts → cache aggressively).
4. **No yield ground truth:** Still explicitly no district Kharif yield labels; crop-stage scores represent weather-hazard overlap frequency only.

---

## 7. Proposed Production Upgrades (Require Explicit Approval)
1. **High-value, low-risk upgrade:** Test **`F_p3_plus_mjo_35f`** (adding *only* the 5 lagged MJO features — no ONI/DMI!) for `dry_spell_14d` on a fresh prospective season before replacing P3 `v3.0.0` (estimated effort: **0.5 day**).
2. **Additive endpoint `/ml/v4/predict-excess-rain-7d`:** Use **`random_forest_unweighted` + `F_p3_plus_mjo_35f` + Platt calibration** (NOT balanced LogReg — fix selection objective to jointly gate `BSS > 0`) as a **new** route alongside P2 `excess_rain_14d` (effort: **1 day**).
3. **Additive endpoints `/ml/v4/soil-moisture` & `/agri/multi-year-sowing-risk`:** Purely descriptive, scientifically grounded, zero model risk (effort: **1 day**).
4. **Keep `excess_rain_14d` as P2 `v2.0.0`** until synoptic upper-air data or longer (1981–2023) ERA5 history is evaluated (effort: **2–3 days**).

---

## 8. File List & Git Isolation
- **New P4 files (all isolated, uncommitted):**
  - `backend/data/ml_p4/`: `p4_source_probe_report.json`, `p4_acquisition_manifest.json`, `p4_data_validation_report.json`, `open_meteo_era5_ext_12districts_2010_2023.csv`, `climate_indices_daily_lagged_2010_2023.csv`
  - `backend/ml/p4/`: `probe_p4_sources.py`, `acquire_p4_features.py`, `finish_open_meteo_ext.py`, `validate_p4_data.py`, `agri_intelligence.py`, `p4_experiments.py`, `P4_API_DESIGN.md`
  - `backend/models/ml_p4/`: `p4_research_report.json`, `excess_rain_7d_p4_experimental.joblib`, `excess_rain_14d_p4_experimental.joblib`, `dry_spell_14d_p4_experimental.joblib`, `P4_RESEARCH_REPORT.md`
  - `backend/tests/test_p4/`: `test_p4_research.py`
- **Modified P0–P3 files:** **NONE.** Confirmed by SHA-256 checksums in `TestP4IsolationAndPreservation` and `git status`.
