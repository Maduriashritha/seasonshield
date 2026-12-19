"""Milestone 2 acceptance tests (isolated under backend/tests/test_v2/)."""

from __future__ import annotations

import hashlib
import secrets
import sys
from datetime import date, timedelta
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
def m2_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "test_m2.db"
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


def _create_user_and_farm(client: TestClient, email: str, district: str = "ADILABAD", crop: str = "rice", sowing: str = "2025-06-20", water: str = "Borewell", cat: str = "RURAL"):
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
            "name": f"{district} Plot",
            "village_lgd_code": v["lgd_code"],
            "village_object_id": v["object_id"],
            "latitude": v["lat"],
            "longitude": v["lon"],
            "acreage": 3.0,
            "crop": crop,
            "variety": "BPT 5204" if crop == "rice" else None,
            "sowing_date": sowing,
            "water_source": water,
        },
        headers=headers,
    )
    assert farm_resp.status_code == 201, farm_resp.text
    return headers, farm_resp.json()


def test_alembic_0002_round_trip_preserves_m1_data(tmp_path: Path):
    db_file = tmp_path / "m2_rt.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    cfg = _make_cfg(db_url)

    # Start at M1 revision 0001 and insert a user row.
    command.upgrade(cfg, "0001_milestone1_foundation")
    eng = sqlalchemy.create_engine(db_url)
    with eng.begin() as conn:
        conn.execute(
            sqlalchemy.text(
                "INSERT INTO users (id, email, display_name, password_hash, preferred_lang, is_active, created_at) "
                "VALUES ('u1', 'keep@example.com', 'Keep Me', 'hash', 'en', 1, '2026-12-19 00:00:00')"
            )
        )
    eng.dispose()

    # Upgrade to 0002 -> downgrade to 0001 -> re-upgrade to 0002
    command.upgrade(cfg, "head")
    eng = sqlalchemy.create_engine(db_url)
    tables_0002 = set(sqlalchemy.inspect(eng).get_table_names())
    assert {
        "users",
        "villages_lgd",
        "farms",
        "assessment_snapshots",
        "plan_versions",
        "plan_tasks",
        "plan_task_events",
    }.issubset(tables_0002)
    eng.dispose()

    command.downgrade(cfg, "0001_milestone1_foundation")
    eng = sqlalchemy.create_engine(db_url)
    tables_0001 = set(sqlalchemy.inspect(eng).get_table_names())
    assert not ({"plan_versions", "plan_tasks", "plan_task_events", "assessment_snapshots"} & tables_0001)
    with eng.connect() as conn:
        email = conn.execute(sqlalchemy.text("SELECT email FROM users WHERE id='u1'")).scalar_one()
    assert email == "keep@example.com"
    eng.dispose()

    command.upgrade(cfg, "head")
    eng = sqlalchemy.create_engine(db_url)
    with eng.connect() as conn:
        email_after = conn.execute(sqlalchemy.text("SELECT email FROM users WHERE id='u1'")).scalar_one()
    assert email_after == "keep@example.com"
    eng.dispose()


