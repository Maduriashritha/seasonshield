import os
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi import HTTPException
from geopy.exc import GeocoderTimedOut

import main as api_main
from models.profiles import normalize_crop_name
from services import alert_engine, gemini_service, location_service
from services.crop_stage_analysis import analyze_crop_stage_risk
from services.dry_spell_analysis import detect_dry_spells
from services.recommendation_engine import generate_recommendations
from services.risk_engine import run_risk_analysis
from services.weather_data import get_daily_rainfall, get_weather_data


class TestProfiles(unittest.TestCase):
    def test_normalize_crop_name_case_and_whitespace(self):
        self.assertEqual(normalize_crop_name("rice"), "Rice")
        self.assertEqual(normalize_crop_name("  RED GRAM  "), "Red gram")
        self.assertEqual(normalize_crop_name("Cotton"), "Cotton")

    def test_normalize_crop_name_invalid(self):
        with self.assertRaises(ValueError):
            normalize_crop_name("")
        with self.assertRaises(ValueError):
            normalize_crop_name("Wheat")


class TestWeatherData(unittest.TestCase):
    def test_valid_telangana_location(self):
        res = get_weather_data(17.7167, 78.6500)
        self.assertEqual(res["data_type"], "OBSERVED_2025")
        self.assertEqual(res["observation_scope"], "FULL_YEAR_2025")
        self.assertEqual(res["observation_period"]["observation_days"], 365)
        self.assertLessEqual(res["grid_location"]["distance_from_farm_km"], 50.0)

    def test_rejects_out_of_region_delhi(self):
        with self.assertRaisesRegex(ValueError, "nearest supported Telangana"):
            get_weather_data(28.6139, 77.2090)

    def test_rejects_invalid_and_non_finite_coordinates(self):
        for lat, lon in [
            (999.0, 999.0),
            (-91.0, 78.0),
            (17.0, 181.0),
            (float("nan"), 78.0),
            (17.0, float("inf")),
        ]:
            with self.assertRaises(ValueError):
                get_weather_data(lat, lon)

    def test_get_daily_rainfall_returns_full_year(self):
        rows = get_daily_rainfall(17.7167, 78.6500)
        self.assertEqual(len(rows), 365)
        self.assertEqual(rows[0]["date"], "2025-01-01")
        self.assertEqual(rows[-1]["date"], "2025-12-31")


class TestDrySpellAndCropStage(unittest.TestCase):
    def test_dry_spell_gap_splitting_and_trailing_spell(self):
        fake_data = [
            {"date": "2025-06-01", "rainfall_mm": 0.0},
            {"date": "2025-06-02", "rainfall_mm": 0.0},
            {"date": "2025-06-03", "rainfall_mm": 0.0},
            {"date": "2025-06-04", "rainfall_mm": 0.0},
            {"date": "2025-06-05", "rainfall_mm": 0.0},
            # Gap skips 2025-06-06
            {"date": "2025-06-07", "rainfall_mm": 0.0},
            {"date": "2025-06-08", "rainfall_mm": 0.0},
            {"date": "2025-06-09", "rainfall_mm": 0.0},
            {"date": "2025-06-10", "rainfall_mm": 0.0},
            {"date": "2025-06-11", "rainfall_mm": 0.0},
            {"date": "2025-06-12", "rainfall_mm": 10.0},
            # Trailing 5-day dry spell
            {"date": "2025-10-27", "rainfall_mm": 0.0},
            {"date": "2025-10-28", "rainfall_mm": 0.0},
            {"date": "2025-10-29", "rainfall_mm": 0.0},
            {"date": "2025-10-30", "rainfall_mm": 0.0},
            {"date": "2025-10-31", "rainfall_mm": 0.0},
        ]
        with patch("services.dry_spell_analysis.get_daily_rainfall", return_value=fake_data):
            res = detect_dry_spells(17.7167, 78.6500)
        self.assertEqual(res["dry_spell_count"], 3)
        self.assertEqual(res["dry_spells"][0]["end_date"], "2025-06-05")
        self.assertEqual(res["dry_spells"][1]["start_date"], "2025-06-07")
        self.assertEqual(res["dry_spells"][2]["end_date"], "2025-10-31")

    def test_crop_stage_rice_case_insensitive(self):
        res = analyze_crop_stage_risk(17.7167, 78.6500, "rice", "2027-06-15")
        self.assertEqual(res["crop"], "Rice")
        self.assertEqual(res["covered_critical_stages"], 4)
        self.assertEqual(res["total_critical_stages"], 4)

    def test_crop_stage_outside_observation_is_none(self):
        res = analyze_crop_stage_risk(17.7167, 78.6500, "Cotton", "2027-07-15")
        last_stage = res["critical_stages"][-1]
        self.assertEqual(last_stage["coverage_status"], "OUTSIDE_OBSERVATION_PERIOD")
        self.assertIsNone(last_stage["dry_spell_overlap"])

    def test_crop_stage_rejects_leap_day(self):
        with self.assertRaises(ValueError):
            analyze_crop_stage_risk(17.7167, 78.6500, "Rice", "2028-02-29")


