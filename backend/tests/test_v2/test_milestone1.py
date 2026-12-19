"""Milestone 1 acceptance tests (isolated under backend/tests/test_v2/).

Covers:
1. Alembic upgrade -> downgrade -> upgrade round-trip.
2. Idempotent ETL yielding 10,455 villages, expected categories, 33 districts,
   621 mandals, WGS84 bounds, and Hyderabad UNKNOWN_URBAN_MASKED soil status.
3. Missing/weak JWT_SECRET fails closed (no insecure fallback).
4. Village search & detail APIs (incl. shared urban polygon disambiguation).
5. Auth registration, login, duplicate email conflict, invalid credentials.
6. Farm creation, validation, owner-scoped retrieval, and cross-user IDOR (403).
7. Real browser-style CORS preflight on /api/v2/farms (POST allowed).
8. All 18 frozen v1.4.0 routes remain accessible & OpenAPI paths match.
9. Protected production & rollback model SHA-256 hashes remain unchanged.
"""

from __future__ import annotations

import hashlib
import os
import secrets
import sys
from pathlib import Path

import pytest

sqlalchemy = pytest.importorskip("sqlalchemy")
alembic = pytest.importorskip("alembic")
jwt = pytest.importorskip("jwt")
shapefile = pytest.importorskip("shapefile")
pyproj = pytest.importorskip("pyproj")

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


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_alembic_cfg(db_url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


@pytest.fixture()
def v2_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Isolated migrated SQLite DB + secure ephemeral JWT_SECRET for API tests."""
    db_file = tmp_path / "test_v2.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    secret = secrets.token_urlsafe(48)

    monkeypatch.setenv("V2_DATABASE_URL", db_url)
    monkeypatch.setenv("JWT_SECRET", secret)

    from v2.db.session import get_session_factory, reset_engine_cache
    from v2.etl.load_villages_lgd import load_villages_into_db

    reset_engine_cache()
    command.upgrade(_make_alembic_cfg(db_url), "head")

    with get_session_factory()() as session:
        summary = load_villages_into_db(session)

    import app_v2

    client = TestClient(app_v2.app)
    yield client, db_url, summary
    reset_engine_cache()


def _register(client: TestClient, email: str, password: str = "StrongPass!123", name: str = "Farmer A"):
    resp = client.post(
        "/api/v2/auth/register",
        json={"email": email, "password": password, "display_name": name},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_alembic_migration_round_trip(tmp_path: Path):
    db_file = tmp_path / "roundtrip.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    cfg = _make_alembic_cfg(db_url)

    command.upgrade(cfg, "head")
    eng = sqlalchemy.create_engine(db_url)
    tables_up = set(sqlalchemy.inspect(eng).get_table_names())
    assert {"users", "villages_lgd", "farms", "alembic_version"}.issubset(tables_up)
    eng.dispose()

    command.downgrade(cfg, "base")
    eng = sqlalchemy.create_engine(db_url)
    tables_down = set(sqlalchemy.inspect(eng).get_table_names())
    assert not ({"users", "villages_lgd", "farms"} & tables_down)
    eng.dispose()

    command.upgrade(cfg, "head")
    eng = sqlalchemy.create_engine(db_url)
    tables_reup = set(sqlalchemy.inspect(eng).get_table_names())
    assert {"users", "villages_lgd", "farms"}.issubset(tables_reup)
    eng.dispose()


def test_jwt_secret_fails_closed(monkeypatch: pytest.MonkeyPatch):
    from v2.config import get_jwt_secret

    monkeypatch.delenv("JWT_SECRET", raising=False)
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        get_jwt_secret()

    monkeypatch.setenv("JWT_SECRET", "too-short")
    with pytest.raises(RuntimeError, match="32"):
        get_jwt_secret()


def test_etl_stats_and_idempotency(v2_env):
    _client, _db_url, summary = v2_env

    assert summary["source_crs_wkt_verified"] is True
    assert summary["source_crs_name"] == "LCC_WGS84"
    assert summary["target_crs"] == "EPSG:4326"
    assert summary["total_polygons"] == 10455
    assert summary["inserted"] == 10455
    assert summary["updated"] == 0
    assert summary["districts"] == 33
    assert summary["mandals"] == 621
    assert summary["categories"] == {"OTHERS": 67, "RURAL": 10138, "URBAN": 250}
    assert 15.5 <= summary["lat_range"][0] <= summary["lat_range"][1] <= 20.2
    assert 77.0 <= summary["lon_range"][0] <= summary["lon_range"][1] <= 81.6
    assert summary["max_nearest_imd_dist_km"] <= 50.0
    assert summary["soil_statuses"]["UNKNOWN_URBAN_MASKED"] > 0

    # Re-run ETL and confirm zero duplicates & pure updates.
    from v2.db.session import get_session_factory
    from v2.etl.load_villages_lgd import load_villages_into_db

    with get_session_factory()() as session:
        second = load_villages_into_db(session)
    assert second["total_polygons"] == 10455
    assert second["inserted"] == 0
    assert second["updated"] == 10455


def test_geo_apis_and_hyderabad_soil_status(v2_env):
    client, _db_url, _summary = v2_env

    # Search rural villages in Adilabad
    resp = client.get("/api/v2/geo/villages?district=ADILABAD&limit=5")
    assert resp.status_code == 200
    body = resp.json()
    assert body["data_type"] == "LGD_ADMIN_GEOMETRY"
    assert body["spatial_provenance"]["field_level_calibrated"] is False
    assert len(body["villages"]) == 5
    first = body["villages"][0]
    assert first["district"] == "ADILABAD"
    assert first["soil_status"] == "DISTRICT_RURAL_PROXY"

    # Detail endpoint
    det = client.get(f"/api/v2/geo/villages/{first['lgd_code']}?object_id={first['object_id']}")
    assert det.status_code == 200
    det_json = det.json()
    assert det_json["spatial_provenance"]["field_level_calibrated"] is False
    assert det_json["soil_available"] is True
    assert det_json["soil_profile"]["proxy_level"] == "DISTRICT_RURAL_PROXY"

    # Hyderabad MUST preserve UNKNOWN_URBAN_MASKED
    hyd = client.get("/api/v2/geo/villages?district=HYDERABAD&category=ALL&limit=5")
    assert hyd.status_code == 200
    hyd_items = hyd.json()["villages"]
    assert len(hyd_items) > 0
    assert all(v["soil_status"] == "UNKNOWN_URBAN_MASKED" for v in hyd_items)
    hyd_det = client.get(
        f"/api/v2/geo/villages/{hyd_items[0]['lgd_code']}?object_id={hyd_items[0]['object_id']}"
    )
    assert hyd_det.status_code == 200
    assert hyd_det.json()["soil_available"] is False
    assert hyd_det.json()["soil_status"] == "UNKNOWN_URBAN_MASKED"
    assert hyd_det.json()["soil_profile"] is None

    # Shared urban polygon (GHMC 802918) reports shared_polygon_count > 1
    ghmc = client.get("/api/v2/geo/villages/802918")
    assert ghmc.status_code == 200
    assert ghmc.json()["shared_polygon_count"] == 29

    # Unknown LGD code -> 404
    missing = client.get("/api/v2/geo/villages/DOES_NOT_EXIST_999")
    assert missing.status_code == 404


def test_auth_farms_and_idor_isolation(v2_env):
    client, _db_url, _summary = v2_env

    # Unauthenticated access rejected
    assert client.get("/api/v2/farms").status_code == 401
    assert client.post("/api/v2/farms", json={}).status_code == 401

    user_a = _register(client, "farmer.a@example.com", name="Farmer A")
    user_b = _register(client, "farmer.b@example.com", name="Farmer B")

    # Duplicate register -> 409
    dup = client.post(
        "/api/v2/auth/register",
        json={"email": "farmer.a@example.com", "password": "StrongPass!123", "display_name": "Dup"},
    )
    assert dup.status_code == 409

    # Login wrong password -> 401; valid -> 200
    assert (
        client.post(
            "/api/v2/auth/token",
            json={"email": "farmer.a@example.com", "password": "WrongPassword"},
        ).status_code
        == 401
    )
    tok_resp = client.post(
        "/api/v2/auth/token",
        json={"email": "farmer.a@example.com", "password": "StrongPass!123"},
    )
    assert tok_resp.status_code == 200
    headers_a = {"Authorization": f"Bearer {tok_resp.json()['access_token']}"}
    headers_b = {"Authorization": f"Bearer {user_b['access_token']}"}

    # Pick a valid rural village in Adilabad
    village = client.get("/api/v2/geo/villages?district=ADILABAD&limit=1").json()["villages"][0]

    farm_payload = {
        "name": "North Plot",
        "village_lgd_code": village["lgd_code"],
        "village_object_id": village["object_id"],
        "latitude": village["lat"],
        "longitude": village["lon"],
        "acreage": 3.5,
        "crop": "rice",
        "variety": "BPT 5204",
        "sowing_date": "2026-06-20",
        "water_source": "Borewell",
    }

    # Out-of-Telangana coords rejected
    bad_coords = dict(farm_payload, latitude=28.6139, longitude=77.2090)
    assert client.post("/api/v2/farms", json=bad_coords, headers=headers_a).status_code == 400

    # Invalid crop / water source / acreage rejected
    assert (
        client.post("/api/v2/farms", json=dict(farm_payload, crop="wheat"), headers=headers_a).status_code
        == 400
    )
    assert (
        client.post(
            "/api/v2/farms",
            json=dict(farm_payload, water_source="magic_cloud"),
            headers=headers_a,
        ).status_code
        == 400
    )
    assert (
        client.post("/api/v2/farms", json=dict(farm_payload, acreage=0), headers=headers_a).status_code
        == 422
    )

    # Create valid farm for User A
    created = client.post("/api/v2/farms", json=farm_payload, headers=headers_a)
    assert created.status_code == 201, created.text
    farm = created.json()
    assert farm["crop"] == "Rice"
    assert farm["spatial_provenance"]["field_level_calibrated"] is False
    assert farm["spatial_provenance"]["user_entity_level"] == "FARM"
    farm_id = farm["id"]

    # Owner A sees it
    list_a = client.get("/api/v2/farms", headers=headers_a)
    assert list_a.status_code == 200
    assert list_a.json()["total"] == 1
    assert client.get(f"/api/v2/farms/{farm_id}", headers=headers_a).status_code == 200

    # User B CANNOT see or access User A's farm (IDOR isolation)
    list_b = client.get("/api/v2/farms", headers=headers_b)
    assert list_b.status_code == 200
    assert list_b.json()["total"] == 0
    assert client.get(f"/api/v2/farms/{farm_id}", headers=headers_b).status_code == 403


def test_v2_cors_preflight_allows_post(v2_env):
    client, _db_url, _summary = v2_env

    resp = client.options(
        "/api/v2/farms",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Authorization, Content-Type",
        },
    )
    assert resp.status_code == 200
    assert resp.headers.get("access-control-allow-origin") == "http://localhost:5173"
    assert "POST" in resp.headers.get("access-control-allow-methods", "")


def test_v1_frozen_routes_and_openapi_unchanged(v2_env):
    client, _db_url, _summary = v2_env

    openapi_resp = client.get("/openapi.json")
    assert openapi_resp.status_code == 200
    schema = openapi_resp.json()
    assert schema["info"]["version"] == "1.4.0"
    assert set(schema["paths"].keys()) == EXPECTED_V1_PATHS

    assert client.get("/").status_code == 200
    assert client.get("/health").status_code == 200
    assert client.get("/districts").status_code == 200
    assert client.get("/crop-varieties").status_code == 200
    assert client.get("/ml/models").status_code == 200

    # Verify v1 CORS still restricts to GET/OPTIONS (untouched)
    v1_pre = client.options(
        "/districts",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert "POST" not in v1_pre.headers.get("access-control-allow-methods", "")


def test_protected_model_hashes_unchanged():
    for path, expected in EXPECTED_MODEL_HASHES.items():
        assert path.exists(), f"Protected model missing: {path}"
        assert _sha256(path) == expected, f"Hash mismatch for {path}"