def test_monsoon_onset_backtest_and_synthetic_edge_cases():
    from v2.monsoon_onset import _classify_onset, analyze_monsoon_onset, detect_onset_for_series

    # Real 2010-2025 backtest across contrasting years with target excluded from baseline
    for yr in (2014, 2019, 2022, 2025):
        res = analyze_monsoon_onset(
            latitude=19.6641,
            longitude=78.5320,
            year=yr,
            baseline_start=2010,
            baseline_end=2025,
            exclude_target_from_baseline=True,
        )
        assert res["method"] == "RAINFALL_HEURISTIC_NOT_OFFICIAL_IMD"
        assert res["excluded_target_year"] == yr
        assert res["baseline_years_count"] <= 15
        assert res["spatial_provenance"]["field_level_calibrated"] is False
        assert res["status"] in {"EARLY", "NORMAL", "MODERATELY_DELAYED", "SEVERELY_DELAYED", "NOT_YET_DETECTED"}

    # Synthetic false onset followed by 10 dry days, then genuine sustained onset
    precip: dict[date, float] = {}
    d0 = date(2025, 6, 1)
    for i in range(92):
        precip[d0 + timedelta(days=i)] = 0.0
    # False trigger on June 3-5
    precip[date(2025, 6, 3)] = 15.0
    precip[date(2025, 6, 4)] = 20.0
    # 10 dry days follow (June 5-14)
    # Genuine sustained trigger on June 18-20 followed by intermittent rain
    precip[date(2025, 6, 18)] = 18.0
    precip[date(2025, 6, 19)] = 16.0
    precip[date(2025, 6, 22)] = 8.0
    precip[date(2025, 6, 26)] = 12.0

    syn = detect_onset_for_series(precip, 2025)
    assert syn["is_false_onset"] is True
    assert syn["first_trigger_date"] == "2025-06-04"
    assert syn["sustained_onset_date"] == "2025-06-19"

    # Missing/NaN days must NOT be coerced to zero (break dry-spell streak & skip trigger)
    gap_precip = {d0 + timedelta(days=i): 0.0 for i in range(92)}
    gap_precip[date(2025, 6, 3)] = 15.0
    gap_precip[date(2025, 6, 4)] = float("nan")  # Missing inside trigger window!
    gap_precip[date(2025, 6, 5)] = 20.0
    gap_res = detect_onset_for_series(gap_precip, 2025)
    assert gap_res["first_trigger_date"] is None
    assert gap_res["missing_days"] == 1

    # as_of_date-aware classification for NOT_YET_DETECTED vs MODERATELY/SEVERELY_DELAYED
    median_doy = date(2025, 6, 12).timetuple().tm_yday
    no_onset = {"sustained_onset_date": None}
    assert _classify_onset(2025, no_onset, median_doy, date(2025, 6, 15))[0] == "NOT_YET_DETECTED"
    assert _classify_onset(2025, no_onset, median_doy, date(2025, 6, 22))[0] == "MODERATELY_DELAYED"
    assert _classify_onset(2025, no_onset, median_doy, date(2025, 6, 30))[0] == "SEVERELY_DELAYED"


def test_season_planner_missing_data_and_soil_neutrality():
    from v2.monsoon_onset import load_nasa_power_dataset
    from v2.season_planner import _evaluate_stage_window, build_season_plan

    # Missing values (< 7 valid days) exclude window rather than treating NaN as 0
    dates = [date(2025, 7, 1) + timedelta(days=i) for i in range(11)]
    rain = np.array([np.nan] * 6 + [0.0] * 5, dtype=float)
    tmax = np.array([32.0] * 11, dtype=float)
    assert _evaluate_stage_window(rain, tmax, dates) is None

    # All 5 crops succeed using exact comparable-year intersection
    df = load_nasa_power_dataset()
    for crop in ("Rice", "Cotton", "Maize", "Groundnut", "Red gram"):
        plan = build_season_plan(
            latitude=17.385,
            longitude=78.4867,
            crop=crop,
            sowing_date=date(2025, 6, 20),
            soil_status="UNKNOWN_URBAN_MASKED",
            soil_profile=None,
            df=df,
        )
        assert plan["soil_drainage"]["waterlog_modifier"] == 1.0
        assert plan["soil_drainage"]["dry_spell_modifier"] == 1.0
        assert plan["comparable_years_count"] >= 14
        counts = {c["comparable_years_count"] for c in plan["sowing_comparison"]}
        assert len(counts) == 1  # Strictly identical comparable years across candidates!

    # Feb 29 rejected explicitly
    with pytest.raises(ValueError, match="Feb 29"):
        build_season_plan(
            latitude=17.385,
            longitude=78.4867,
            crop="Rice",
            sowing_date=date(2024, 2, 29),
            soil_status="UNAVAILABLE_NOT_SAMPLED",
            df=df,
        )


