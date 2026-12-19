import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO = Path(__file__).resolve().parent.parent.parent.parent
BACKEND_DIR = REPO / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

P2_DATA_DIR = BACKEND_DIR / "data" / "ml"
P3_DATA_DIR = BACKEND_DIR / "data" / "ml_p3"
P4_DATA_DIR = BACKEND_DIR / "data" / "ml_p4"
P4_MODEL_DIR = BACKEND_DIR / "models" / "ml_p4"
PROD_MODEL_DIR = BACKEND_DIR / "models" / "ml"
BACKUP_DIR = PROD_MODEL_DIR / "backups" / "p2_baseline"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class TestP4IsolationAndPreservation:
    def test_p2_and_p3_production_models_untouched(self):
        # Verify production dry_spell_14d v3.0.0 and excess_rain_14d v2.0.0 unchanged
        assert _sha256(PROD_MODEL_DIR / "dry_spell_14d_model.joblib") == (
            "9e5523beea862739bb6a863a30adeca1dea530bfd29c057b27362f7d0346888a"
        )
        assert _sha256(PROD_MODEL_DIR / "excess_rain_14d_model.joblib") == (
            "8db664139c74d62614dbb240e809ed8e2cc135b49f1937debabe183b6ca6fa53"
        )
        assert (BACKUP_DIR / "dry_spell_14d_model.joblib").exists()
        assert (BACKUP_DIR / "backup_manifest.json").exists()

    def test_production_api_does_not_expose_unapproved_p4_routes(self):
        pytest.importorskip("fastapi")
        from fastapi.testclient import TestClient
        import main as api_main

        spec = TestClient(api_main.app).get("/openapi.json").json()
        for existing in ("/ml/models", "/ml/predict-risk", "/hybrid-risk", "/risk", "/crop-stages"):
            assert existing in spec["paths"]
        for proposed in ("/ml/v4/predict-excess-rain-7d", "/ml/v4/soil-moisture", "/agri/multi-year-sowing-risk"):
            assert proposed not in spec["paths"]


class TestP4DatasetsAndAlignment:
    def test_validation_report_all_checks_passed(self):
        val_path = P4_DATA_DIR / "p4_data_validation_report.json"
        if not val_path.exists():
            pytest.skip("P4 validation report not generated yet.")
        rep = json.loads(val_path.read_text(encoding="utf-8"))
        assert rep["alignment"]["nasa_power_dev_matches"] is True
        assert rep["alignment"]["p3_et0_dev_matches"] is True
        assert rep["alignment"]["p4_era5_ext_matches"] is True
        assert rep["alignment"]["era5_duplicates"] == 0
        assert rep["alignment"]["climate_indices_dates_match"] is True
        assert rep["alignment"]["climate_indices_duplicates"] == 0
        assert rep["era5_extended_checks"]["wind_gust_ge_wind_max"] is True
        assert rep["climate_indices_checks"]["forbidden_unlagged_columns"] == []
        assert rep["climate_indices_checks"]["oni_lag2m_equals_prev_lag1m"] is True
        assert rep["climate_indices_checks"]["dmi_lag2m_equals_prev_lag1m"] is True
        assert rep["climate_indices_checks"]["mjo_lag_null_dates"] == ["2010-01-01"]
        assert all(v == 0 for v in rep["climate_indices_checks"]["kharif_window_nulls"].values())
        assert rep["leakage_checks"]["base_features_strictly_causal"] is True
        assert rep["leakage_checks"]["targets_strictly_forward_t_plus_1"] is True

    def test_climate_indices_lagged_and_bounded_2010_2023(self):
        path = P4_DATA_DIR / "climate_indices_daily_lagged_2010_2023.csv"
        if not path.exists():
            pytest.skip("P4 climate indices dataset not present.")
        df = pd.read_csv(path)
        assert df["date"].min() == "2010-01-01"
        assert df["date"].max() <= "2023-12-31"
        assert df.duplicated(subset=["date"]).sum() == 0
        assert "oni_lag1m" in df.columns and "oni_enso" not in df.columns
        assert "dmi_lag1m" in df.columns and "dmi_iod" not in df.columns
        assert "mjo_rmm1_lag1d" in df.columns and "mjo_rmm1" not in df.columns

    def test_open_meteo_era5_ext_quality(self):
        path = P4_DATA_DIR / "open_meteo_era5_ext_12districts_2010_2023.csv"
        if not path.exists():
            pytest.skip("P4 ERA5 extended dataset not present.")
        df = pd.read_csv(path)
        assert df["date"].max() <= "2023-12-31"
        assert df.duplicated(subset=["district", "date"]).sum() == 0
        assert df["district"].nunique() == 12
        assert len(df) == 61356
        assert int(df.isna().sum().sum()) == 0
        assert (df["om_pressure_msl_hpa"] > 900).all()
        assert (df["om_sm_0_7cm"] >= 0).all() and (df["om_sm_0_7cm"] <= 1.0).all()
        assert (df["om_sm_7_28cm"] >= 0).all() and (df["om_sm_7_28cm"] <= 1.0).all()
        assert (df["om_wind_gust_kmh"] >= df["om_wind_max_kmh"] - 1e-6).all()


