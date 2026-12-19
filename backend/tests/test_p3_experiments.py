import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO = Path(__file__).resolve().parent.parent.parent
BACKEND_DIR = REPO / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

P2_DATA_DIR = BACKEND_DIR / "data" / "ml"
P3_DATA_DIR = BACKEND_DIR / "data" / "ml_p3"
P2_MODEL_DIR = BACKEND_DIR / "models" / "ml"
P3_MODEL_DIR = BACKEND_DIR / "models" / "ml_p3"


class TestP3Preservation:
    def test_p2_datasets_and_models_untouched(self):
        assert (P2_DATA_DIR / "nasa_power_telangana_12districts_2010_2025.csv").exists()
        assert (P2_DATA_DIR / "open_meteo_telangana_12districts_2016_2025.csv").exists()
        p2_soil = pd.read_csv(P2_DATA_DIR / "soilgrids_telangana_12districts.csv")
        assert int(p2_soil["soil_clay_0_5cm"].notna().sum()) == 1  # untouched original
        assert (P2_MODEL_DIR / "dry_spell_14d_model.joblib").exists()
        assert (P2_MODEL_DIR / "excess_rain_14d_model.joblib").exists()
        assert (P2_MODEL_DIR / "training_report.json").exists()


class TestP3SoilGridsRecovery:
    def test_soilgrids_recovery_validity_and_provenance(self):
        csv_path = P3_DATA_DIR / "soilgrids_recovered_12districts.csv"
        rep_path = P3_DATA_DIR / "soilgrids_recovery_report.json"
        if not csv_path.exists():
            pytest.skip("P3 SoilGrids dataset not present.")
        df = pd.read_csv(csv_path)
        assert len(df) == 12
        valid = df[df["soil_clay_0_5cm"].notna()]
        assert len(valid) >= 10
        # Physical soil texture sum ~100%, pH 4-9.5, bdod 0.7-2.1, soc > 0
        tex_sum = valid["soil_clay_0_5cm"] + valid["soil_sand_0_5cm"] + valid["soil_silt_0_5cm"]
        assert ((tex_sum >= 95.0) & (tex_sum <= 105.0)).all()
        assert ((valid["soil_phh2o_0_5cm"] >= 4.0) & (valid["soil_phh2o_0_5cm"] <= 9.5)).all()
        assert ((valid["soil_bdod_0_5cm"] >= 0.7) & (valid["soil_bdod_0_5cm"] <= 2.1)).all()
        assert (valid["soil_soc_0_5cm"] > 0).all()
        # Geographic sanity: within Telangana bounds & provenance recorded
        assert ((valid["latitude"] >= 15.5) & (valid["latitude"] <= 20.5)).all()
        assert ((valid["longitude"] >= 77.0) & (valid["longitude"] <= 82.0)).all()
        assert valid["sampled_village"].notna().all()
        assert valid["dist_from_hq_km"].notna().all()
        # HYDERABAD has 0 rural polygons and must not be fabricated
        hyd = df[df["district"] == "HYDERABAD"].iloc[0]
        assert hyd["sampling_status"] == "UNRECOVERED_MASKED"
        assert pd.isna(hyd["soil_clay_0_5cm"])
        rep = json.loads(rep_path.read_text(encoding="utf-8"))
        assert rep["recovered_districts"] == len(valid)


class TestP3ET0Completeness:
    def test_et0_2010_2025_complete_and_overlap_verified(self):
        csv_path = P3_DATA_DIR / "open_meteo_et0_2010_2025_p3.csv"
        rep_path = P3_DATA_DIR / "et0_provenance_report.json"
        if not csv_path.exists():
            pytest.skip("P3 ET0 dataset not present.")
        df = pd.read_csv(csv_path)
        assert len(df) == 70128
        assert df["district"].nunique() == 12
        assert df["date"].min() == "2010-01-01"
        assert df["date"].max() == "2025-12-31"
        assert df["om_et0_mm"].isna().sum() == 0
        assert (df["om_et0_mm"] >= 0).all()
        assert set(df["et0_source"].unique()) == {
            "open_meteo_era5_p3_fetch",
            "open_meteo_era5_p2_existing",
        }
        assert "hargreaves_et0_mm" in df.columns
        rep = json.loads(rep_path.read_text(encoding="utf-8"))
        assert rep["jan_2016_overlap_check"]["exact_match_within_0_01"] is True
        assert rep["jan_2016_overlap_check"]["max_abs_diff_mm"] == 0.0