def test_immutable_plan_versioning_dry_run_and_task_events(m2_env):
    client, db_url = m2_env
    headers_a, farm_a = _create_user_and_farm(client, "plan.a@example.com")
    headers_b, _farm_b = _create_user_and_farm(client, "plan.b@example.com")
    fid = farm_a["id"]

    # No plan exists yet -> 404
    assert client.get(f"/api/v2/farms/{fid}/season-plan", headers=headers_a).status_code == 404

    # dry_run=True MUST write ZERO DB rows
    dr = client.post(
        f"/api/v2/farms/{fid}/season-plan/reassess",
        json={"as_of_date": "2025-07-01", "dry_run": True},
        headers=headers_a,
    )
    assert dr.status_code == 200, dr.text
    assert dr.json()["dry_run"] is True
    assert dr.json()["changed"] is True
    eng = sqlalchemy.create_engine(db_url)
    with eng.connect() as conn:
        assert conn.execute(sqlalchemy.text("SELECT COUNT(*) FROM plan_versions")).scalar_one() == 0
        assert conn.execute(sqlalchemy.text("SELECT COUNT(*) FROM assessment_snapshots")).scalar_one() == 0
        assert conn.execute(sqlalchemy.text("SELECT COUNT(*) FROM plan_tasks")).scalar_one() == 0
    eng.dispose()

    # First real reassess -> v1
    r1 = client.post(
        f"/api/v2/farms/{fid}/season-plan/reassess",
        json={"as_of_date": "2025-06-10"},
        headers=headers_a,
    )
    assert r1.status_code == 200, r1.text
    assert r1.json()["changed"] is True
    assert r1.json()["new_version_num"] == 1
    task_id = r1.json()["tasks"][0]["task_id"]
    orig_status = r1.json()["tasks"][0]["initial_status"]

    # Repeat identical reassess -> changed=False, NO duplicate v2
    r_dup = client.post(
        f"/api/v2/farms/{fid}/season-plan/reassess",
        json={"as_of_date": "2025-06-10"},
        headers=headers_a,
    )
    assert r_dup.status_code == 200
    assert r_dup.json()["changed"] is False
    assert r_dup.json()["new_version_num"] is None

    # Update task status -> append-only plan_task_events; plan_tasks.initial_status UNCHANGED
    patch_resp = client.patch(
        f"/api/v2/farms/{fid}/season-plan/tasks/{task_id}",
        json={"status": "completed", "note": "Completed early after rain"},
        headers=headers_a,
    )
    assert patch_resp.status_code == 200, patch_resp.text
    assert patch_resp.json()["current_status"] == "completed"
    assert patch_resp.json()["immutable_task_preserved"] is True

    eng = sqlalchemy.create_engine(db_url)
    with eng.connect() as conn:
        db_init_status = conn.execute(
            sqlalchemy.text("SELECT initial_status FROM plan_tasks WHERE id = :tid"),
            {"tid": task_id},
        ).scalar_one()
        ev_count = conn.execute(
            sqlalchemy.text("SELECT COUNT(*) FROM plan_task_events WHERE task_id = :tid"),
            {"tid": task_id},
        ).scalar_one()
    eng.dispose()
    assert db_init_status == orig_status
    assert ev_count == 1

    # Verify read derives current_status='completed' from event log
    cur = client.get(f"/api/v2/farms/{fid}/season-plan", headers=headers_a).json()
    matched = next(t for t in cur["tasks"] if t["task_id"] == task_id)
    assert matched["initial_status"] == orig_status
    assert matched["current_status"] == "completed"

    # Second real reassessment with different as_of_date -> v2 preserving v1!
    r2 = client.post(
        f"/api/v2/farms/{fid}/season-plan/reassess",
        json={"as_of_date": "2025-08-31", "reason": "Late-season review"},
        headers=headers_a,
    )
    assert r2.status_code == 200
    assert r2.json()["changed"] is True
    assert r2.json()["new_version_num"] == 2
    assert len(r2.json()["change_reasons"]) >= 1

    hist = client.get(f"/api/v2/farms/{fid}/season-plan/history", headers=headers_a).json()
    assert hist["total"] == 2
    assert [v["version_num"] for v in hist["versions"]] == [2, 1]
    assert hist["versions"][0]["parent_version_id"] == hist["versions"][1]["plan_version_id"]

    # Historical v1 still readable unchanged
    v1_read = client.get(f"/api/v2/farms/{fid}/season-plan?version=1", headers=headers_a)
    assert v1_read.status_code == 200
    assert v1_read.json()["version_num"] == 1

    # IDOR & Auth checks
    assert client.get(f"/api/v2/farms/{fid}/season-plan").status_code == 401
    assert client.get(f"/api/v2/farms/{fid}/season-plan", headers=headers_b).status_code == 403
    assert client.get(f"/api/v2/farms/{fid}/season-plan/history", headers=headers_b).status_code == 403
    assert (
        client.post(f"/api/v2/farms/{fid}/season-plan/reassess", json={}, headers=headers_b).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v2/farms/{fid}/season-plan/tasks/{task_id}",
            json={"status": "skipped"},
            headers=headers_b,
        ).status_code
        == 403
    )


