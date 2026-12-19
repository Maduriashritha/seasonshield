import concurrent.futures
import hashlib
import json
import sys
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from geopy.exc import GeocoderServiceError

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main as api_main
from services import (
    gemini_service,
    historical_weather,
    location_service,
    ml_service,
    recommendation_engine,
)

MODEL_DIR = BACKEND_DIR / "models" / "ml"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture()
def client():
    return TestClient(api_main.app)


class TestProductionModelIntegrity:
    def test_p2_p3_production_hashes_unchanged(self):
        assert _sha256(MODEL_DIR / "dry_spell_14d_model.joblib") == (
            "9e5523beea862739bb6a863a30adeca1dea530bfd29c057b27362f7d0346888a"
        )
        assert _sha256(MODEL_DIR / "excess_rain_14d_model.joblib") == (
            "8db664139c74d62614dbb240e809ed8e2cc135b49f1937debabe183b6ca6fa53"
        )


class TestValidationAndGuards:
    def test_ml_predict_rejects_future_and_out_of_range_as_of_date(self, client):
        # Future date must return 400 (never hit live NASA POWER or silently substitute 2025-12-31)
        r_future = client.get("/ml/predict-risk", params={
            "latitude": 17.385, "longitude": 78.4867, "as_of_date": "2099-01-01"
        })
        assert r_future.status_code == 400
        assert "future" in r_future.json()["detail"].lower()

        # Ancient date before 2010 snapshot must return 400 offline when ML runtime is available,
        # or gracefully report available=False in the non-ML runtime (.venv)
        with patch.object(ml_service, "fetch_nasa_power_history", side_effect=RuntimeError("offline")):
            r_old = client.get("/ml/predict-risk", params={
                "latitude": 17.385, "longitude": 78.4867, "as_of_date": "1990-01-01"
            })
        if ml_service.get_ml_status()["ml_runtime_available"]:
            assert r_old.status_code == 400
            assert "insufficient" in r_old.json()["detail"].lower()
        else:
            assert r_old.status_code == 200
            assert r_old.json()["available"] is False

    def test_ml_predict_rejects_out_of_region_coordinates(self, client):
        # Delhi must be rejected consistently with /weather and /risk
        r_delhi = client.get("/ml/predict-risk", params={
            "latitude": 28.6139, "longitude": 77.2090, "as_of_date": "2025-07-15"
        })
        assert r_delhi.status_code == 400
        assert "telangana" in r_delhi.json()["detail"].lower()

        # Ocean coordinates must also be rejected
        r_ocean = client.get("/ml/predict-risk", params={
            "latitude": 0.0, "longitude": 0.0, "as_of_date": "2025-07-15"
        })
        assert r_ocean.status_code == 400

    def test_health_additive_fields_and_security_headers(self, client):
        r = client.get("/health")
        assert r.status_code == 200
        body = r.json()
        # Preserved original keys
        assert body["status"] == "healthy"
        assert body["application"] == "SeasonShield"
        assert body["dataset_available"] is True
        assert "gemini_configured" in body
        # Additive hardening keys
        assert body["varieties_available"] is True
        assert body["districts_available"] is True
        assert isinstance(body["cache_writable"], bool)
        assert "dry_spell_14d" in body["ml_artifacts_present"]
        assert "excess_rain_14d" in body["ml_artifacts_present"]
        # Security & trace headers
        assert r.headers.get("X-Content-Type-Options") == "nosniff"
        assert r.headers.get("X-Frame-Options") == "DENY"
        assert r.headers.get("Referrer-Policy") == "no-referrer"
        assert r.headers.get("X-Request-ID")

    def test_ml_models_reports_active_target_versions(self, client):
        r = client.get("/ml/models")
        assert r.status_code == 200
        body = r.json()
        assert body["active_target_versions"]["dry_spell_14d"] == "3.0.0"
        assert body["active_target_versions"]["excess_rain_14d"] == "2.0.0"


class TestGeocodingSemanticsAndCache:
    def setup_method(self):
        location_service._geocode_cached.cache_clear()

    def test_geocoding_outage_returns_503_not_404(self, client):
        with patch.object(location_service.geolocator, "geocode", side_effect=GeocoderServiceError("down")):
            r = client.get("/location", params={"place": "Warangal"})
        assert r.status_code == 503

    def test_geocoding_none_miss_is_not_poisoned(self):
        fake_hit = MagicMock(address="Warangal, Telangana", latitude=17.9689, longitude=79.5941)
        with (
            patch.object(location_service, "_NOMINATIM_MIN_INTERVAL_SEC", 0.0),
            patch.object(location_service.geolocator, "geocode", side_effect=[None, fake_hit]) as mock_geo,
        ):
            r1 = location_service.get_coordinates("Warangal")
            r2 = location_service.get_coordinates("Warangal")
        assert r1["success"] is False and r1["error_type"] == "NOT_FOUND"
        assert r2["success"] is True
        assert mock_geo.call_count == 2


