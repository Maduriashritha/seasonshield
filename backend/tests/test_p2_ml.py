import json
import sys
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main as api_main
from ml.features import (
    _forward_dry_spell_target,
    _forward_excess_rain_target,
    build_feature_matrix,
)
from services import ml_service

ML_DATA_DIR = BACKEND_DIR / "data" / "ml"
MODEL_DIR = BACKEND_DIR / "models" / "ml"


@pytest.fixture()
def client():
    return TestClient(api_main.app)


# ------------------------------------------------------------------
# 1. Leakage-Free Feature & Target Engineering Tests
# ------------------------------------------------------------------

class TestFeatureLeakageAndTargets:
    def test_features_are_strictly_causal_no_future_leakage(self):
        dates = pd.date_range("2025-05-01", "2025-07-31", freq="D")
        base_df = pd.DataFrame({
            "district": "TEST_DIST",
            "zone": "Central",
            "latitude": 17.5,
            "longitude": 78.5,
            "date": dates.strftime("%Y-%m-%d"),
            "nasa_precip_mm": np.linspace(0.0, 20.0, len(dates)),
            "nasa_tmax_c": 33.0,
            "nasa_tmin_c": 23.0,
            "nasa_rh2m_pct": 65.0,
            "nasa_solar_mj_m2": 19.0,
        })
        tampered_df = base_df.copy()
        # Massively perturb future dates strictly after 2025-06-20
        tampered_df.loc[tampered_df["date"] > "2025-06-20", "nasa_precip_mm"] = 999.0
        tampered_df.loc[tampered_df["date"] > "2025-06-20", "nasa_tmax_c"] = 55.0

        f_base, cols = build_feature_matrix(base_df, include_targets=False, kharif_only=False)
        f_tamp, _ = build_feature_matrix(tampered_df, include_targets=False, kharif_only=False)

        row_base = f_base[f_base["date"] == "2025-06-20"][cols].reset_index(drop=True)
        row_tamp = f_tamp[f_tamp["date"] == "2025-06-20"][cols].reset_index(drop=True)
        pd.testing.assert_frame_equal(row_base, row_tamp)

    def test_forward_dry_spell_target_exact_threshold(self):
        # 6 dry days -> 0; 7 dry days -> 1
        rain_6 = np.array([10.0] + [0.0] * 6 + [5.0] * 8)
        rain_7 = np.array([10.0] + [0.0] * 7 + [5.0] * 7)
        assert _forward_dry_spell_target(rain_6, horizon=14, min_spell=7)[0] == 0.0
        assert _forward_dry_spell_target(rain_7, horizon=14, min_spell=7)[0] == 1.0

    def test_forward_excess_rain_target(self):
        rain_ok = np.array([0.0] + [10.0] * 14)
        rain_heavy = np.array([0.0] + [0.0] * 5 + [65.0] + [0.0] * 8)
        rain_cum = np.array([0.0] + [16.0] * 14)  # 224 mm >= 200 mm
        assert _forward_excess_rain_target(rain_ok, horizon=14)[0] == 0.0
        assert _forward_excess_rain_target(rain_heavy, horizon=14)[0] == 1.0
        assert _forward_excess_rain_target(rain_cum, horizon=14)[0] == 1.0


# ------------------------------------------------------------------
# 2. Acquired Multi-District Dataset Quality Tests
# ------------------------------------------------------------------

