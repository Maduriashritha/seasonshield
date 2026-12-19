"""Milestone 3 acceptance tests (isolated under backend/tests/test_v2/)."""

from __future__ import annotations

import hashlib
import math
import secrets
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pytest

sqlalchemy = pytest.importorskip("sqlalchemy")
alembic = pytest.importorskip("alembic")
jwt = pytest.importorskip("jwt")

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

ALEMBIC_INI = BACKEND_DIR / "v2" / "migrations" / "alembic.ini"

EXPECTED_MODEL_HASHES = {
    BACKEND_DIR / "models" / "ml" / "dry_spell_14d_model.joblib": (
        "9e5523beea862739bb6a863a30adeca1dea530bfd29c057b27362f7d0346888a"
    ),
    BACKEND_DIR / "models" / "ml" / "excess_rain_14d_model.joblib": (
        "8db664139c74d62614dbb240e809ed8e2cc135b49f1937debabe183b6ca6fa53"
    ),
    BACKEND_DIR / "models" / "ml" / "backups" / "p2_baseline" / "dry_spell_14d_model.joblib": (
        "4a91636dbf29b944b6ac0c73ddcad2f5c3112ee3dcbfce92807a50418677c912"
    ),
}

EXPECTED_V1_PATHS = {
    "/",
    "/health",
    "/districts",
    "/villages",
    "/crop-varieties",
    "/location",
    "/weather",
    "/weather/historical",
    "/weather/forecast",
    "/dry-spells",
    "/crop-stages",
    "/risk",
    "/alerts",
    "/recommendations",
    "/analyze",
    "/ml/models",
    "/ml/predict-risk",
    "/hybrid-risk",
}