class TestCacheAtomicAndGeminiRobustness:
    def test_atomic_weather_cache_and_corrupt_recovery(self, tmp_path):
        cpath = tmp_path / "test_cache.json"
        historical_weather._write_cache(cpath, {"ok": True, "value": 42})
        data, fresh = historical_weather._read_cache(cpath, max_age_seconds=3600)
        assert data == {"ok": True, "value": 42}
        assert fresh is True

        # Expired stale cache beyond 180-day cap is not treated as fresh
        old_payload = {"_cached_at": time.time() - (200 * 24 * 3600), "data": {"old": True}}
        cpath.write_text(json.dumps(old_payload), encoding="utf-8")
        _, fresh_stale = historical_weather._read_cache(cpath, max_age_seconds=historical_weather.STALE_CACHE_MAX_AGE_SECONDS)
        assert fresh_stale is False

        # Corrupt JSON recovers cleanly instead of crashing
        cpath.write_text("{corrupt", encoding="utf-8")
        data_bad, fresh_bad = historical_weather._read_cache(cpath, max_age_seconds=3600)
        assert data_bad is None and fresh_bad is False

    def test_gemini_batch_partial_malformed_id_preserves_valid_items(self):
        raw = json.dumps([
            {"id": "not-an-int", "explanation": "bad"},
            {"id": 0, "explanation": "Valid explanation zero."},
            {"id": 1, "explanation": "Valid explanation one."},
        ])
        parsed = gemini_service._parse_batch_json(raw)
        assert parsed == {0: "Valid explanation zero.", 1: "Valid explanation one."}

    def test_gemini_empty_text_returns_unavailable_message(self):
        gemini_service.clear_explanation_cache()
        mock_client = MagicMock()
        mock_client.models.generate_content.return_value = MagicMock(text=None)
        with patch.object(gemini_service, "_get_client", return_value=mock_client):
            res = gemini_service.explain_farming_risk({"crop": "Rice", "k": "empty"})
        assert res == gemini_service.UNAVAILABLE_MESSAGE

    def test_gemini_url_query_key_redacted(self):
        err = RuntimeError("GET https://example.com/v1?key=SECRET12345&foo=bar failed")
        sanitized = gemini_service._sanitize_error(err)
        assert "SECRET12345" not in sanitized
        assert "[REDACTED]" in sanitized

    def test_recommendation_logs_warning_on_variety_error(self, caplog):
        with (
            patch.object(recommendation_engine, "generate_alerts", return_value={"alerts": []}),
            patch.object(recommendation_engine, "get_crop_varieties", side_effect=FileNotFoundError("missing")),
        ):
            res = recommendation_engine.generate_recommendations(17.5, 78.5, "Rice", "2025-06-15")
        assert res["recommended_varieties"] == []
        assert any("Failed to load crop varieties" in rec.message for rec in caplog.records)


class TestMLPerformanceShapFallbackAndConcurrency:
    def test_shap_exception_falls_back_gracefully(self):
        joblib = pytest.importorskip("joblib")
        import pandas as pd

        bundle = joblib.load(MODEL_DIR / "dry_spell_14d_model.joblib")
        X = pd.DataFrame([[0.0] * len(bundle["feature_columns"])], columns=bundle["feature_columns"])
        bad_pipe = MagicMock()
        bad_pipe.steps = [("imp", MagicMock()), ("clf", MagicMock())]
        bad_pipe.__getitem__.side_effect = RuntimeError("boom")
        expl = ml_service._explain_single_prediction(None, bad_pipe, X, bundle["feature_columns"], 0.3)
        assert expl["explainer_method"] == "unavailable"
        assert expl["drivers"] == []

    def test_hybrid_risk_computes_features_once(self, client):
        status = ml_service.get_ml_status()
        if not status["models"]["dry_spell_14d"]["runtime_available"]:
            pytest.skip("ML runtime unavailable in this interpreter.")
        with (
            patch.object(ml_service, "fetch_open_meteo_forecast", side_effect=RuntimeError("offline")),
            patch.object(ml_service, "fetch_nasa_power_history", side_effect=RuntimeError("offline")),
            patch.object(ml_service, "_prepare_point_features", wraps=ml_service._prepare_point_features) as spy,
        ):
            r = client.get("/hybrid-risk", params={
                "latitude": 17.385,
                "longitude": 78.4867,
                "crop": "Rice",
                "sowing_date": "2025-06-15",
                "acreage": 2,
                "as_of_date": "2025-07-15",
            })
        assert r.status_code == 200
        assert spy.call_count == 1
        dry = r.json()["ml_predictions"]["dry_spell_14d"]
        assert "timing_breakdown_ms" in dry
        assert "staleness_days" in dry

    def test_concurrent_gemini_cache_and_health_load_smoke(self, client):
        gemini_service.clear_explanation_cache()

        def _cache_worker(i):
            key = f"k_{i % 16}"
            gemini_service._cache_set(key, f"val_{i}")
            return gemini_service._cache_get(key)

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            results = list(ex.map(_cache_worker, range(200)))
        assert all(isinstance(v, str) for v in results)
        stats = gemini_service.get_cache_stats()
        assert stats["entries"] <= 16

        # Light concurrent endpoint load smoke test
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
            responses = list(ex.map(lambda _: client.get("/health").status_code, range(24)))
        assert all(code == 200 for code in responses)
