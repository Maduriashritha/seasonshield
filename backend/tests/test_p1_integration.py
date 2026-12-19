import json
import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main as api_main
from services import alert_engine, crop_varieties, gemini_service, historical_weather


@pytest.fixture()
def client():
    return TestClient(api_main.app)


@pytest.fixture(autouse=True)
def clean_gemini_cache():
    gemini_service.clear_explanation_cache()
    yield
    gemini_service.clear_explanation_cache()


# ------------------------------------------------------------------
# 1. API Integration Tests (real FastAPI routing + Pydantic checks)
# ------------------------------------------------------------------

class TestAPIIntegration:
    def test_root_and_health(self, client):
        r = client.get("/")
        assert r.status_code == 200
        assert r.json()["version"] == api_main.app.version

        h = client.get("/health")
        assert h.status_code == 200
        body = h.json()
        assert body["status"] == "healthy"
        assert body["dataset_available"] is True
        assert "gemini_configured" in body

    def test_districts_and_villages_no_placeholders(self, client):
        d = client.get("/districts")
        assert d.status_code == 200
        assert d.json()["district_count"] == 33
        assert "HYDERABAD" in d.json()["districts"]

        v = client.get("/villages")
        assert v.status_code == 200
        payload = v.json()
        assert payload["villages"] == []
        assert "Village 4" not in json.dumps(payload)
        assert payload["district_count"] == 33

    def test_crop_varieties_endpoint(self, client):
        r_all = client.get("/crop-varieties")
        assert r_all.status_code == 200
        assert r_all.json()["variety_count"] == 14

        r_rice = client.get("/crop-varieties", params={"crop": "rice"})
        assert r_rice.status_code == 200
        assert r_rice.json()["crop_filter"] == "Rice"
        assert r_rice.json()["variety_count"] == 4

        r_bad = client.get("/crop-varieties", params={"crop": "UnknownCrop"})
        assert r_bad.status_code == 400

    def test_risk_and_crop_stages_endpoints(self, client):
        r_risk = client.get(
            "/risk",
            params={
                "latitude": 17.7167,
                "longitude": 78.65,
                "crop": "Cotton",
                "sowing_date": "2027-06-15",
                "acreage": 2,
            },
        )
        assert r_risk.status_code == 200
        assert r_risk.json()["crop"] == "Cotton"
        assert r_risk.json()["data_type"] == "SINGLE_YEAR_HEURISTIC_SIMULATION"

        r_stages = client.get(
            "/crop-stages",
            params={
                "latitude": 17.7167,
                "longitude": 78.65,
                "crop": "rice",
                "sowing_date": "2027-06-15",
            },
        )
        assert r_stages.status_code == 200
        assert r_stages.json()["covered_critical_stages"] == 4

    def test_query_validation_422_and_region_guard_400(self, client):
        # FastAPI Query bounds -> 422
        assert client.get("/weather", params={"latitude": 999, "longitude": 78}).status_code == 422
        assert client.get("/risk", params={
            "latitude": 17.7, "longitude": 78.6, "crop": "Rice", "sowing_date": "2027-06-15", "acreage": -1
        }).status_code == 422
        assert client.get("/crop-stages", params={
            "latitude": 17.7, "longitude": 78.6, "crop": "Rice", "sowing_date": "06-15-2027"
        }).status_code == 422

        # Out-of-region coordinate (Delhi) -> 400
        r_delhi = client.get("/weather", params={"latitude": 28.6139, "longitude": 77.2090})
        assert r_delhi.status_code == 400
        assert "nearest supported Telangana" in r_delhi.json()["detail"]

    def test_historical_and_forecast_weather_endpoints(self, client):
        fake_hist = {
            "data_source": "NASA POWER Daily Point API (Community: AG)",
            "data_type": "HISTORICAL_NASA_POWER",
            "location": {"latitude": 17.7167, "longitude": 78.65},
            "period": {"start_date": "2020-01-01", "end_date": "2025-12-31"},
            "duplicate_dates_removed": 0,
            "summary": {"total_records": 2192},
            "cache_status": "HIT",
            "fallback_used": False,
        }
        fake_fc = {
            "data_source": "Open-Meteo Forecast API",
            "data_type": "LIVE_FORECAST_OPEN_METEO",
            "location": {"latitude": 17.7167, "longitude": 78.65},
            "forecast_days": 7,
            "duplicate_dates_removed": 0,
            "records": [{"date": "2026-12-19", "precipitation_mm": 0.0}],
            "cache_status": "HIT",
        }
        with (
            patch.object(api_main, "get_historical_weather", return_value=fake_hist),
            patch.object(api_main, "fetch_open_meteo_forecast", return_value=fake_fc),
        ):
            r_hist = client.get("/weather/historical", params={"latitude": 17.7167, "longitude": 78.65})
            assert r_hist.status_code == 200
            assert r_hist.json()["data_type"] == "HISTORICAL_NASA_POWER"

            r_fc = client.get("/weather/forecast", params={"latitude": 17.7167, "longitude": 78.65, "forecast_days": 7})
            assert r_fc.status_code == 200
            assert r_fc.json()["data_type"] == "LIVE_FORECAST_OPEN_METEO"

    def test_recommendations_includes_verified_varieties(self, client):
        with patch.object(
            alert_engine,
            "explain_farming_risks_batch",
            side_effect=lambda items: ["Preparedness note."] * len(items),
        ):
            r = client.get(
                "/recommendations",
                params={
                    "latitude": 17.7167,
                    "longitude": 78.65,
                    "crop": "Maize",
                    "sowing_date": "2027-06-15",
                    "acreage": 3,
                },
            )
        assert r.status_code == 200
        varieties = r.json()["recommended_varieties"]
        assert len(varieties) == 3
        names = {v["variety"] for v in varieties}
        assert "DHM 117" in names

    def test_openapi_documents_new_endpoints(self, client):
        spec = client.get("/openapi.json").json()
        for path in ("/risk", "/crop-stages", "/crop-varieties", "/districts", "/weather/historical", "/weather/forecast"):
            assert path in spec["paths"]