def test_decision_optimizer_determinism_sensitivity_and_honesty(m2_env):
    client, _db_url = m2_env
    headers_a, farm_a = _create_user_and_farm(client, "opt.a@example.com")
    headers_b, _ = _create_user_and_farm(client, "opt.b@example.com")
    fid = farm_a["id"]

    # Auth & IDOR
    assert client.post(f"/api/v2/farms/{fid}/optimize", json={}).status_code == 401
    assert client.post(f"/api/v2/farms/{fid}/optimize", json={}, headers=headers_b).status_code == 403

    # Invalid weight preset -> 400
    assert (
        client.post(
            f"/api/v2/farms/{fid}/optimize",
            json={"weight_preset": "magic_weights"},
            headers=headers_a,
        ).status_code
        == 400
    )

    r1 = client.post(f"/api/v2/farms/{fid}/optimize", json={"as_of_date": "2025-07-15"}, headers=headers_a)
    r2 = client.post(f"/api/v2/farms/{fid}/optimize", json={"as_of_date": "2025-07-15"}, headers=headers_a)
    assert r1.status_code == 200, r1.text
    b1, b2 = r1.json(), r2.json()
    assert b1 == b2  # Strictly deterministic!
    assert b1["score_type"] == "RULE_BASED_DECISION_SUPPORT_SCORE_NOT_PROBABILITY"
    assert b1["yield_impact_estimated"] is False
    assert b1["monetary_gain_estimated"] is False
    assert b1["wet_model_low_resolution"] is True
    assert abs(sum(b1["active_weights"].values()) - 1.0) < 1e-9
    assert b1["spatial_provenance"]["field_level_calibrated"] is False
    assert set(b1["weight_sensitivity"]["top_action_by_preset"].keys()) == {
        "balanced",
        "drought_focused",
        "waterlog_focused",
        "heat_focused",
    }
    first_opt = b1["ranked_options"][0]
    assert first_opt["rank"] == 1
    assert first_opt["benefits"] and first_opt["risks"] and first_opt["assumptions"] and first_opt["limitations"]


def test_v1_and_m1_contracts_and_model_hashes_preserved(m2_env):
    client, _db_url = m2_env
    oas = client.get("/openapi.json").json()
    assert oas["info"]["version"] == "1.4.0"
    assert set(oas["paths"].keys()) == EXPECTED_V1_PATHS

    for path, expected in EXPECTED_MODEL_HASHES.items():
        assert hashlib.sha256(path.read_bytes()).hexdigest() == expected
