"""
Phase 1: Rigorous read-only data validation for SeasonShield P4.
Verifies:
- Complete Open-Meteo ERA5 extended dataset (2010-2023, 12 districts, 0 nulls/dupes)
- Lagged climate-index dataset (ENSO ONI, IOD DMI, MJO RMM)
- Exact district-date alignment against NASA POWER and P3 ERA5 ET0
- Physical ranges, units, and cross-source consistency
- Strict lag / no-future-leakage verification (including documented 2010-01-01 MJO lag null)
- Zero-leakage target construction verification (no future inputs in features)

Does NOT impute or modify any raw dataset.
Outputs strictly to backend/data/ml_p4/p4_data_validation_report.json.
"""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "backend"))

from ml.features import _forward_dry_spell_target, _forward_excess_rain_target, build_feature_matrix

P2_DATA = REPO / "backend" / "data" / "ml"
P3_DATA = REPO / "backend" / "data" / "ml_p3"
P4_DATA = REPO / "backend" / "data" / "ml_p4"


def main():
    nasa = pd.read_csv(P2_DATA / "nasa_power_telangana_12districts_2010_2025.csv")
    nasa["date"] = pd.to_datetime(nasa["date"])
    nasa_dev = nasa[nasa["date"].dt.year <= 2023].copy()

    et0 = pd.read_csv(P3_DATA / "open_meteo_et0_2010_2025_p3.csv")
    et0["date"] = pd.to_datetime(et0["date"])
    et0_dev = et0[et0["date"].dt.year <= 2023].copy()

    soil = pd.read_csv(P3_DATA / "soilgrids_recovered_12districts.csv")
    om_ext = pd.read_csv(P4_DATA / "open_meteo_era5_ext_12districts_2010_2023.csv")
    om_ext["date"] = pd.to_datetime(om_ext["date"])

    clim = pd.read_csv(P4_DATA / "climate_indices_daily_lagged_2010_2023.csv")
    clim["date"] = pd.to_datetime(clim["date"])

    expected_districts = sorted(nasa_dev["district"].unique().tolist())
    expected_dates = pd.date_range("2010-01-01", "2023-12-31", freq="D")
    expected_keys = set(zip(
        np.repeat(expected_districts, len(expected_dates)),
        np.tile(expected_dates.strftime("%Y-%m-%d"), len(expected_districts)),
    ))

    # 1. ERA5 extended validation
    om_keys = set(zip(om_ext["district"], om_ext["date"].dt.strftime("%Y-%m-%d")))
    nasa_keys = set(zip(nasa_dev["district"], nasa_dev["date"].dt.strftime("%Y-%m-%d")))
    et0_keys = set(zip(et0_dev["district"], et0_dev["date"].dt.strftime("%Y-%m-%d")))

    era5_units_ranges = {
        "om_pressure_msl_hpa": {"unit": "hPa", "valid_range": [900, 1100]},
        "om_dewpoint_c": {"unit": "°C", "valid_range": [-10, 40]},
        "om_wind_max_kmh": {"unit": "km/h", "valid_range": [0, 200]},
        "om_wind_gust_kmh": {"unit": "km/h", "valid_range": [0, 250]},
        "om_wind_dir_deg": {"unit": "°", "valid_range": [0, 360]},
        "om_sm_0_7cm": {"unit": "m³/m³", "valid_range": [0, 1]},
        "om_sm_7_28cm": {"unit": "m³/m³", "valid_range": [0, 1]},
        "om_vpd_max_kpa": {"unit": "kPa", "valid_range": [0, 15]},
        "om_rh_mean_pct": {"unit": "%", "valid_range": [0, 100]},
    }
    era5_col_checks = {}
    for col, spec in era5_units_ranges.items():
        s = om_ext[col]
        lo, hi = spec["valid_range"]
        era5_col_checks[col] = {
            "unit": spec["unit"],
            "nulls": int(s.isna().sum()),
            "min": round(float(s.min()), 4),
            "median": round(float(s.median()), 4),
            "max": round(float(s.max()), 4),
            "within_physical_range": bool(((s >= lo) & (s <= hi)).all()),
        }
    gust_ge_wind = bool((om_ext["om_wind_gust_kmh"] >= om_ext["om_wind_max_kmh"] - 1e-6).all())

    # Cross-source sanity check: Open-Meteo RH vs NASA POWER RH2M
    merged_rh = nasa_dev[["district", "date", "nasa_rh2m_pct"]].merge(
        om_ext[["district", "date", "om_rh_mean_pct"]], on=["district", "date"], how="inner"
    )
    rh_corr = float(merged_rh["nasa_rh2m_pct"].corr(merged_rh["om_rh_mean_pct"]))
    rh_bias = float((merged_rh["om_rh_mean_pct"] - merged_rh["nasa_rh2m_pct"]).mean())

    # 2. Climate indices validation & lag audit
    clim_expected_dates = set(expected_dates.strftime("%Y-%m-%d"))
    clim_actual_dates = set(clim["date"].dt.strftime("%Y-%m-%d"))
    mjo_null_dates = clim.loc[clim["mjo_rmm1_lag1d"].isna(), "date"].dt.strftime("%Y-%m-%d").tolist()

    # Verify ONI & DMI lag1m/lag2m strictly lag by 1/2 months (constant inside month, lag2m[t] == lag1m[t-1mo])
    clim_m = clim.assign(ym=clim["date"].dt.to_period("M")).groupby("ym", as_index=False)[
        ["oni_lag1m", "oni_lag2m", "dmi_lag1m", "dmi_lag2m"]
    ].agg(["nunique", "first"])
    oni_const_in_month = bool((clim_m["oni_lag1m"]["nunique"] == 1).all())
    dmi_const_in_month = bool((clim_m["dmi_lag1m"]["nunique"] == 1).all())
    oni_shift_ok = bool(np.allclose(
        clim_m["oni_lag2m"]["first"].iloc[1:].to_numpy(),
        clim_m["oni_lag1m"]["first"].iloc[:-1].to_numpy(),
        atol=1e-6,
    ))
    dmi_shift_ok = bool(np.allclose(
        clim_m["dmi_lag2m"]["first"].iloc[1:].to_numpy(),
        clim_m["dmi_lag1m"]["first"].iloc[:-1].to_numpy(),
        atol=1e-6,
    ))

    # Confirm no contemporaneous unlagged columns exist in the lagged file
    forbidden_unlagged = [c for c in ("oni_enso", "dmi_iod", "mjo_rmm1", "mjo_rmm2", "mjo_phase", "mjo_amp") if c in clim.columns]

    # Check Kharif (Jun 1 - Oct 15) null count after merge (NO imputation!)
    kharif_mask = ((clim["date"].dt.month >= 6) & (clim["date"].dt.month <= 9)) | (
        (clim["date"].dt.month == 10) & (clim["date"].dt.day <= 15)
    )
    clim_kharif_nulls = {k: int(v) for k, v in clim[kharif_mask].isna().sum().items()}

    # 3. Leakage check on feature construction & targets
    test_dist = nasa_dev[nasa_dev["district"] == "HYDERABAD"].copy()
    tampered = test_dist.copy()
    tampered.loc[tampered["date"] > "2020-07-15", "nasa_precip_mm"] = 999.0
    tampered.loc[tampered["date"] > "2020-07-15", "nasa_tmax_c"] = 59.0
    f_orig, bcols = build_feature_matrix(test_dist, et0_dev[et0_dev["district"] == "HYDERABAD"], None, include_targets=False, kharif_only=False)
    f_tamp, _ = build_feature_matrix(tampered, et0_dev[et0_dev["district"] == "HYDERABAD"], None, include_targets=False, kharif_only=False)
    base_causal_ok = f_orig[f_orig["date"] == "2020-07-15"][bcols].reset_index(drop=True).equals(
        f_tamp[f_tamp["date"] == "2020-07-15"][bcols].reset_index(drop=True)
    )

    # Verify target functions look strictly forward [t+1, t+horizon]
    arr = np.array([100.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0])  # rain on day t ONLY, 7 dry days [t+1..t+7]
    dry_lbl_t0 = float(_forward_dry_spell_target(arr, horizon=7, min_spell=7)[0])
    wet_lbl_t0 = float(_forward_excess_rain_target(arr, horizon=7, heavy_mm=64.5, cum_mm=120.0)[0])
    target_strict_forward_ok = (dry_lbl_t0 == 1.0 and wet_lbl_t0 == 0.0)

    # Prevalence check in 2010-2023 Kharif
    df_all, _ = build_feature_matrix(nasa_dev, et0_dev, None, include_targets=True, kharif_only=False)
    t7_parts = []
    for _, g in df_all.groupby("district", sort=False):
        gs = g.sort_values("date").copy()
        gs["target_excess_rain_7d"] = _forward_excess_rain_target(
            gs["nasa_precip_mm"].to_numpy(dtype=np.float64), horizon=7, heavy_mm=64.5, cum_mm=120.0
        )
        t7_parts.append(gs)
    df_all = pd.concat(t7_parts, ignore_index=True)
    km = ((df_all["date"].dt.month >= 6) & (df_all["date"].dt.month <= 9)) | (
        (df_all["date"].dt.month == 10) & (df_all["date"].dt.day <= 15)
    )
    dk = df_all[km].dropna(subset=["target_dry_spell_14d", "target_excess_rain_14d", "target_excess_rain_7d"])

    report = {
        "validated_at_utc": datetime.now(timezone.utc).isoformat(),
        "temporal_scope": "2010-01-01 to 2023-12-31 (2024-2025 excluded)",
        "alignment": {
            "expected_district_date_keys": len(expected_keys),
            "nasa_power_dev_matches": nasa_keys == expected_keys,
            "p3_et0_dev_matches": et0_keys == expected_keys,
            "p4_era5_ext_matches": om_keys == expected_keys,
            "era5_duplicates": int(om_ext.duplicated(subset=["district", "date"]).sum()),
            "climate_indices_dates_match": clim_actual_dates == clim_expected_dates,
            "climate_indices_duplicates": int(clim.duplicated(subset=["date"]).sum()),
        },
        "era5_extended_checks": {
            "rows": int(len(om_ext)),
            "districts": int(om_ext["district"].nunique()),
            "wind_gust_ge_wind_max": gust_ge_wind,
            "nasa_vs_om_rh_pearson_r": round(rh_corr, 4),
            "nasa_vs_om_rh_mean_bias_pct": round(rh_bias, 3),
            "columns": era5_col_checks,
        },
        "climate_indices_checks": {
            "rows": int(len(clim)),
            "forbidden_unlagged_columns": forbidden_unlagged,
            "oni_constant_within_month": oni_const_in_month,
            "dmi_constant_within_month": dmi_const_in_month,
            "oni_lag2m_equals_prev_lag1m": oni_shift_ok,
            "dmi_lag2m_equals_prev_lag1m": dmi_shift_ok,
            "mjo_lag_null_dates": mjo_null_dates,
            "mjo_lag_null_explanation": (
                "Expected single-day boundary null on 2010-01-01 because BoM MJO daily RMM "
                "was parsed starting 2010-01-01 and lagged by 1 day (no 2009-12-31 parsed). "
                "Excluded automatically from Kharif (Jun 1 - Oct 15) modeling rows — zero imputation needed."
            ),
            "kharif_window_nulls": clim_kharif_nulls,
            "ranges": {
                c: {
                    "min": round(float(clim[c].min()), 3),
                    "max": round(float(clim[c].max()), 3),
                }
                for c in clim.columns if c != "date"
            },
        },
        "soilgrids_p3_summary": {
            "recovered_districts": int(soil["soil_clay_0_5cm"].notna().sum()),
            "missing_district": soil.loc[soil["soil_clay_0_5cm"].isna(), "district"].tolist(),
        },
        "leakage_checks": {
            "base_features_strictly_causal": bool(base_causal_ok),
            "targets_strictly_forward_t_plus_1": bool(target_strict_forward_ok),
        },
        "kharif_2010_2023_target_prevalence": {
            "rows": int(len(dk)),
            "dry_spell_14d": round(float(dk["target_dry_spell_14d"].mean()), 4),
            "excess_rain_14d": round(float(dk["target_excess_rain_14d"].mean()), 4),
            "excess_rain_7d": round(float(dk["target_excess_rain_7d"].mean()), 4),
        },
    }

    out = P4_DATA / "p4_data_validation_report.json"
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    print(f"\nSaved validation report -> {out}")


if __name__ == "__main__":
    main()