# ------------------------------------------------------------------
# 2. Dataset Validation Tests (original files intact + enriched valid)
# ------------------------------------------------------------------

class TestDatasets:
    def test_imd_gridded_2025_integrity(self):
        path = BACKEND_DIR / "data" / "processed" / "telangana_gridded_rainfall_2025.csv"
        df = pd.read_csv(path)
        assert len(df) == 132130
        assert df["RAINFALL_mm"].isna().sum() == 0
        assert (df["RAINFALL_mm"] < 0).sum() == 0
        assert df.duplicated(subset=["DATE", "LATITUDE", "LONGITUDE"]).sum() == 0

    def test_nasa_power_enriched_snapshot_integrity(self):
        path = BACKEND_DIR / "data" / "enriched" / "nasa_power_telangana_ref_2020_2025.csv"
        assert path.exists()
        df = pd.read_csv(path)
        assert len(df) == 2192
        assert df["date"].duplicated().sum() == 0
        assert df["precipitation_mm"].isna().sum() == 0
        assert (df["precipitation_mm"] < 0).sum() == 0
        assert df["data_source"].unique().tolist() == ["HISTORICAL_NASA_POWER"]

    def test_original_datasets_preserved(self):
        # Verify original CSVs were never deleted or overwritten with fabricated durations
        orig_varieties = pd.read_csv(BACKEND_DIR / "data" / "processed" / "crop_varieties_clean.csv")
        assert len(orig_varieties) == 14
        assert orig_varieties["duration_days"].isna().all()
        assert (BACKEND_DIR / "data" / "RF25_ind2024_rfp25.csv").exists()
        assert (BACKEND_DIR / "data" / "gwl_manual_quarterly_telangana_gw_ts_2026_2030.csv").exists()
        assert (BACKEND_DIR / "data" / "PROVENANCE.md").exists()


# ------------------------------------------------------------------
# 3. Crop Variety Tests
# ------------------------------------------------------------------

class TestCropVarieties:
    def test_verified_durations_and_cotton_null(self):
        data = crop_varieties.get_crop_varieties()
        assert data["variety_count"] == 14
        by_name = {v["variety"]: v for v in data["varieties"]}
        dhm117 = by_name["DHM 117"]
        assert dhm117["duration_days_min"] == 90
        assert dhm117["duration_days_max"] == 105
        assert dhm117["duration_confidence"] == "pjtsau_primary"

        cotton = [v for v in data["varieties"] if v["crop"] == "Cotton"][0]
        assert cotton["duration_days_min"] is None
        assert cotton["duration_days_max"] is None
        assert cotton["duration_confidence"] == "varies_by_hybrid"

    def test_red_gram_mapping(self):
        rg = crop_varieties.get_crop_varieties("red gram")
        assert rg["variety_count"] == 5
        assert all(v["crop"] == "Red gram" for v in rg["varieties"])


# ------------------------------------------------------------------
# 4. Historical Weather Client Tests (Sentinels, Dedupe, Cache, Fallback)
# ------------------------------------------------------------------