class TestP3LeakageAndExperiments:
    def test_causal_climatology_anomalies_have_zero_future_leakage(self):
        pytest.importorskip("joblib")
        from ml.p3.p3_experiments import _add_causal_climatology_anomalies

        rows = []
        for yr in range(2010, 2016):
            for day in (1, 10, 20):
                rows.append({
                    "district": "TEST_D",
                    "date": pd.Timestamp(f"{yr}-07-{day:02d}"),
                    "year": yr,
                    "month": 7,
                    "rain_30d_sum": 100.0 + (yr - 2010) * 10.0,
                    "rain_7d_sum": 25.0,
                    "tmax_7d_mean": 31.0,
                    "rh_7d_mean": 75.0,
                })
        base = pd.DataFrame(rows)
        tamp = base.copy()
        tamp.loc[tamp["year"] >= 2014, "rain_30d_sum"] = 9999.0
        tamp.loc[tamp["year"] >= 2014, "tmax_7d_mean"] = 60.0

        f_base, cols = _add_causal_climatology_anomalies(base)
        f_tamp, _ = _add_causal_climatology_anomalies(tamp)

        # Year 2013 and earlier must be 100% identical despite massive 2014+ edits!
        b_sub = f_base[f_base["year"] <= 2013][cols].reset_index(drop=True)
        t_sub = f_tamp[f_tamp["year"] <= 2013][cols].reset_index(drop=True)
        pd.testing.assert_frame_equal(b_sub, t_sub)
        # Earliest year (2010) must have NaN prior climatology (never self-encoded!)
        assert f_base[f_base["year"] == 2010]["rain_30d_anom_vs_prior_clim"].isna().all()

    def test_p3_experiment_report_and_reliability(self):
        rep_path = P3_MODEL_DIR / "p3_experiment_report.json"
        if not rep_path.exists():
            pytest.skip("P3 experiment report not yet generated.")
        rep = json.loads(rep_path.read_text(encoding="utf-8"))
        assert rep["untouched_test_years"] == [2024, 2025]
        assert len(rep["expanding_cv_folds"]) == 4
        # Ensure no expanding CV fold touches 2024-2025
        for f in rep["expanding_cv_folds"]:
            assert f["train_end"] < 2024
            assert max(f["val_years"]) < 2024

        for tgt in ("dry_spell_14d", "excess_rain_14d"):
            t = rep["targets"][tgt]
            assert t["selected_model"] in t["eligible_models_gte_200_probs"]
            assert t["selected_model"] != "dummy_prior"
            # Risk bands strictly ordered and HIGH is actually reachable on test!
            rb = t["risk_bands_oof_quantile"]
            assert 0.0 < rb["low_upper"] < rb["moderate_upper"] < 1.0
            test_bands = t["untouched_test_2024_2025"]["p3_calibrated"]["risk_band_distribution_test"]
            assert test_bands["HIGH"] > 0.0
            assert set(t["calibration_audit"]["comparison_oof_nested"].keys()) == {
                "uncalibrated",
                "platt_sigmoid",
                "isotonic",
                "temperature_scaling",
            }
            if t["shap_benchmark"] is not None:
                assert t["shap_benchmark"]["shap_unit"] in ("log_odds", "probability")
                assert t["shap_benchmark"]["cached_mean_ms"] < t["shap_benchmark"]["uncached_mean_ms"]

    def test_p3_risk_band_classifier(self):
        pytest.importorskip("joblib")
        from ml.p3.predict_p3 import classify_p3_risk_band

        bands = {"low_upper": 0.05, "moderate_upper": 0.15}
        assert classify_p3_risk_band(0.02, bands) == "LOW"
        assert classify_p3_risk_band(0.10, bands) == "MODERATE"
        assert classify_p3_risk_band(0.20, bands) == "HIGH"
