"""Milestone 4 comprehensive acceptance tests (isolated under backend/tests/test_v2/)."""

from __future__ import annotations

import hashlib
import secrets
import sys
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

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
def m4_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "test_m4.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    admin_key = secrets.token_urlsafe(36)
    monkeypatch.setenv("V2_DATABASE_URL", db_url)
    monkeypatch.setenv("JWT_SECRET", secrets.token_urlsafe(48))
    monkeypatch.setenv("V2_ADMIN_API_KEY", admin_key)

    from v2.db.session import get_session_factory, reset_engine_cache
    from v2.etl.load_villages_lgd import load_villages_into_db

    reset_engine_cache()
    command.upgrade(_make_cfg(db_url), "head")

    with get_session_factory()() as session:
        load_villages_into_db(session)

    import app_v2

    client = TestClient(app_v2.app)
    yield client, db_url, get_session_factory(), admin_key
    reset_engine_cache()


def _create_user_and_farm(
    client: TestClient,
    email: str,
    district: str = "ADILABAD",
    crop: str = "rice",
    sowing: str = "2025-06-20",
    village_idx: int = 0,
):
    reg = client.post(
        "/api/v2/auth/register",
        json={"email": email, "password": "StrongPass!2026", "display_name": email.split("@")[0]},
    )
    assert reg.status_code == 201, reg.text
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    v = client.get(f"/api/v2/geo/villages?district={district}&limit=10").json()["villages"][village_idx]
    farm_resp = client.post(
        "/api/v2/farms",
        json={
            "name": f"{district} {crop} {village_idx}",
            "village_lgd_code": v["lgd_code"],
            "village_object_id": v["object_id"],
            "latitude": v["lat"],
            "longitude": v["lon"],
            "acreage": 2.5,
            "crop": crop,
            "sowing_date": sowing,
            "water_source": "Borewell",
        },
        headers=headers,
    )
    assert farm_resp.status_code == 201, farm_resp.text
    return headers, farm_resp.json(), reg.json()["user"]["id"]


def test_alembic_0003_round_trip_preserves_m1_m2_data(tmp_path: Path):
    db_file = tmp_path / "m4_rt.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    cfg = _make_cfg(db_url)

    command.upgrade(cfg, "0002_milestone2_planning")
    eng = sqlalchemy.create_engine(db_url)
    with eng.begin() as conn:
        conn.execute(
            sqlalchemy.text(
                "INSERT INTO users (id, email, display_name, password_hash, preferred_lang, is_active, created_at) "
                "VALUES ('u1', 'keepm4@example.com', 'Keep', 'h', 'en', 1, '2026-12-19 00:00:00')"
            )
        )
    eng.dispose()

    command.upgrade(cfg, "head")
    eng = sqlalchemy.create_engine(db_url)
    tables = set(sqlalchemy.inspect(eng).get_table_names())
    assert {
        "job_locks",
        "job_runs",
        "job_farm_attempts",
        "alerts",
        "notifications",
        "notification_preferences",
    }.issubset(tables)
    eng.dispose()

    command.downgrade(cfg, "0002_milestone2_planning")
    eng = sqlalchemy.create_engine(db_url)
    tables_down = set(sqlalchemy.inspect(eng).get_table_names())
    assert not (
        {"job_locks", "job_runs", "job_farm_attempts", "alerts", "notifications", "notification_preferences"}
        & tables_down
    )
    with eng.connect() as conn:
        assert conn.execute(sqlalchemy.text("SELECT email FROM users WHERE id='u1'")).scalar_one() == "keepm4@example.com"
    eng.dispose()

    command.upgrade(cfg, "head")