def _make_cfg(db_url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


@pytest.fixture()
def m3_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "test_m3.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("V2_DATABASE_URL", db_url)
    monkeypatch.setenv("JWT_SECRET", secrets.token_urlsafe(48))

    from v2.db.session import get_session_factory, reset_engine_cache
    from v2.etl.load_villages_lgd import load_villages_into_db

    reset_engine_cache()
    command.upgrade(_make_cfg(db_url), "head")

    with get_session_factory()() as session:
        load_villages_into_db(session)

    import app_v2

    client = TestClient(app_v2.app)
    yield client, db_url
    reset_engine_cache()


def _create_user_and_farm(
    client: TestClient,
    email: str,
    district: str = "ADILABAD",
    crop: str = "rice",
    sowing: str = "2025-06-20",
    water: str = "Borewell",
    cat: str = "RURAL",
):
    reg = client.post(
        "/api/v2/auth/register",
        json={"email": email, "password": "StrongPass!2026", "display_name": email.split("@")[0]},
    )
    assert reg.status_code == 201, reg.text
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    v = client.get(f"/api/v2/geo/villages?district={district}&category={cat}&limit=1").json()["villages"][0]
    farm_resp = client.post(
        "/api/v2/farms",
        json={
            "name": f"{district} {crop} Plot",
            "village_lgd_code": v["lgd_code"],
            "village_object_id": v["object_id"],
            "latitude": v["lat"],
            "longitude": v["lon"],
            "acreage": 2.5,
            "crop": crop,
            "variety": "BPT 5204" if crop == "rice" else None,
            "sowing_date": sowing,
            "water_source": water,
        },
        headers=headers,
    )
    assert farm_resp.status_code == 201, farm_resp.text
    return headers, farm_resp.json()


def test_historical_analogs_all_regimes_and_stats():
    from v2.scenario_simulator import VALID_ANALOG_REGIMES, analyze_historical_analogs

    for regime in VALID_ANALOG_REGIMES:
        res = analyze_historical_analogs(19.6641, 78.5320, analog_regime=regime)
        assert res["data_type"] == "HISTORICAL_ANALOG_SIMULATION_2010_2025"
        assert res["analog_regime"] == regime
        assert res["total_years_evaluated"] == 16
        assert res["matched_years_count"] == len(res["matched_years"]) == len(res["seasons"])
        assert res["matched_years"] == sorted(res["matched_years"])
        for _k, stats in res["distribution_summary"].items():
            if stats is not None:
                assert stats["min"] <= stats["p25"] <= stats["median"] <= stats["p75"] <= stats["max"]

    with pytest.raises(ValueError, match="analog_regime"):
        analyze_historical_analogs(19.6641, 78.5320, analog_regime="monsoon_magic")
    with pytest.raises(ValueError, match="baseline_start"):
        analyze_historical_analogs(19.6641, 78.5320, baseline_start=2024, baseline_end=2015)


def test_perturbation_preserves_nan_never_coerces_zero():
    from v2.scenario_simulator import apply_perturbation_to_series

    precip = {
        date(2025, 6, 1) + __import__("datetime").timedelta(days=i): (
            float("nan") if i % 10 == 0 else 5.0
        )
        for i in range(180)
    }
    tmax = {
        date(2025, 6, 1) + __import__("datetime").timedelta(days=i): (
            float("nan") if i % 12 == 0 else 33.0
        )
        for i in range(180)
    }

    pert = {
        "rainfall_scale_pct": 135.0,
        "onset_delay_days": 0,
        "heat_delta_c": 2.0,
        "dry_spell_injection_days": 14,
        "dry_spell_target_das": 75,
        "heavy_rain_spike_mm": 80.0,
        "heavy_rain_spike_days": 2,
        "heavy_rain_target_das": 75,
    }
    p_out, t_out = apply_perturbation_to_series(precip, tmax, 2025, (6, 20), "Rice", pert)

    for d, r_orig in precip.items():
        if not math.isfinite(r_orig):
            assert not math.isfinite(p_out[d]), f"NaN precip at {d} was overwritten with {p_out[d]}"
    for d, t_orig in tmax.items():
        if not math.isfinite(t_orig):
            assert not math.isfinite(t_out[d]), f"NaN tmax at {d} was overwritten with {t_out[d]}"


def test_scenario_presets_determinism_and_cotton_variety_honesty(m3_env):
    client, _db_url = m3_env
    headers_a, rice_farm = _create_user_and_farm(client, "sim.rice@example.com", crop="rice")
    headers_c, cotton_farm = _create_user_and_farm(client, "sim.cotton@example.com", crop="cotton")
    rfid = rice_farm["id"]
    cfid = cotton_farm["id"]

    # Auth & IDOR guards
    assert client.get(f"/api/v2/farms/{rfid}/scenarios/analogs").status_code == 401
    assert client.post(f"/api/v2/farms/{rfid}/scenarios/simulate", json={}).status_code == 401
    assert client.get(f"/api/v2/farms/{rfid}/scenarios/analogs", headers=headers_c).status_code == 403
    assert client.post(f"/api/v2/farms/{rfid}/scenarios/simulate", json={}, headers=headers_c).status_code == 403

    # Analogs endpoint
    an = client.get(f"/api/v2/farms/{rfid}/scenarios/analogs?analog_regime=dry_years", headers=headers_a)
    assert an.status_code == 200, an.text
    an_body = an.json()
    assert an_body["spatial_provenance"]["field_level_calibrated"] is False
    assert an_body["data_type"] == "HISTORICAL_ANALOG_SIMULATION_2010_2025"

    # Normal baseline + Determinism check
    req_norm = {
        "scenario_preset": "normal_monsoon",
        "candidate_sowing_dates": ["2025-06-10", "2025-06-20", "2025-07-05"],
        "compare_varieties": True,
        "seed": 42,
        "dry_run": True,
    }
    r1 = client.post(f"/api/v2/farms/{rfid}/scenarios/simulate", json=req_norm, headers=headers_a)
    r2 = client.post(f"/api/v2/farms/{rfid}/scenarios/simulate", json=req_norm, headers=headers_a)
    assert r1.status_code == 200, r1.text
    b1, b2 = r1.json(), r2.json()
    assert b1 == b2
    assert b1["data_type"] == "HISTORICAL_ANALOG_SIMULATION_2010_2025"
    assert b1["is_forecast"] is False
    assert b1["is_physical_climate_model"] is False
    assert b1["yield_impact_estimated"] is False
    assert b1["monetary_gain_estimated"] is False
    assert b1["spatial_provenance"]["field_level_calibrated"] is False

    # Strictly identical comparable years across all sowing & variety comparisons
    comp_n = b1["comparable_years_count"]
    assert comp_n >= 10
    assert {c["comparable_years_count"] for c in b1["comparisons"]["sowing_dates"]} == {comp_n}
    assert {c["comparable_years_count"] for c in b1["comparisons"]["varieties"]} == {comp_n}

    # Dry-spell stress increases or maintains dry-spell frequency vs baseline
    r_dry = client.post(
        f"/api/v2/farms/{rfid}/scenarios/simulate",
        json={"scenario_preset": "dry_spell_stress"},
        headers=headers_a,
    )
    assert r_dry.status_code == 200, r_dry.text
    dry_b = r_dry.json()
    assert dry_b["data_type"] == "PERTURBED_WHAT_IF_SCENARIO_NOT_FORECAST"
    assert dry_b["delta_scenario_vs_baseline"]["delta_dry_spell_freq"] >= 0.0

    # Excess rainfall stress increases or maintains excess-rain frequency vs baseline
    r_wet = client.post(
        f"/api/v2/farms/{rfid}/scenarios/simulate",
        json={"scenario_preset": "excess_rainfall_stress"},
        headers=headers_a,
    )
    assert r_wet.status_code == 200, r_wet.text
    assert r_wet.json()["delta_scenario_vs_baseline"]["delta_excess_rain_freq"] >= 0.0

    # Delayed monsoon preset
    r_del = client.post(
        f"/api/v2/farms/{rfid}/scenarios/simulate",
        json={"scenario_preset": "delayed_monsoon"},
        headers=headers_a,
    )
    assert r_del.status_code == 200, r_del.text
    assert r_del.json()["perturbation_spec"]["onset_delay_days"] == 14

    # Irrigation buffer invariants
    for irr in dry_b["comparisons"]["irrigation_strategies"]:
        assert irr["dry_spell_stage_events_with_buffer"] <= irr["total_dry_spell_stage_events"]
        assert "UNVERIFIED" in irr["capacity_status"] or irr["strategy"] == "rainfed_only"

    # Cotton variety duration honesty: MUST NOT fabricate durations
    r_cot = client.post(
        f"/api/v2/farms/{cfid}/scenarios/simulate",
        json={"scenario_preset": "normal_monsoon", "compare_varieties": True},
        headers=headers_c,
    )
    assert r_cot.status_code == 200, r_cot.text
    cot_vars = r_cot.json()["comparisons"]["varieties"]
    assert len(cot_vars) > 0
    for cv in cot_vars:
        assert cv["variety_duration_available"] is False
        assert cv["duration_days_min"] is None
        assert cv["duration_scaling_assumption"] == "DURATION_UNVERIFIED_DEFAULT_STAGE_PROFILE_USED"


def test_custom_perturbation_validation_bounds(m3_env):
    client, _db_url = m3_env
    headers_a, farm_a = _create_user_and_farm(client, "sim.bounds@example.com")
    fid = farm_a["id"]

    # Missing custom_perturbation -> 422
    assert (
        client.post(
            f"/api/v2/farms/{fid}/scenarios/simulate",
            json={"scenario_preset": "custom"},
            headers=headers_a,
        ).status_code
        == 422
    )
    # Out-of-bounds rainfall_scale_pct / heat_delta_c / onset_delay_days -> 422
    bad_payloads = [
        {"rainfall_scale_pct": 10.0},
        {"rainfall_scale_pct": 300.0},
        {"heat_delta_c": 15.0},
        {"onset_delay_days": 90},
        {"dry_spell_injection_days": 40},
        {"heavy_rain_spike_mm": 500.0},
    ]
    for bad in bad_payloads:
        resp = client.post(
            f"/api/v2/farms/{fid}/scenarios/simulate",
            json={"scenario_preset": "custom", "custom_perturbation": bad},
            headers=headers_a,
        )
        assert resp.status_code == 422, f"Expected 422 for {bad}, got {resp.status_code}"

    # Valid custom perturbation -> 200
    ok = client.post(
        f"/api/v2/farms/{fid}/scenarios/simulate",
        json={
            "scenario_preset": "custom",
            "custom_perturbation": {
                "rainfall_scale_pct": 85.0,
                "onset_delay_days": 7,
                "heat_delta_c": 1.0,
                "dry_spell_injection_days": 7,
            },
        },
        headers=headers_a,
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["data_type"] == "PERTURBED_WHAT_IF_SCENARIO_NOT_FORECAST"


def test_cost_benefit_arithmetic_sensitivity_and_guards(m3_env):
    client, _db_url = m3_env
    headers_a, farm_a = _create_user_and_farm(client, "cb.a@example.com")
    headers_b, _ = _create_user_and_farm(client, "cb.b@example.com")
    fid = farm_a["id"]

    payload = {
        "acreage": 2.0,
        "inputs_inr_per_acre": {
            "seed": 1000,
            "fertilizer": 3000,
            "pesticide": 1000,
            "labor": 4000,
            "land_prep": 2000,
            "other": 0,
        },
        "irrigation_cost_per_event_inr": 500,
        "planned_irrigation_events": 2,
        "price_per_quintal_inr": 2400,
        "price_source": "user_entered",
        "yield_range_qtl_per_acre": {"low": 10, "base": 15, "high": 20},
        "mitigation_actions_inr": [{"name": "Mulching", "extra_cost_per_acre": 600}],
    }

    # Auth & IDOR
    assert client.post(f"/api/v2/farms/{fid}/cost-benefit", json=payload).status_code == 401
    assert client.post(f"/api/v2/farms/{fid}/cost-benefit", json=payload, headers=headers_b).status_code == 403

    resp = client.post(f"/api/v2/farms/{fid}/cost-benefit", json=payload, headers=headers_a)
    assert resp.status_code == 200, resp.text
    b = resp.json()
    assert b["data_type"] == "USER_CONFIGURED_COST_BENEFIT_ESTIMATE"
    assert b["yield_forecasted"] is False
    assert b["price_forecasted"] is False
    assert b["guaranteed_return"] is False
    assert b["spatial_provenance"]["field_level_calibrated"] is False

    # Hand-verified math:
    # base inputs = 11000, irrigation = 2 * 500 = 1000, mitigation = 600 -> total/acre = 12600
    assert b["total_cost_per_acre_inr"] == 12600.0
    assert b["total_cost_farm_inr"] == 25200.0
    assert b["gross_revenue_range_per_acre_inr"] == {"low": 24000.0, "base": 36000.0, "high": 48000.0}
    assert b["net_margin_range_per_acre_inr"] == {"low": 11400.0, "base": 23400.0, "high": 35400.0}
    assert b["breakeven_yield_qtl_per_acre"] == 5.25
    assert b["breakeven_price_per_quintal_inr"] == 840.0
    assert [r["price_change_pct"] for r in b["price_sensitivity_matrix"]] == [-20, -10, 0, 10, 20]
    assert [r["events_per_season"] for r in b["irrigation_cost_comparison"]] == [0, 1, 2, 4]
    # +20% price check: 2880 * 15 - 12600 = 30600
    p20 = next(r for r in b["price_sensitivity_matrix"] if r["price_change_pct"] == 20)
    assert p20["price_per_quintal_inr"] == 2880.0
    assert p20["base_net_margin_per_acre_inr"] == 30600.0

    # Zero base yield -> breakeven_price is null (no ZeroDivisionError)
    z_payload = dict(payload, yield_range_qtl_per_acre={"low": 0, "base": 0, "high": 5})
    z_resp = client.post(f"/api/v2/farms/{fid}/cost-benefit", json=z_payload, headers=headers_a)
    assert z_resp.status_code == 200
    assert z_resp.json()["breakeven_price_per_quintal_inr"] is None

    # Invalid yield order (low > base) & negative cost -> 422
    assert (
        client.post(
            f"/api/v2/farms/{fid}/cost-benefit",
            json=dict(payload, yield_range_qtl_per_acre={"low": 20, "base": 10, "high": 25}),
            headers=headers_a,
        ).status_code
        == 422
    )
    bad_inputs = dict(payload["inputs_inr_per_acre"], seed=-500)
    assert (
        client.post(
            f"/api/v2/farms/{fid}/cost-benefit",
            json=dict(payload, inputs_inr_per_acre=bad_inputs),
            headers=headers_a,
        ).status_code
        == 422
    )


def test_market_snapshot_metadata_and_frozen_contracts(m3_env):
    client, _db_url = m3_env

    ms = client.get("/api/v2/economics/market-snapshot-info?commodity=Cotton")
    assert ms.status_code == 200, ms.text
    mb = ms.json()
    assert mb["available"] is True
    assert mb["stale_single_day_snapshot"] is True
    assert mb["suitable_for_harvest_price_forecast"] is False
    assert "18/12/2026" in mb["arrival_dates"]
    assert mb["row_count"] > 0

    # Frozen v1.4.0 contract & protected model hashes untouched
    oas = client.get("/openapi.json").json()
    assert oas["info"]["version"] == "1.4.0"
    assert set(oas["paths"].keys()) == EXPECTED_V1_PATHS

    for path, expected in EXPECTED_MODEL_HASHES.items():
        assert hashlib.sha256(path.read_bytes()).hexdigest() == expected