class TestRiskEngine(unittest.TestCase):
    def test_rice_simulation_reports_window_count(self):
        res = run_risk_analysis(17.7167, 78.6500, "rice", "2027-06-15", 2)
        self.assertEqual(res["crop"], "Rice")
        self.assertEqual(res["data_type"], "SINGLE_YEAR_HEURISTIC_SIMULATION")
        self.assertEqual(res["available_window_count"], 24)
        self.assertGreater(res["financial_analysis"]["normal_expected_revenue"], 0)

    def test_cotton_no_longer_crashes(self):
        res = run_risk_analysis(17.7167, 78.6500, "Cotton", "2027-06-15", 2)
        self.assertEqual(res["crop"], "Cotton")
        self.assertIn("extended", res["historical_period_used"])
        self.assertGreater(res["available_window_count"], 0)

    def test_rejects_invalid_acreage_and_date(self):
        for bad_acreage in [-5, 0, 10001, float("nan"), float("inf"), "abc"]:
            with self.assertRaises(ValueError):
                run_risk_analysis(17.7167, 78.6500, "Rice", "2027-06-15", bad_acreage)
        with self.assertRaises(ValueError):
            run_risk_analysis(17.7167, 78.6500, "Rice", "not-a-date", 2)


class TestRecommendationsAndAlerts(unittest.TestCase):
    def test_recommendations_reject_nan_and_inf_acreage(self):
        for bad in [float("nan"), float("inf"), float("-inf"), 0, -2, 10001]:
            with self.assertRaises(ValueError):
                generate_recommendations(
                    17.7167, 78.6500, "Rice", "2027-06-15", bad, "Borewell", alerts_result={"alerts": []}
                )

    def test_recommendations_case_insensitive_crop_and_reuse_alerts(self):
        fake_alerts = {
            "alerts": [
                {
                    "risk_type": "DRY_SPELL",
                    "severity": "HIGH",
                    "critical_crop_day": 20,
                    "historical_event": {"start_date": "2025-07-02", "end_date": "2025-07-09", "duration_days": 8, "overlap_days": 6},
                }
            ]
        }
        res = generate_recommendations(
            17.7167, 78.6500, "rice", "2027-06-15", 2, "Borewell", alerts_result=fake_alerts
        )
        self.assertEqual(res["crop"], "Rice")
        self.assertEqual(res["recommendation_count"], 1)
        self.assertEqual(res["recommendations"][0]["illustrative_planning_cost_inr"], 9000.0)

    def test_gemini_fallback_when_key_missing(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}, clear=False):
            self.assertFalse(gemini_service.is_gemini_configured())
            res = alert_engine.generate_alerts(17.7167, 78.6500, "Rice", "2027-06-15")
        self.assertGreater(res["alert_count"], 0)
        self.assertEqual(
            res["alerts"][0]["ai_explanation"],
            "AI explanation temporarily unavailable."
        )

    def test_gemini_prompt_wraps_risk_data_as_json(self):
        mock_client = MagicMock()
        mock_client.models.generate_content.return_value = MagicMock(text="Safe explanation.")
        with patch.object(gemini_service, "_get_client", return_value=mock_client):
            text = gemini_service.explain_farming_risk({"crop": "Rice", "severity": "HIGH"})
        self.assertEqual(text, "Safe explanation.")
        prompt_sent = mock_client.models.generate_content.call_args.kwargs["contents"]
        self.assertIn("<RISK_DATA>", prompt_sent)
        self.assertIn("</RISK_DATA>", prompt_sent)
        self.assertIn('"crop": "Rice"', prompt_sent)