class TestP4LeakageModelsAndCalibration:
    def test_p4_experimental_feature_engineering_is_strictly_causal(self):
        pytest.importorskip("joblib")
        from ml.features import build_feature_matrix
        from ml.p4.p4_experiments import _engineer_p4_features

        nasa = pd.read_csv(P2_DATA_DIR / "nasa_power_telangana_12districts_2010_2025.csv")
        et0 = pd.read_csv(P3_DATA_DIR / "open_meteo_et0_2010_2025_p3.csv")
        om_ext = pd.read_csv(P4_DATA_DIR / "open_meteo_era5_ext_12districts_2010_2023.csv")
        clim = pd.read_csv(P4_DATA_DIR / "climate_indices_daily_lagged_2010_2023.csv")

        n_sub = nasa[(nasa["district"] == "HYDERABAD") & (nasa["date"] >= "2020-01-01") & (nasa["date"] <= "2020-08-31")].copy()
        e_sub = et0[(et0["district"] == "HYDERABAD") & (et0["date"] >= "2020-01-01") & (et0["date"] <= "2020-08-31")].copy()
        o_sub = om_ext[(om_ext["district"] == "HYDERABAD") & (om_ext["date"] >= "2020-01-01") & (om_ext["date"] <= "2020-08-31")].copy()
        c_sub = clim[(clim["date"] >= "2020-01-01") & (clim["date"] <= "2020-08-31")].copy()

        # Tamper strictly AFTER 2020-07-15
        o_tamp = o_sub.copy()
        o_tamp.loc[o_tamp["date"] > "2020-07-15", "om_pressure_msl_hpa"] = 950.0
        o_tamp.loc[o_tamp["date"] > "2020-07-15", "om_sm_0_7cm"] = 0.99
        c_tamp = c_sub.copy()
        c_tamp.loc[c_tamp["date"] > "2020-07-15", "mjo_rmm1_lag1d"] = 9.0

        b_df, _ = build_feature_matrix(n_sub, e_sub, None, include_targets=True, kharif_only=False)
        f1, groups = _engineer_p4_features(b_df, o_sub, c_sub)
        f2, _ = _engineer_p4_features(b_df, o_tamp, c_tamp)

        all_new = [c for lst in groups.values() for c in lst]
        r1 = f1[f1["date"] == "2020-07-15"][all_new].reset_index(drop=True)
        r2 = f2[f2["date"] == "2020-07-15"][all_new].reset_index(drop=True)
        pd.testing.assert_frame_equal(r1, r2)

    def test_p4_experiment_report_complete_and_no_2024_2025(self):
        rep_path = P4_MODEL_DIR / "p4_research_report.json"
        if not rep_path.exists():
            pytest.skip("P4 research report not yet generated.")
        rep = json.loads(rep_path.read_text(encoding="utf-8"))
        assert "2024-2025 completely excluded" in rep["temporal_scope"]
        assert rep["dynamic_feature_nulls_in_kharif"] == 0
        for f in rep["expanding_cv_folds"]:
            assert f["train_end"] < 2024
            assert max(f["val_years"]) < 2024
        expected_ablations = {
            "A_p3_baseline_30f",
            "B_p3_plus_atmos_42f",
            "C_p3_plus_soil_moisture_35f",
            "D_p3_plus_enso_32f",
            "E_p3_plus_iod_32f",
            "F_p3_plus_mjo_35f",
            "G_p3_plus_climate_combined_39f",
            "H_p3_plus_all_p4_56f",
            "I_p3_selected_top25_infold",
        }
        for tgt in ("excess_rain_7d", "excess_rain_14d", "dry_spell_14d"):
            assert set(rep["ablations"][tgt]["sets"].keys()) == expected_ablations
            assert tgt in rep["benchmarks"]
            assert tgt in rep["feature_importance_all_p4"]

    @pytest.mark.parametrize("target", ["excess_rain_7d", "excess_rain_14d", "dry_spell_14d"])
    def test_p4_experimental_artifacts_load_calibrate_and_bound(self, target):
        joblib = pytest.importorskip("joblib")
        art_path = P4_MODEL_DIR / f"{target}_p4_experimental.joblib"
        if not art_path.exists():
            pytest.skip(f"P4 experimental artifact {art_path.name} not generated yet.")
        bundle = joblib.load(art_path)
        assert bundle["version"] == "4.0.0-p4-experimental"
        assert bundle["target"] == target
        assert bundle["calibrated"] is True
        assert bundle["calibration_method"] == "platt_sigmoid"
        bands = bundle["risk_bands_oof_quantile"]
        assert 0.0 < bands["low_upper"] < bands["moderate_upper"] < 1.0

        X_dummy = pd.DataFrame([np.zeros(len(bundle["feature_columns"]))], columns=bundle["feature_columns"])
        raw_p = float(bundle["pipeline"].predict_proba(X_dummy)[0, 1])
        p_clip = float(np.clip(raw_p, 1e-6, 1.0 - 1e-6))
        z = np.array([[np.log(p_clip / (1.0 - p_clip))]], dtype=float)
        cal_p = float(bundle["calibrator"].predict_proba(z)[0, 1])
        assert 0.0 <= raw_p <= 1.0
        assert 0.0 <= cal_p <= 1.0

    def test_p4_soil_drainage_profile_handles_missing_and_clay_vs_sand(self):
        from ml.p4.agri_intelligence import compute_soil_drainage_profile

        clay_prof = compute_soil_drainage_profile({"soil_clay_0_5cm": 37.8, "soil_sand_0_5cm": 27.4, "soil_phh2o_0_5cm": 7.0})
        sand_prof = compute_soil_drainage_profile({"soil_clay_0_5cm": 28.1, "soil_sand_0_5cm": 45.8, "soil_phh2o_0_5cm": 6.5})
        miss_prof = compute_soil_drainage_profile({"soil_clay_0_5cm": float("nan")})
        assert clay_prof["drainage_class"] == "SLOW_CLAY_RICH"
        assert clay_prof["waterlog_modifier"] > 1.0
        assert sand_prof["drainage_class"] == "FAST_SANDY_LOAM"
        assert sand_prof["dry_spell_modifier"] > 1.0
        assert miss_prof["soil_available"] is False
        assert miss_prof["waterlog_modifier"] == 1.0

    def test_p4_sowing_window_climatology_runs(self):
        from ml.p4.agri_intelligence import compare_sowing_windows

        dates = pd.date_range("2010-01-01", "2013-12-31", freq="D")
        df = pd.DataFrame({
            "district": "TEST",
            "date": dates,
            "nasa_precip_mm": 5.0,
            "nasa_tmax_c": 31.0,
            "om_vpd_max_kpa": 1.2,
        })
        res = compare_sowing_windows("TEST", "Rice", df, None)
        assert res["lowest_historical_hazard_window"] in ("06-01", "06-15", "07-01", "07-15")
        assert len(res["windows"]) == 4