class TestHistoricalWeather:
    def test_nasa_sentinel_cleaning_and_deduplication(self):
        payload = {
            "properties": {
                "parameter": {
                    "PRECTOTCORR": {"20250601": 10.5, "20250602": -999.0, "20250603": 0.0},
                    "T2M_MAX": {"20250601": 34.2, "20250602": -999.0, "20250603": 35.1},
                    "T2M_MIN": {"20250601": 24.0, "20250602": 23.5, "20250603": -999.0},
                    "RH2M": {"20250601": 65.0, "20250602": 120.0, "20250603": 70.0},
                    "ALLSKY_SFC_SW_DWN": {"20250601": 20.1, "20250602": 19.0, "20250603": 18.0},
                }
            }
        }
        parsed = historical_weather._parse_nasa_power_response(payload)
        assert parsed[1]["precipitation_mm"] is None
        assert parsed[1]["temp_max_c"] is None
        assert parsed[1]["relative_humidity_pct"] is None  # >100% invalid
        assert parsed[2]["temp_min_c"] is None

        duped = parsed + [parsed[0]]
        deduped, removed = historical_weather._deduplicate_and_sort(duped)
        assert len(deduped) == 3
        assert removed == 1

    def test_nasa_cache_miss_then_hit(self, tmp_path):
        fake_payload = {
            "properties": {
                "parameter": {
                    "PRECTOTCORR": {"20250601": 5.0, "20250602": 0.0},
                    "T2M_MAX": {"20250601": 33.0, "20250602": 34.0},
                    "T2M_MIN": {"20250601": 23.0, "20250602": 24.0},
                    "RH2M": {"20250601": 60.0, "20250602": 58.0},
                    "ALLSKY_SFC_SW_DWN": {"20250601": 20.0, "20250602": 21.0},
                }
            }
        }
        with (
            patch.object(historical_weather, "CACHE_DIR", tmp_path),
            patch.object(historical_weather, "_http_get_json", return_value=fake_payload) as mock_http,
        ):
            r1 = historical_weather.fetch_nasa_power_history(17.7, 78.6, "2025-06-01", "2025-06-02")
            r2 = historical_weather.fetch_nasa_power_history(17.7, 78.6, "2025-06-01", "2025-06-02")
        assert r1["cache_status"] == "MISS"
        assert r2["cache_status"] == "HIT"
        assert mock_http.call_count == 1

    def test_fallback_chain_nasa_to_open_meteo_to_local_imd(self, tmp_path):
        with (
            patch.object(historical_weather, "CACHE_DIR", tmp_path),
            patch.object(historical_weather, "fetch_nasa_power_history", side_effect=RuntimeError("down")),
            patch.object(historical_weather, "fetch_open_meteo_history", side_effect=RuntimeError("down")),
        ):
            res = historical_weather.get_historical_weather(17.7167, 78.65, "2025-01-01", "2025-12-31")
        assert res["fallback_used"] is True
        assert res["data_type"] == "OBSERVED_2025_LOCAL_FALLBACK"
        assert res["summary"]["total_records"] == 365
        assert len(res["fallback_reasons"]) == 3

    def test_date_range_validation(self):
        with pytest.raises(ValueError):
            historical_weather._validate_date_range("2025-12-31", "2025-01-01")
        with pytest.raises(ValueError):
            historical_weather._validate_date_range("2000-01-01", "2025-01-01")  # > 15 yrs


# ------------------------------------------------------------------
# 5. Gemini Batching, Retry & Failure-Handling Tests
# ------------------------------------------------------------------

class TestGeminiOptimization:
    def test_batches_multiple_alerts_into_single_call_and_caches(self):
        items = [
            {"crop": "Rice", "critical_crop_day": 20, "severity": "HIGH"},
            {"crop": "Rice", "critical_crop_day": 75, "severity": "MODERATE"},
            {"crop": "Rice", "critical_crop_day": 100, "severity": "HIGH"},
        ]
        batch_reply = json.dumps([
            {"id": 0, "explanation": "Exp 0"},
            {"id": 1, "explanation": "Exp 1"},
            {"id": 2, "explanation": "Exp 2"},
        ])
        with patch.object(gemini_service, "_generate_content_with_retry", return_value=batch_reply) as mock_gen:
            r1 = gemini_service.explain_farming_risks_batch(items)
            r2 = gemini_service.explain_farming_risks_batch(items)

        assert r1 == ["Exp 0", "Exp 1", "Exp 2"]
        assert r2 == ["Exp 0", "Exp 1", "Exp 2"]
        assert mock_gen.call_count == 1  # 1 batched call, 0 on second hit!

    def test_retry_on_transient_rate_limit_then_succeeds(self):
        mock_client = MagicMock()
        mock_client.models.generate_content.side_effect = [
            RuntimeError("429 RESOURCE_EXHAUSTED"),
            MagicMock(text="Recovered!"),
        ]
        with (
            patch.object(gemini_service, "_get_client", return_value=mock_client),
            patch("tenacity.nap.time.sleep", return_value=None),
        ):
            out = gemini_service._generate_content_with_retry("prompt")
        assert out == "Recovered!"
        assert mock_client.models.generate_content.call_count == 2

    def test_no_retry_when_api_key_missing(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}, clear=False):
            with pytest.raises(gemini_service.GeminiConfigurationError):
                gemini_service._generate_content_with_retry("prompt")

    def test_malformed_batch_response_falls_back_gracefully(self):
        items = [{"a": 1}, {"a": 2}]
        with patch.object(gemini_service, "_generate_content_with_retry", return_value="not json"):
            out = gemini_service.explain_farming_risks_batch(items)
        assert out == [gemini_service.UNAVAILABLE_MESSAGE, gemini_service.UNAVAILABLE_MESSAGE]

    def test_api_key_redacted_in_sanitized_errors(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": "SUPER_SECRET_KEY_123"}, clear=False):
            msg = gemini_service._sanitize_error(RuntimeError("Bad request key=SUPER_SECRET_KEY_123"))
        assert "SUPER_SECRET_KEY_123" not in msg
        assert "[REDACTED]" in msg