def test_lease_locking_concurrency_expiry_renewal_and_safe_release(m4_env):
    _client, _url, sf, _ak = m4_env
    from v2.reassessment_runner import acquire_lease, release_lease, renew_lease

    t0 = datetime(2026, 12, 19, 6, 0, tzinfo=timezone.utc)

    # Concurrent threads racing to acquire the same lock -> exactly 1 wins!
    winners: list[str] = []
    lock = threading.Lock()

    def _try(owner: str):
        with sf() as db:
            if acquire_lease(db, "race_lock", owner, lease_seconds=60, now_utc=t0):
                with lock:
                    winners.append(owner)

    threads = [threading.Thread(target=_try, args=(f"owner-{i}",)) for i in range(4)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert len(winners) == 1
    holder = winners[0]

    # Wrong owner CANNOT release or renew holder's lock
    with sf() as db:
        assert release_lease(db, "race_lock", "impostor") is False
        assert renew_lease(db, "race_lock", "impostor", 60, now_utc=t0 + timedelta(seconds=10)) is False
        assert renew_lease(db, "race_lock", holder, 60, now_utc=t0 + timedelta(seconds=10)) is True

    # Expired lease CAN be reclaimed by new owner (crash recovery)
    with sf() as db:
        assert acquire_lease(db, "race_lock", "recovered", 60, now_utc=t0 + timedelta(seconds=120)) is True
        # Original stale holder fails fencing check & cannot delete recovered lock
        assert renew_lease(db, "race_lock", holder, 60, now_utc=t0 + timedelta(seconds=125)) is False
        assert release_lease(db, "race_lock", holder) is False
        assert release_lease(db, "race_lock", "recovered") is True


def test_dual_layer_caching_isolation_retries_and_resume(m4_env):
    client, _url, sf, _ak = m4_env
    _ha, farm1, _ua = _create_user_and_farm(client, "g1@example.com", district="ADILABAD", crop="rice", village_idx=0)
    _hb, farm2, _ub = _create_user_and_farm(client, "g2@example.com", district="ADILABAD", crop="cotton", village_idx=1)
    _hc, farm3, _uc = _create_user_and_farm(client, "g3@example.com", district="WARANGAL", crop="maize", village_idx=0)

    from v2.reassessment_runner import run_reassessment_job

    fc_calls: list[tuple[float, float]] = []
    ml_calls: list[tuple[float, float]] = []
    on_calls: list[tuple[float, float]] = []

    def spy_fc(lat: float, lon: float):
        fc_calls.append((lat, lon))
        if len(fc_calls) == 1:
            raise TimeoutError("transient timeout")
        return {"available": True, "max_daily_precip_mm": 75.0, "total_precip_mm": 110.0, "max_tmax_c": 32.0, "days_count": 7}

    def spy_ml(lat: float, lon: float, _aod: date):
        ml_calls.append((lat, lon))
        return {
            "dry_spell_14d": {"available": True, "model_version": "v3.0.0", "probability": 0.42, "risk_band": "MODERATE"},
            "excess_rain_14d": {"available": True, "model_version": "v2.0.0", "probability": 0.65, "risk_band": "HIGH"},
        }

    def spy_onset(lat: float, lon: float, _yr: int, _aod):
        on_calls.append((lat, lon))
        return {"status": "NORMAL", "delay_days": 1, "missing_days_in_window": 0, "median_onset_date": "2025-06-12"}

    # Dry-run writes 0 alerts/snapshots
    dr = run_reassessment_job(
        sf,
        as_of_date=date(2025, 7, 1),
        dry_run=True,
        include_live_forecast=True,
        include_ml_signals=True,
        forecast_fetcher=spy_fc,
        ml_fetcher=spy_ml,
        onset_fetcher=spy_onset,
        max_retries=1,
    )
    assert dr["status"] == "completed"
    assert dr["dry_run"] is True
    assert dr["farms_total"] == 3
    assert dr["reference_districts_total"] == 2  # ADILABAD + WARANGAL only!
    assert len(ml_calls) == 2
    assert len(on_calls) == 2
    # Transient timeout retried once cleanly
    assert len(fc_calls) >= dr["grid_cells_total"] + 1

    # Verify farm-specific crop isolation & ZERO rows written by dry_run
    with sf() as db:
        assert db.execute(sqlalchemy.text("SELECT COUNT(*) FROM alerts")).scalar_one() == 0
        assert db.execute(sqlalchemy.text("SELECT COUNT(*) FROM plan_versions")).scalar_one() == 0

    # Real run with permanent failure on farm3 by passing bad ml failure? Test resume via pre-seeded attempt!
    r1 = run_reassessment_job(
        sf,
        as_of_date=date(2025, 7, 1),
        include_live_forecast=True,
        include_ml_signals=True,
        forecast_fetcher=lambda _la, _lo: {"available": True, "max_daily_precip_mm": 70.0, "total_precip_mm": 90.0, "max_tmax_c": 31.0, "days_count": 7},
        ml_fetcher=spy_ml,
        onset_fetcher=spy_onset,
        max_retries=0,
    )
    assert r1["status"] == "completed"
    assert r1["alerts_emitted"] > 0

    # Verify excess_rain_14d ML alert capped strictly at MODERATE despite prob=0.65
    with sf() as db:
        wet_sevs = [
            row[0]
            for row in db.execute(
                sqlalchemy.text("SELECT severity FROM alerts WHERE hazard_type='EXCESS_RAIN_ML_14D'")
            ).all()
        ]
    assert wet_sevs and all(s == "MODERATE" for s in wet_sevs)

    # Simulate partial failure on parent run by flipping farm3 attempt to 'failed'
    with sf() as db:
        db.execute(
            sqlalchemy.text(
                "UPDATE job_farm_attempts SET status='failed' WHERE job_run_id=:rid AND farm_id=:fid"
            ),
            {"rid": r1["job_run_id"], "fid": farm3["id"]},
        )
        db.commit()

    # Resume MUST skip farm1 & farm2 and process ONLY farm3 (farms_total=1)!
    resumed = run_reassessment_job(
        sf,
        as_of_date=date(2025, 7, 1),
        include_live_forecast=True,
        include_ml_signals=True,
        resume_from_run_id=r1["job_run_id"],
        forecast_fetcher=lambda _la, _lo: {"available": True, "max_daily_precip_mm": 70.0, "total_precip_mm": 90.0, "max_tmax_c": 31.0, "days_count": 7},
        ml_fetcher=spy_ml,
        onset_fetcher=spy_onset,
        max_retries=0,
    )
    assert resumed["parent_job_run_id"] == r1["job_run_id"]
    assert resumed["farms_total"] == 1
    assert resumed["farms_succeeded"] == 1
    assert resumed["alerts_emitted"] == 0  # Dedup prevented duplicates!


def test_dedup_escalation_cooldown_resolution_recurrence_and_missing_gate(m4_env):
    client, _url, sf, _ak = m4_env
    _h, farm, _uid = _create_user_and_farm(client, "alert.life@example.com")
    from v2.reassessment_runner import run_reassessment_job

    t0 = datetime(2025, 7, 1, 6, 0, tzinfo=timezone.utc)
    def mk_ml(prob: float):
        return lambda _la, _lo, _aod: {
            "dry_spell_14d": {"available": True, "model_version": "v3.0.0", "probability": prob, "risk_band": "HIGH" if prob >= 0.55 else "MODERATE"}
        }
    ok_onset = lambda _la, _lo, _yr, _aod: {"status": "NORMAL", "delay_days": 0, "missing_days_in_window": 0}

    # 1. Missing-data gate: unavailable inputs emit 0 alerts
    r_miss = run_reassessment_job(
        sf, as_of_date=date(2025, 7, 1), include_ml_signals=True,
        ml_fetcher=lambda _la, _lo, _aod: {"dry_spell_14d": {"available": False}},
        onset_fetcher=lambda _la, _lo, _yr, _aod: {"status": "NORMAL", "missing_days_in_window": 20},
        now_provider=lambda: t0,
    )
    assert r_miss["farms_skipped_missing"] == 1
    assert r_miss["alerts_emitted"] == 0

    # 2. Emit MODERATE dry spell
    r1 = run_reassessment_job(
        sf, as_of_date=date(2025, 7, 1), include_ml_signals=True,
        ml_fetcher=mk_ml(0.42), onset_fetcher=ok_onset, now_provider=lambda: t0,
    )
    assert r1["alerts_emitted"] >= 1

    # 3. Same MODERATE inside cooldown -> suppressed!
    r2 = run_reassessment_job(
        sf, as_of_date=date(2025, 7, 1), include_ml_signals=True,
        ml_fetcher=mk_ml(0.45), onset_fetcher=ok_onset, now_provider=lambda: t0 + timedelta(hours=2),
    )
    assert r2["alerts_emitted"] == 0
    assert r2["alerts_suppressed_dedup"] >= 1

    # 4. Escalation MODERATE -> HIGH inside cooldown -> BYPASSES cooldown immediately!
    r3 = run_reassessment_job(
        sf, as_of_date=date(2025, 7, 1), include_ml_signals=True,
        ml_fetcher=mk_ml(0.65), onset_fetcher=ok_onset, now_provider=lambda: t0 + timedelta(hours=3),
    )
    assert r3["alerts_emitted"] >= 1
    with sf() as db:
        esc = db.execute(
            sqlalchemy.text("SELECT escalated_from_alert_id, what_changed FROM alerts WHERE severity='HIGH' AND hazard_type='DRY_SPELL_ML_14D'")
        ).first()
    assert esc is not None and esc[0] is not None and "Escalated from MODERATE to HIGH" in esc[1]

    # 5. Cooldown expiration allows refreshed alert when still active
    r4 = run_reassessment_job(
        sf, as_of_date=date(2025, 7, 1), include_ml_signals=True,
        ml_fetcher=mk_ml(0.66), onset_fetcher=ok_onset, now_provider=lambda: t0 + timedelta(hours=30),
    )
    assert r4["alerts_emitted"] >= 1

    # 6. Hazard clears -> transitions active -> resolved
    r5 = run_reassessment_job(
        sf, as_of_date=date(2025, 7, 1), include_ml_signals=True,
        ml_fetcher=mk_ml(0.10), onset_fetcher=ok_onset, now_provider=lambda: t0 + timedelta(hours=31),
    )
    assert r5["alerts_resolved"] >= 1

    # 7. Recurrence after resolution emits a fresh alert!
    r6 = run_reassessment_job(
        sf, as_of_date=date(2025, 7, 1), include_ml_signals=True,
        ml_fetcher=mk_ml(0.70), onset_fetcher=ok_onset, now_provider=lambda: t0 + timedelta(hours=32),
    )
    assert r6["alerts_emitted"] >= 1


def test_inbox_critical_override_idor_and_admin_fail_closed(m4_env, monkeypatch: pytest.MonkeyPatch):
    client, _url, sf, admin_key = m4_env
    headers_a, farm_a, _ua = _create_user_and_farm(client, "inbox.a@example.com")
    headers_b, _farm_b, _ub = _create_user_and_farm(client, "inbox.b@example.com")

    # User A sets min_severity='CRITICAL' and mutes FORECAST_HEAVY_RAIN_7D,
    # BUT leaves allow_mute_critical=False (default safe policy!).
    pref_resp = client.put(
        "/api/v2/notifications/preferences",
        json={
            "enabled_hazards": ["DRY_SPELL_ML_14D"],
            "min_severity": "HIGH",
            "allow_mute_critical": False,
            "quiet_hours_start_ist": "22:00",
            "quiet_hours_end_ist": "06:00",
        },
        headers=headers_a,
    )
    assert pref_resp.status_code == 200, pref_resp.text

    # Trigger CRITICAL heavy rain alert via runner
    from v2.reassessment_runner import run_reassessment_job
    run_reassessment_job(
        sf,
        as_of_date=date(2025, 7, 2),
        include_live_forecast=True,
        include_ml_signals=False,
        forecast_fetcher=lambda _la, _lo: {
            "available": True, "max_daily_precip_mm": 130.0, "total_precip_mm": 160.0, "max_tmax_c": 30.0, "days_count": 7
        },
        onset_fetcher=lambda _la, _lo, _yr, _aod: {"status": "NORMAL", "delay_days": 0, "missing_days_in_window": 0},
    )

    # CRITICAL alert STILL delivered to User A inbox with critical_override_applied=True!
    inbox_a = client.get("/api/v2/notifications", headers=headers_a).json()
    assert inbox_a["total"] >= 1
    assert inbox_a["unread_count"] >= 1
    crit_n = next(n for n in inbox_a["notifications"] if n["severity"] == "CRITICAL")
    assert crit_n["critical_override_applied"] is True
    nid = crit_n["notification_id"]
    aid = crit_n["alert_id"]

    # IDOR checks: User B cannot read/ack User A's alerts or notifications
    assert client.get(f"/api/v2/alerts/{aid}", headers=headers_b).status_code == 403
    assert client.post(f"/api/v2/alerts/{aid}/acknowledge", json={"action": "acknowledge"}, headers=headers_b).status_code == 403
    assert client.post(f"/api/v2/notifications/{nid}/read", headers=headers_b).status_code == 403
    assert client.get("/api/v2/alerts").status_code == 401
    assert client.get("/api/v2/notifications").status_code == 401

    # Owner marks read idempotently + acknowledges alert
    r_read1 = client.post(f"/api/v2/notifications/{nid}/read", headers=headers_a)
    r_read2 = client.post(f"/api/v2/notifications/{nid}/read", headers=headers_a)
    assert r_read1.status_code == 200 and r_read1.json()["is_read"] is True
    assert r_read2.json()["read_at_utc"] == r_read1.json()["read_at_utc"]

    ack = client.post(f"/api/v2/alerts/{aid}/acknowledge", json={"action": "acknowledge"}, headers=headers_a)
    assert ack.status_code == 200 and ack.json()["status"] == "acknowledged"

    # Admin endpoints fail closed on missing/wrong/weak key; pass with valid key
    assert client.get("/api/v2/jobs/runs").status_code == 403
    assert client.get("/api/v2/jobs/runs", headers={"X-Admin-Key": "wrong-key"}).status_code == 403
    assert client.post("/api/v2/jobs/reassess", json={"dry_run": True}).status_code == 403
    ok_runs = client.get("/api/v2/jobs/runs", headers={"X-Admin-Key": admin_key})
    assert ok_runs.status_code == 200 and ok_runs.json()["total"] >= 1
    ok_trig = client.post(
        "/api/v2/jobs/reassess",
        json={"dry_run": True, "include_ml_signals": False},
        headers={"X-Admin-Key": admin_key},
    )
    assert ok_trig.status_code == 200 and ok_trig.json()["status"] == "completed"

    monkeypatch.setenv("V2_ADMIN_API_KEY", "too-short")
    assert client.get("/api/v2/jobs/runs", headers={"X-Admin-Key": "too-short"}).status_code == 403


def test_frozen_v1_contract_and_model_hashes(m4_env):
    client, _url, _sf, _ak = m4_env
    oas = client.get("/openapi.json").json()
    assert oas["info"]["version"] == "1.4.0"
    assert set(oas["paths"].keys()) == EXPECTED_V1_PATHS

    for path, expected in EXPECTED_MODEL_HASHES.items():
        assert hashlib.sha256(path.read_bytes()).hexdigest() == expected