class TestLocationService(unittest.TestCase):
    def setUp(self):
        location_service._geocode_cached.cache_clear()

    def test_rejects_blank_or_short_place(self):
        self.assertFalse(location_service.get_coordinates("")["success"])
        self.assertFalse(location_service.get_coordinates("a")["success"])

    def test_caches_successful_geocode_lookup(self):
        fake_loc = MagicMock(address="Hyderabad, Telangana, India", latitude=17.385, longitude=78.4867)
        with patch.object(location_service.geolocator, "geocode", return_value=fake_loc) as mock_geo:
            r1 = location_service.get_coordinates("Hyderabad")
            r2 = location_service.get_coordinates("  hyderabad  ")
        self.assertTrue(r1["success"])
        self.assertEqual(r1, r2)
        self.assertEqual(mock_geo.call_count, 1)

    def test_timeout_hides_internal_error_text(self):
        with patch.object(location_service.geolocator, "geocode", side_effect=GeocoderTimedOut("secret internal trace")):
            res = location_service.get_coordinates("Warangal")
        self.assertFalse(res["success"])
        self.assertNotIn("secret internal trace", res["message"])


class TestFastAPIApp(unittest.TestCase):
    def test_expected_routes_registered(self):
        paths = {route.path for route in api_main.app.routes}
        for expected in [
            "/", "/health", "/villages", "/districts", "/crop-varieties",
            "/location", "/weather", "/weather/historical", "/weather/forecast",
            "/dry-spells", "/crop-stages", "/risk", "/alerts",
            "/recommendations", "/analyze"
        ]:
            self.assertIn(expected, paths)

    def test_cors_never_combines_wildcard_and_credentials(self):
        cors_mw = [m for m in api_main.app.user_middleware if "CORSMiddleware" in str(m.cls)]
        self.assertEqual(len(cors_mw), 1)
        opts = cors_mw[0].kwargs
        if "*" in opts["allow_origins"]:
            self.assertFalse(opts["allow_credentials"])

    def test_health_endpoint_shape(self):
        res = api_main.health_check()
        self.assertIn(res["status"], ("healthy", "degraded"))
        self.assertEqual(res["application"], "SeasonShield")
        self.assertIn("dataset_available", res)
        self.assertIn("gemini_configured", res)

    def test_error_handler_maps_semantics_and_hides_paths(self):
        with self.assertRaises(HTTPException) as ctx_val:
            api_main._handle_service_error(ValueError("bad input"))
        self.assertEqual(ctx_val.exception.status_code, 400)

        with self.assertRaises(HTTPException) as ctx_fnf:
            api_main._handle_service_error(FileNotFoundError(r"C:\secret\path\file.csv"))
        self.assertEqual(ctx_fnf.exception.status_code, 503)
        self.assertNotIn("secret", ctx_fnf.exception.detail)

        with self.assertRaises(HTTPException) as ctx_500:
            api_main._handle_service_error(RuntimeError(r"C:\internal\bug"))
        self.assertEqual(ctx_500.exception.status_code, 500)
        self.assertNotIn(r"C:\internal\bug", ctx_500.exception.detail)
        self.assertNotIn("bug", ctx_500.exception.detail)

    def test_analyze_end_to_end_with_mocked_externals(self):
        fake_location = {
            "success": True,
            "place": "Hyderabad, Telangana, India",
            "latitude": 17.7167,
            "longitude": 78.6500,
        }
        with (
            patch.object(api_main, "get_coordinates", return_value=fake_location),
            patch.object(
                alert_engine,
                "explain_farming_risks_batch",
                side_effect=lambda items: ["Mocked grounded explanation."] * len(items),
            ) as mock_explain,
            patch.dict(os.environ, {"GEMINI_API_KEY": "test-dummy-key"}, clear=False),
        ):
            res = api_main.analyze_location(
                place="Hyderabad",
                crop="rice",
                sowing_date="2027-06-15",
                acreage=2.0,
                water_source="Borewell",
            )
        self.assertEqual(res["project"], "SeasonShield")
        self.assertEqual(res["risk_alerts"]["crop"], "Rice")
        self.assertEqual(res["risk_alerts"]["alerts"][0]["ai_explanation"], "Mocked grounded explanation.")
        self.assertEqual(mock_explain.call_count, 1)
        self.assertEqual(res["farming_recommendations"]["recommendation_count"], 1)


if __name__ == "__main__":
    unittest.main()