class TestAcquiredMLDatasets:
    def test_nasa_power_multi_district_dataset_if_present(self):
        path = ML_DATA_DIR / "nasa_power_telangana_12districts_2010_2025.csv"
        if not path.exists():
            pytest.skip("ML NASA POWER dataset not yet acquired.")
        df = pd.read_csv(path)
        assert df["district"].nunique() >= 10
        assert df.duplicated(subset=["district", "date"]).sum() == 0
        assert (df["nasa_precip_mm"].dropna() >= 0).all()
        assert df["date"].min() <= "2010-01-31"
        assert df["date"].max() >= "2025-12-01"

    def test_open_meteo_multi_district_dataset_if_present(self):
        path = ML_DATA_DIR / "open_meteo_telangana_12districts_2016_2025.csv"
        if not path.exists():
            pytest.skip("ML Open-Meteo dataset not yet acquired.")
        df = pd.read_csv(path)
        assert df["district"].nunique() == 12
        assert df.duplicated(subset=["district", "date"]).sum() == 0
        assert df["om_et0_mm"].isna().sum() == 0
        assert (df["om_et0_mm"] >= 0).all()
        assert df["date"].min() <= "2016-01-31"
        assert df["date"].max() >= "2025-12-01"

    def test_soilgrids_schema_if_present(self):
        path = ML_DATA_DIR / "soilgrids_telangana_12districts.csv"
        if not path.exists():
            pytest.skip("ML SoilGrids dataset not yet acquired.")
        df = pd.read_csv(path)
        assert len(df) == 12
        assert "district" in df.columns
        assert "soil_clay_0_5cm" in df.columns

    def test_manifest_exists_if_acquired(self):
        path = ML_DATA_DIR / "acquisition_manifest.json"
        if not path.exists():
            pytest.skip("Acquisition manifest not yet generated.")
        manifest = json.loads(path.read_text(encoding="utf-8"))
        assert "nasa_power" in manifest
        assert "open_meteo" in manifest
        assert "soilgrids" in manifest
        assert "yield_data_status" in manifest

    def test_training_report_integrity_if_present(self):
        path = MODEL_DIR / "training_report.json"
        if not path.exists():
            pytest.skip("Training report not yet generated.")
        report = json.loads(path.read_text(encoding="utf-8"))
        assert report["district_count"] == 12
        expected_models = {
            "seasonshield_rule_baseline",
            "dummy_prior",
            "logistic_regression",
            "random_forest",
            "xgboost",
            "lightgbm",
            "flaml_automl",
        }
        for target in ("dry_spell_14d", "excess_rain_14d"):
            t = report["targets"][target]
            assert expected_models.issubset(set(t["models"].keys()))
            assert set(t["split_sizes"].keys()) == {
                "train_2010_2021",
                "val_2022_2023",
                "test_2024_2025",
            }
            assert t["spatial_groupkfold_4fold"]["mean_pr_auc"] is not None
            assert t["shap_global_importance"]["method"] in ("TreeExplainer", "LinearLogOddsExact")
            assert len(t["shap_global_importance"]["top_features"]) > 0


# ------------------------------------------------------------------
# 3. ML Artifacts, Inference & Graceful Degradation Tests
# ------------------------------------------------------------------

class TestMLIntegration:
    def test_ml_models_endpoint_and_openapi(self, client):
        r = client.get("/ml/models")
        assert r.status_code == 200
        body = r.json()
        assert "ml_runtime_available" in body
        assert "dry_spell_14d" in body["models"]
        assert "excess_rain_14d" in body["models"]

        spec = client.get("/openapi.json").json()
        for path in ("/ml/models", "/ml/predict-risk", "/hybrid-risk"):
            assert path in spec["paths"]

    def test_ml_predict_graceful_when_runtime_unavailable(self):
        ml_service._load_model_bundle.cache_clear()
        with patch.object(ml_service, "_try_import_ml", return_value=(None, None, "ML runtime missing")):
            res = ml_service.predict_weather_risk(17.7167, 78.65, target="dry_spell_14d")
        ml_service._load_model_bundle.cache_clear()
        assert res["available"] is False
        assert res["data_type"] == "ML_UNAVAILABLE"

    def test_ml_predict_validates_target_query(self, client):
        assert client.get("/ml/predict-risk", params={
            "latitude": 17.7, "longitude": 78.6, "target": "yield_loss_fake"
        }).status_code == 422

    @pytest.mark.parametrize("target", ["dry_spell_14d", "excess_rain_14d"])
    def test_ml_predict_end_to_end_when_trained(self, client, target):
        status = ml_service.get_ml_status()
        if not status["models"][target]["runtime_available"]:
            pytest.skip("ML runtime or trained model not available in this interpreter.")
        r = client.get("/ml/predict-risk", params={
            "latitude": 17.3850,
            "longitude": 78.4867,
            "target": target,
            "as_of_date": "2025-07-15",
        })
        assert r.status_code == 200
        body = r.json()
        assert body["available"] is True
        assert body["target"] == target
        assert body["data_type"] == "ML_PROBABILISTIC_PREDICTION"
        assert 0.0 <= body["probability"] <= 1.0
        assert isinstance(body["shap_top_drivers"], list)
        assert len(body["shap_top_drivers"]) > 0
        assert body["inference_ms"] >= 0

    def test_hybrid_risk_endpoint_keeps_sources_distinct(self, client):
        with patch.object(ml_service, "fetch_open_meteo_forecast", side_effect=RuntimeError("offline")):
            r = client.get("/hybrid-risk", params={
                "latitude": 17.7167,
                "longitude": 78.65,
                "crop": "Rice",
                "sowing_date": "2027-06-15",
                "acreage": 2,
                "as_of_date": "2025-07-15",
            })
        assert r.status_code == 200
        body = r.json()
        assert body["observed_historical"]["weather_summary"]["data_type"] == "OBSERVED_2025"
        assert body["heuristic_simulation"]["data_type"] == "SINGLE_YEAR_HEURISTIC_SIMULATION"
        assert body["live_forecast"]["data_type"] == "LIVE_FORECAST_UNAVAILABLE"
        assert body["hybrid_synthesis"]["data_type"] == "HYBRID_SYNTHESIS_INDEX"
        if body["ml_predictions"]["dry_spell_14d"]["available"]:
            assert 0.0 <= body["hybrid_synthesis"]["combined_weather_stress_index"] <= 1.0
