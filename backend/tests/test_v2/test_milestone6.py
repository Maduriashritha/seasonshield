"""Milestone 6 comprehensive acceptance tests (isolated under backend/tests/test_v2/)."""

from __future__ import annotations

import hashlib
import secrets
import sys
from datetime import date, timedelta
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
DEV_DB_PATH = BACKEND_DIR / "data" / "v2" / "seasonshield_v2.db"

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

CSV_HEADER = (
    "Station Code,Station Name,Station Type,Latitude,Longitude,State,District,"
    "Reservoir,FFS Type,Project Name,Telemetric,Agency Name,Regional Office,"
    "Circle Office,Divisional Office,Subdivisional Office,Data Acquisition Time,"
    "Data Type,Description,Parameter Type,Data Value,Unit\n"
)


def _make_cfg(db_url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def _build_synthetic_water_csv(path: Path, duplicate: bool = False, bad_unit: bool = False) -> Path:
    lines = [CSV_HEADER]
    base_d = date(2026, 7, 1)
    for i in range(10):
        d = (base_d + timedelta(days=i)).isoformat() + " 12:00:00"
        # Dam 1 active inflow level in ft (rising)
        lines.append(
            f"SC-DA-TLNG-LM,Lower Manair Dam_2,Surface Water,18.3967124,79.1332059,Telangana,KARIMNAGAR,"
            f"No,No,NHP,Yes,Telangana SW,Telangana,Telangana,Telangana,Sub,{d},1AL,Inflow level,RES_HGH,{700 + i},ft\n"
        )
        # Dual-unit 1AW (cusec) & 1AX (m3/sec) matching exact factor
        cusec_val = 1000.0 + i * 50.0
        m3s_val = cusec_val * 0.028316846592
        lines.append(
            f"SC-DA-TLNG-LM,Lower Manair Dam_2,Surface Water,18.3967124,79.1332059,Telangana,KARIMNAGAR,"
            f"No,No,NHP,Yes,Telangana SW,Telangana,Telangana,Telangana,Sub,{d},1AW,Cumulative Gate Discharge,RES_HGH,{cusec_val},cusec\n"
        )
        lines.append(
            f"SC-DA-TLNG-LM,Lower Manair Dam_2,Surface Water,18.3967124,79.1332059,Telangana,KARIMNAGAR,"
            f"No,No,NHP,Yes,Telangana SW,Telangana,Telangana,Telangana,Sub,{d},1AX,Cumulative Gate Discharge,RES_HGH,{m3s_val:.6f},m3/sec\n"
        )
        # Co-located canal regulator with constant-zero 1AL sensor (MUST remain 0.0, flagged CONSTANT_ZERO_UNVERIFIED)
        lines.append(
            f"SC-CA-TLNG-LM,Lower Manair Canal Head Regulator,Surface Water,18.3967124,79.1332059,Telangana,KARIMNAGAR,"
            f"No,No,NHP,Yes,Telangana SW,Telangana,Telangana,Telangana,Sub,{d},1AL,Inflow level,RES_HGH,0.0,ft\n"
        )
        # Gate height in mm (tests mm -> m conversion)
        lines.append(
            f"SC-DA-TLNG-LM,Lower Manair Dam_2,Surface Water,18.3967124,79.1332059,Telangana,KARIMNAGAR,"
            f"No,No,NHP,Yes,Telangana SW,Telangana,Telangana,Telangana,Sub,{d},1AE,Gate 1 Open Height for Canal,RES_HGH,{100.0 if i > 0 else 0.0},mm\n"
        )
    if duplicate:
        lines.append(lines[1])
    if bad_unit:
        lines.append(
            "SC-DA-TLNG-LM,Lower Manair Dam_2,Surface Water,18.3967124,79.1332059,Telangana,KARIMNAGAR,"
            "No,No,NHP,Yes,Telangana SW,Telangana,Telangana,Telangana,Sub,2026-07-15 12:00:00,9ZZ,Bad,RES_HGH,10.0,gallons\n"
        )
    path.write_text("".join(lines), encoding="utf-8")
    return path


@pytest.fixture()
def m6_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "test_m6.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("V2_DATABASE_URL", db_url)
    monkeypatch.setenv("JWT_SECRET", secrets.token_urlsafe(48))

    from v2.db.session import get_session_factory, reset_engine_cache
    from v2.etl.load_villages_lgd import load_villages_into_db
    from v2.etl.load_water_telemetry import load_water_telemetry_into_db

    reset_engine_cache()
    command.upgrade(_make_cfg(db_url), "head")

    syn_csv = _build_synthetic_water_csv(tmp_path / "syn_water.csv")
    with get_session_factory()() as session:
        load_villages_into_db(session)
        etl_summary = load_water_telemetry_into_db(session, csv_path=syn_csv, source_label="syn_water.csv", chunksize=20)

    import app_v2

    client = TestClient(app_v2.app)
    yield client, db_url, get_session_factory(), etl_summary, tmp_path
    reset_engine_cache()


def _create_user_and_farm(client: TestClient, email: str, district: str, lat: float, lon: float):
    reg = client.post(
        "/api/v2/auth/register",
        json={"email": email, "password": "StrongPass!2026", "display_name": email.split("@")[0]},
    )
    assert reg.status_code == 201, reg.text
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    v = client.get(f"/api/v2/geo/villages?district={district}&limit=1").json()["villages"][0]
    farm = client.post(
        "/api/v2/farms",
        json={
            "name": f"{district} Plot",
            "village_lgd_code": v["lgd_code"],
            "village_object_id": v["object_id"],
            "latitude": lat,
            "longitude": lon,
            "acreage": 2.0,
            "crop": "rice",
            "sowing_date": "2026-06-20",
            "water_source": "Canal",
        },
        headers=headers,
    )
    assert farm.status_code == 201, farm.text
    return headers, farm.json()


def test_alembic_0005_round_trip_preserves_m1_m5_data(tmp_path: Path):
    db_file = tmp_path / "m6_rt.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    cfg = _make_cfg(db_url)

    command.upgrade(cfg, "0004_milestone5_web_push")
    eng = sqlalchemy.create_engine(db_url)
    with eng.begin() as conn:
        conn.execute(
            sqlalchemy.text(
                "INSERT INTO users (id, email, display_name, password_hash, preferred_lang, is_active, created_at) "
                "VALUES ('u1', 'keepm6@example.com', 'Keep', 'h', 'en', 1, '2026-12-19 00:00:00')"
            )
        )
    eng.dispose()

    command.upgrade(cfg, "head")
    eng = sqlalchemy.create_engine(db_url)
    tables = set(sqlalchemy.inspect(eng).get_table_names())
    assert {"water_stations", "water_station_sensors", "water_daily_telemetry"}.issubset(tables)
    eng.dispose()

    command.downgrade(cfg, "0004_milestone5_web_push")
    eng = sqlalchemy.create_engine(db_url)
    tables_down = set(sqlalchemy.inspect(eng).get_table_names())
    assert not ({"water_stations", "water_station_sensors", "water_daily_telemetry"} & tables_down)
    with eng.connect() as conn:
        assert conn.execute(sqlalchemy.text("SELECT email FROM users WHERE id='u1'")).scalar_one() == "keepm6@example.com"
    eng.dispose()

    command.upgrade(cfg, "head")


def test_etl_unit_conversion_parity_zero_preservation_idempotency_and_guards(m6_env):
    _c, _u, sf, summary, tmp_path = m6_env
    from v2.etl.load_water_telemetry import convert_to_canonical, load_water_telemetry_into_db

    # Exact unit conversions
    assert convert_to_canonical(1000.0, "mm") == ("m", 1.0)
    assert abs(convert_to_canonical(10.0, "ft")[1] - 3.048) < 1e-9
    assert abs(convert_to_canonical(100.0, "cusec")[1] - 2.8316846592) < 1e-9
    with pytest.raises(ValueError, match="Unsupported/unknown"):
        convert_to_canonical(1.0, "gallons")

    # 1AW/1AX parity verified
    assert summary["parity_1aw_vs_1ax"]["compared_pairs"] == 10
    assert summary["parity_1aw_vs_1ax"]["parity_mismatch_count"] == 0

    # Idempotent reload yields 0 inserts, pure updates
    syn_csv = tmp_path / "syn_water.csv"
    with sf() as db:
        second = load_water_telemetry_into_db(db, csv_path=syn_csv, source_label="syn_water.csv", chunksize=20)
    assert second["daily_rows_inserted"] == 0
    assert second["daily_rows_updated"] == summary["daily_rows_total"]

    # Duplicate key & bad unit rejected explicitly (never silently discarded)
    dup_csv = _build_synthetic_water_csv(tmp_path / "dup.csv", duplicate=True)
    bad_csv = _build_synthetic_water_csv(tmp_path / "bad_unit.csv", bad_unit=True)
    with sf() as db:
        with pytest.raises(ValueError, match="Duplicate sensor key"):
            load_water_telemetry_into_db(db, csv_path=dup_csv, source_label="dup.csv")
        with pytest.raises(ValueError, match="Unsupported/unknown"):
            load_water_telemetry_into_db(db, csv_path=bad_csv, source_label="bad.csv")


def test_water_apis_mandatory_data_type_redundancy_and_zero_flag(m6_env):
    client, _u, _sf, _sum, _tp = m6_env

    # Coverage endpoint
    cov = client.get("/api/v2/water/coverage")
    assert cov.status_code == 200
    cb = cov.json()
    assert cb["groundwater_available"] is False
    assert cb["is_live_telemetry"] is False
    assert cb["spatial_provenance"]["field_level_calibrated"] is False

    # Stations endpoint: covered vs uncovered district
    st_ok = client.get("/api/v2/water/stations?district=KARIMNAGAR").json()
    assert st_ok["coverage_available"] is True and st_ok["total"] == 2
    st_uncov = client.get("/api/v2/water/stations?district=ADILABAD").json()
    assert st_uncov["coverage_available"] is False and st_uncov["total"] == 0

    # Sensors: 1AW redundant of 1AX under gate_discharge_rate
    sens = client.get("/api/v2/water/stations/SC-DA-TLNG-LM/sensors?active_only=false&include_redundant=true").json()
    by_dt = {s["data_type"]: s for s in sens["sensors"]}
    assert by_dt["1AW"]["is_redundant_of"] == "1AX"
    assert by_dt["1AW"]["canonical_metric"] == "gate_discharge_rate"
    assert by_dt["1AX"]["canonical_metric"] == "gate_discharge_rate"
    assert by_dt["1AW"]["description"] == "Cumulative Gate Discharge"

    # Constant-zero sensor on SC-CA-TLNG-LM preserves 0.0 (never NULL!)
    cs = client.get("/api/v2/water/stations/SC-CA-TLNG-LM/sensors?active_only=false").json()["sensors"][0]
    assert cs["data_quality_flag"] == "CONSTANT_ZERO_UNVERIFIED"
    assert cs["zero_fraction"] == 1.0
    assert cs["raw_min"] == 0.0 and cs["raw_max"] == 0.0

    # Mandatory data_type parameter on /telemetry -> 422 when omitted
    assert client.get("/api/v2/water/stations/SC-DA-TLNG-LM/telemetry").status_code == 422

    # Active rising series (1AL ft -> m)
    tel = client.get("/api/v2/water/stations/SC-DA-TLNG-LM/telemetry?data_type=1AL&canonical_unit=true")
    assert tel.status_code == 200, tel.text
    tb = tel.json()
    assert tb["sensor_data_type"] == "1AL"
    assert tb["original_unit"] == "ft" and tb["canonical_unit"] == "m"
    assert tb["is_live_telemetry"] is False
    assert tb["trend_summary"]["direction"] == "RISING"
    assert tb["trend_summary"]["sample_days_count"] == 10

    # Redundant 1AW & constant-zero 1AL return explicit reason + empty trend
    tel_1aw = client.get("/api/v2/water/stations/SC-DA-TLNG-LM/telemetry?data_type=1AW").json()
    assert tel_1aw["trend_summary"] is None and "REDUNDANT_OF_1AX" in tel_1aw["trend_unavailable_reason"]
    tel_zero = client.get("/api/v2/water/stations/SC-CA-TLNG-LM/telemetry?data_type=1AL").json()
    assert tel_zero["trend_summary"] is None and tel_zero["trend_unavailable_reason"] == "CONSTANT_ZERO_UNVERIFIED"

    # Bad date range -> 400; unknown station/sensor -> 404
    assert client.get("/api/v2/water/stations/SC-DA-TLNG-LM/telemetry?data_type=1AL&start_date=2026-08-01&end_date=2026-07-01").status_code == 400
    assert client.get("/api/v2/water/stations/NOPE/sensors").status_code == 404
    assert client.get("/api/v2/water/stations/SC-DA-TLNG-LM/telemetry?data_type=NOPE").status_code == 404


def test_farm_water_context_three_way_coverage_tie_break_and_idor(m6_env):
    client, _u, _sf, _sum, _tp = m6_env

    # 1. Covered district (KARIMNAGAR) at co-located station coords -> DAM tie-break!
    h_cov, f_cov = _create_user_and_farm(client, "wc.cov@example.com", "KARIMNAGAR", 18.3967124, 79.1332059)
    # 2. Uncovered neighbouring district (SIDDIPET) within 50 km of Lower Manair (18.3967, 79.1332)
    h_nbr, f_nbr = _create_user_and_farm(client, "wc.nbr@example.com", "SIDDIPET", 18.20, 79.00)
    # 3. Uncovered distant district (ADILABAD) > 50 km
    h_far, f_far = _create_user_and_farm(client, "wc.far@example.com", "ADILABAD", 19.6641, 78.5320)

    # Unauth & IDOR checks
    assert client.get(f"/api/v2/farms/{f_cov['id']}/water-context").status_code == 401
    assert client.get(f"/api/v2/farms/{f_cov['id']}/water-context", headers=h_far).status_code == 403

    # Case 1: Covered district + <= 50 km
    r_cov = client.get(f"/api/v2/farms/{f_cov['id']}/water-context", headers=h_cov).json()
    assert r_cov["district_station_coverage_available"] is True
    assert r_cov["nearby_station_available"] is True
    assert r_cov["within_coverage_radius"] is True
    assert r_cov["nearest_station"]["station_code"] == "SC-DA-TLNG-LM"  # DAM tie-break!
    assert len(r_cov["co_located_stations"]) == 1
    assert r_cov["groundwater_available"] is False
    assert r_cov["is_live_telemetry"] is False
    assert r_cov["spatial_provenance"]["field_level_calibrated"] is False

    # Case 2: Uncovered neighbouring district + <= 50 km MUST keep district coverage FALSE!
    r_nbr = client.get(f"/api/v2/farms/{f_nbr['id']}/water-context", headers=h_nbr).json()
    assert r_nbr["distance_km"] <= 50.0
    assert r_nbr["district_station_coverage_available"] is False
    assert r_nbr["nearby_station_available"] is True
    assert r_nbr["within_coverage_radius"] is True
    assert any("Cross-district" in a for a in r_nbr["advisories"])

    # Case 3: Distant uncovered district > 50 km
    r_far = client.get(f"/api/v2/farms/{f_far['id']}/water-context", headers=h_far).json()
    assert r_far["district_station_coverage_available"] is False
    assert r_far["nearby_station_available"] is False
    assert r_far["within_coverage_radius"] is False
    assert r_far["advisories"] == []


def test_trend_min_days_guard_and_deadband():
    from v2.db.models import WaterDailyTelemetry
    from v2.water_intelligence import compute_trend_summary

    few = [
        WaterDailyTelemetry(
            station_code="X", data_type="1AL", obs_date=date(2026, 7, 1) + timedelta(days=i),
            obs_count=1, nonzero_count=1, original_unit="ft", value_min=1, value_avg=1, value_max=1,
            canonical_unit="m", canonical_min=10.0, canonical_avg=10.0, canonical_max=10.0, source_file="s"
        )
        for i in range(6)
    ]
    tr, rsn = compute_trend_summary(few, "m", trend_days=14)
    assert tr is None and "INSUFFICIENT_OBSERVATION_DAYS" in (rsn or "")

    flat = few + [
        WaterDailyTelemetry(
            station_code="X", data_type="1AL", obs_date=date(2026, 7, 7),
            obs_count=1, nonzero_count=1, original_unit="ft", value_min=1, value_avg=1, value_max=1,
            canonical_unit="m", canonical_min=10.02, canonical_avg=10.02, canonical_max=10.02, source_file="s"
        )
    ]
    tr_flat, _ = compute_trend_summary(flat, "m", trend_days=14)
    assert tr_flat["direction"] == "STABLE"


def test_dev_db_real_loaded_data_and_frozen_contracts():
    assert DEV_DB_PATH.exists()
    eng = sqlalchemy.create_engine(f"sqlite:///{DEV_DB_PATH.as_posix()}")
    with eng.connect() as conn:
        assert conn.execute(sqlalchemy.text("SELECT COUNT(*) FROM villages_lgd")).scalar_one() == 10455
        assert conn.execute(sqlalchemy.text("SELECT COUNT(*) FROM water_stations")).scalar_one() == 5
        assert conn.execute(sqlalchemy.text("SELECT COUNT(*) FROM water_station_sensors")).scalar_one() > 0
        assert conn.execute(sqlalchemy.text("SELECT COUNT(*) FROM water_daily_telemetry")).scalar_one() > 0
    eng.dispose()

    import app_v2
    oas = TestClient(app_v2.app).get("/openapi.json").json()
    assert oas["info"]["version"] == "1.4.0"
    assert set(oas["paths"].keys()) == EXPECTED_V1_PATHS

    for path, expected in EXPECTED_MODEL_HASHES.items():
        assert hashlib.sha256(path.read_bytes()).hexdigest() == expected
