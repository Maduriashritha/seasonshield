import hashlib
import json
import sys
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
from fastapi.testclient import TestClient

REPO = Path(__file__).resolve().parent.parent.parent
BACKEND_DIR = REPO / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main as api_main
from services import ml_service

MODEL_DIR = BACKEND_DIR / "models" / "ml"
BACKUP_DIR = MODEL_DIR / "backups" / "p2_baseline"
P3_MODEL_DIR = BACKEND_DIR / "models" / "ml_p3"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


@pytest.fixture()
def client():
    return TestClient(api_main.app)


class TestP3SelectivePromotionAndRollback:
    def test_p2_backup_exists_and_checksums_match(self):
        manifest_path = BACKUP_DIR / "backup_manifest.json"
        assert manifest_path.exists()
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for fname, info in manifest["files"].items():
            p = BACKUP_DIR / fname
            assert p.exists()
            assert _sha256(p) == info["sha256"]
        # excess_rain_14d must remain byte-for-byte identical to P2 baseline!
        assert _sha256(MODEL_DIR / "excess_rain_14d_model.joblib") == manifest["untouched_excess_rain_14d_sha256"]

    def test_rollback_bundle_loads_and_predicts_when_ml_available(self):
        joblib = pytest.importorskip("joblib")
        import pandas as pd

        bak = joblib.load(BACKUP_DIR / "dry_spell_14d_model.joblib")
        assert bak["version"] == "2.0.0"
        assert bak["selected_model_name"] == "flaml_automl"
        X_dummy = pd.DataFrame([np.zeros(len(bak["feature_columns"]))], columns=bak["feature_columns"])
        prob = float(bak["probability_model"].predict_proba(X_dummy)[0, 1])
        assert 0.0 <= prob <= 1.0

    def test_promoted_dry_spell_uses_linear_explainer_and_platt_calibration(self, client):
        status = ml_service.get_ml_status()
        if not status["models"]["dry_spell_14d"]["runtime_available"]:
            pytest.skip("ML runtime unavailable in this interpreter.")
        assert status["models"]["dry_spell_14d"]["selected_model"] == "logistic_regression"
        assert status["models"]["dry_spell_14d"]["calibration_method"] == "platt_sigmoid"
        assert status["models"]["excess_rain_14d"]["selected_model"] == "flaml_automl"

        r = client.get("/ml/predict-risk", params={
            "latitude": 17.3850,
            "longitude": 78.4867,
            "target": "dry_spell_14d",
            "as_of_date": "2025-07-15",
        })
        assert r.status_code == 200
        body = r.json()
        assert body["model_version"] == "3.0.0"
        assert body["selected_model_name"] == "logistic_regression"
        assert body["calibrated"] is True
        assert body["calibration_method"] == "platt_sigmoid"
        assert body["explainer_method"] == "LinearLogOddsExact"
        assert body["shap_unit"] == "log_odds"
        assert body["shap_prob_reconstruction_err"] < 1e-6
        assert body["risk_band"] in ("LOW", "MODERATE", "HIGH")
        assert body["risk_bands_oof_quantile"]["moderate_upper"] < 0.65
        assert len(body["shap_top_drivers"]) == 5
        assert all(d["shap_unit"] == "log_odds" for d in body["shap_top_drivers"])

    def test_excess_rain_still_p2_and_uses_cached_tree_explainer(self, client):
        status = ml_service.get_ml_status()
        if not status["models"]["excess_rain_14d"]["runtime_available"]:
            pytest.skip("ML runtime unavailable in this interpreter.")
        ml_service._TREE_EXPLAINER_CACHE.clear()
        r1 = client.get("/ml/predict-risk", params={
            "latitude": 17.3850,
            "longitude": 78.4867,
            "target": "excess_rain_14d",
            "as_of_date": "2025-07-15",
        })
        assert r1.status_code == 200
        b1 = r1.json()
        assert b1["model_version"] == "2.0.0"
        assert b1["selected_model_name"] == "flaml_automl"
        assert b1["explainer_method"] == "TreeExplainer"
        assert b1["shap_unit"] in ("log_odds", "probability")
        assert ("excess_rain_14d", "2.0.0") in ml_service._TREE_EXPLAINER_CACHE

        cached_obj = ml_service._TREE_EXPLAINER_CACHE[("excess_rain_14d", "2.0.0")]
        r2 = client.get("/ml/predict-risk", params={
            "latitude": 17.3850,
            "longitude": 78.4867,
            "target": "excess_rain_14d",
            "as_of_date": "2025-07-15",
        })
        assert r2.status_code == 200
        assert ml_service._TREE_EXPLAINER_CACHE[("excess_rain_14d", "2.0.0")] is cached_obj

    def test_hybrid_risk_backward_compatible_with_promoted_dry_spell(self, client):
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
        assert body["hybrid_synthesis"]["data_type"] == "HYBRID_SYNTHESIS_INDEX"
        dry = body["ml_predictions"]["dry_spell_14d"]
        wet = body["ml_predictions"]["excess_rain_14d"]
        if dry["available"]:
            assert dry["model_version"] == "3.0.0"
            assert wet["model_version"] == "2.0.0"
            assert dry["explainer_method"] == "LinearLogOddsExact"
            assert wet["explainer_method"] == "TreeExplainer"

    def test_excess_rain_followup_report_excludes_2024_2025(self):
        rep_path = P3_MODEL_DIR / "excess_rain_followup_report.json"
        if not rep_path.exists():
            pytest.skip("Excess rainfall follow-up report not yet generated.")
        rep = json.loads(rep_path.read_text(encoding="utf-8"))
        assert "2024" not in rep["prevalence_by_year_2010_2023"]
        assert "2025" not in rep["prevalence_by_year_2010_2023"]
        assert "excess_rain_14d" in rep["horizons"]
        assert "excess_rain_7d" in rep["horizons"]
