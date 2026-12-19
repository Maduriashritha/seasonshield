"""Milestone 5 comprehensive backend tests (isolated under backend/tests/test_v2/).

Note: Tests verify crypto, SSRF/DNS/redirect guards, encryption rotation, outbox,
retries, 404/410 cleanup, quiet-hours + CRITICAL bypass, lease locking, API contracts,
and non-regression using mocked HTTP transport. Real end-to-end browser push delivery
requires the future Figma frontend, HTTPS origin, and live push provider.
"""

from __future__ import annotations

import base64
import hashlib
import os
import secrets
import socket
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pytest

sqlalchemy = pytest.importorskip("sqlalchemy")
alembic = pytest.importorskip("alembic")
jwt = pytest.importorskip("jwt")
pywebpush = pytest.importorskip("pywebpush")
py_vapid = pytest.importorskip("py_vapid")
http_ece = pytest.importorskip("http_ece")

from alembic import command
from alembic.config import Config
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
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


def _gen_vapid_b64_pair() -> tuple[str, str]:
    priv = ec.generate_private_key(ec.SECP256R1())
    pub_raw = priv.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    priv_num = priv.private_numbers().private_value.to_bytes(32, "big")
    pub_b64 = base64.urlsafe_b64encode(pub_raw).rstrip(b"=").decode("ascii")
    priv_b64 = base64.urlsafe_b64encode(priv_num).rstrip(b"=").decode("ascii")
    return pub_b64, priv_b64


def _gen_sub_keys() -> tuple[str, str]:
    priv = ec.generate_private_key(ec.SECP256R1())
    pub_raw = priv.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    auth_raw = os.urandom(16)
    return (
        base64.urlsafe_b64encode(pub_raw).rstrip(b"=").decode("ascii"),
        base64.urlsafe_b64encode(auth_raw).rstrip(b"=").decode("ascii"),
    )


def _public_dns(_host, _port, **_kw):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("142.250.190.78", 443))]


def _make_cfg(db_url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


@pytest.fixture()
def m5_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "test_m5.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    admin_key = secrets.token_urlsafe(36)
    vapid_pub, vapid_priv = _gen_vapid_b64_pair()
    fernet_key = Fernet.generate_key().decode("ascii")

    monkeypatch.setenv("V2_DATABASE_URL", db_url)
    monkeypatch.setenv("JWT_SECRET", secrets.token_urlsafe(48))
    monkeypatch.setenv("V2_ADMIN_API_KEY", admin_key)
    monkeypatch.setenv("VAPID_PUBLIC_KEY", vapid_pub)
    monkeypatch.setenv("VAPID_PRIVATE_KEY", vapid_priv)
    monkeypatch.setenv("VAPID_SUBJECT", "mailto:ops@seasonshield.example")
    monkeypatch.setenv("PUSH_ENCRYPTION_KEY", fernet_key)
    monkeypatch.delenv("PUSH_ENCRYPTION_KEYS", raising=False)
    monkeypatch.setattr(socket, "getaddrinfo", _public_dns)

    from v2.db.session import get_session_factory, reset_engine_cache
    from v2.etl.load_villages_lgd import load_villages_into_db

    reset_engine_cache()
    command.upgrade(_make_cfg(db_url), "head")
    with get_session_factory()() as session:
        load_villages_into_db(session)

    import app_v2

    client = TestClient(app_v2.app)
    yield client, db_url, get_session_factory(), admin_key, vapid_pub, vapid_priv, fernet_key
    reset_engine_cache()


def _create_user_and_farm(client: TestClient, email: str):
    reg = client.post(
        "/api/v2/auth/register",
        json={"email": email, "password": "StrongPass!2026", "display_name": email.split("@")[0]},
    )
    assert reg.status_code == 201, reg.text
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    v = client.get("/api/v2/geo/villages?district=ADILABAD&limit=1").json()["villages"][0]
    farm = client.post(
        "/api/v2/farms",
        json={
            "name": "M5 Test Plot",
            "village_lgd_code": v["lgd_code"],
            "village_object_id": v["object_id"],
            "latitude": v["lat"],
            "longitude": v["lon"],
            "acreage": 2.0,
            "crop": "rice",
            "sowing_date": "2025-06-20",
            "water_source": "Borewell",
        },
        headers=headers,
    )
    assert farm.status_code == 201, farm.text
    return headers, farm.json(), reg.json()["user"]["id"]


def test_alembic_0004_round_trip_preserves_m1_m4_data(tmp_path: Path):
    db_file = tmp_path / "m5_rt.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    cfg = _make_cfg(db_url)

    command.upgrade(cfg, "0003_milestone4_automation")
    eng = sqlalchemy.create_engine(db_url)
    with eng.begin() as conn:
        conn.execute(
            sqlalchemy.text(
                "INSERT INTO users (id, email, display_name, password_hash, preferred_lang, is_active, created_at) "
                "VALUES ('u1', 'keepm5@example.com', 'Keep', 'h', 'en', 1, '2026-12-19 00:00:00')"
            )
        )
    eng.dispose()

    command.upgrade(cfg, "head")
    eng = sqlalchemy.create_engine(db_url)
    tables = set(sqlalchemy.inspect(eng).get_table_names())
    assert {"push_subscriptions", "push_deliveries"}.issubset(tables)
    eng.dispose()

    command.downgrade(cfg, "0003_milestone4_automation")
    eng = sqlalchemy.create_engine(db_url)
    tables_down = set(sqlalchemy.inspect(eng).get_table_names())
    assert not ({"push_subscriptions", "push_deliveries"} & tables_down)
    with eng.connect() as conn:
        assert conn.execute(sqlalchemy.text("SELECT email FROM users WHERE id='u1'")).scalar_one() == "keepm5@example.com"
    eng.dispose()

    command.upgrade(cfg, "head")


def test_vapid_signing_aes128gcm_and_multifernet_rotation(m5_env, monkeypatch: pytest.MonkeyPatch):
    _c, _u, _sf, _ak, _vpub, vpriv, old_key = m5_env
    from v2.web_push_service import (
        decrypt_secret,
        encrypt_secret,
        rotate_encrypted_secret,
        verify_vapid_signing_self_check,
    )

    assert verify_vapid_signing_self_check(vpriv) is True

    # RFC 8291 aes128gcm round-trip using installed http-ece
    priv = ec.generate_private_key(ec.SECP256R1())
    pub = priv.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    sender_priv = ec.generate_private_key(ec.SECP256R1())
    auth = os.urandom(16)
    pt = b'{"title":"SeasonShield Alert"}'
    ct = http_ece.encrypt(pt, private_key=sender_priv, auth_secret=auth, dh=pub, version="aes128gcm")
    assert http_ece.decrypt(ct, private_key=priv, auth_secret=auth, version="aes128gcm") == pt

    # MultiFernet rotation: encrypt under old_key, add new_key first, decrypt & rotate
    encrypted_old = encrypt_secret("https://fcm.googleapis.com/fcm/send/secret-token")
    new_key = Fernet.generate_key().decode("ascii")
    monkeypatch.setenv("PUSH_ENCRYPTION_KEYS", f"{new_key},{old_key}")
    assert decrypt_secret(encrypted_old) == "https://fcm.googleapis.com/fcm/send/secret-token"
    rotated = rotate_encrypted_secret(encrypted_old)
    # Remove old_key completely -> rotated ciphertext still decrypts under new_key alone!
    monkeypatch.setenv("PUSH_ENCRYPTION_KEYS", new_key)
    assert decrypt_secret(rotated) == "https://fcm.googleapis.com/fcm/send/secret-token"


def test_ssrf_dns_and_redirect_blocking(m5_env):
    _c, _u, _sf, _ak, _vpub, _vpriv, _fk = m5_env
    from v2.web_push_service import (
        EndpointValidationError,
        _NoRedirectSession,
        send_web_push,
        validate_push_endpoint,
    )

    # Disallowed schemes, ports, creds, fragments, hosts, IP literals
    bad_endpoints = [
        "http://fcm.googleapis.com/fcm/send/abc",
        "https://user:pass@fcm.googleapis.com/fcm/send/abc",
        "https://fcm.googleapis.com:8443/fcm/send/abc",
        "https://fcm.googleapis.com/fcm/send/abc#frag",
        "https://evil.example.com/push",
        "https://127.0.0.1/push",
        "https://169.254.169.254/latest/meta-data",
    ]
    for ep in bad_endpoints:
        with pytest.raises(EndpointValidationError):
            validate_push_endpoint(ep, check_dns=False)

    # DNS resolving to private / loopback / link-local MUST be rejected
    for bad_ip in ("127.0.0.1", "10.0.0.5", "169.254.169.254", "::1", "fc00::1"):
        with pytest.raises(EndpointValidationError):
            validate_push_endpoint(
                "https://fcm.googleapis.com/fcm/send/abc",
                check_dns=True,
                dns_resolver=lambda _h, _p, ip=bad_ip, **_k: [(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))],
            )

    # Hardened session ALWAYS passes allow_redirects=False
    sess = _NoRedirectSession()
    captured = {}

    def fake_super_request(self, method, url, *args, **kwargs):
        captured["allow_redirects"] = kwargs.get("allow_redirects")
        resp = MagicMock()
        resp.status_code = 302
        return resp

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("requests.Session.request", fake_super_request)
        p256dh, auth = _gen_sub_keys()
        res = send_web_push(
            "https://fcm.googleapis.com/fcm/send/abc",
            p256dh,
            auth,
            '{"title":"test"}',
            dns_resolver=_public_dns,
            session_factory=lambda: sess,
        )
    assert captured["allow_redirects"] is False
    assert res.outcome == "failed"
    assert res.http_status == 302
    assert res.error_code == "redirect_blocked"


def test_subscription_api_ownership_conflicts_and_fail_closed(m5_env, monkeypatch: pytest.MonkeyPatch):
    client, _u, _sf, admin_key, vapid_pub, _vpriv, _fk = m5_env
    headers_a, _fa, _ua = _create_user_and_farm(client, "push.a@example.com")
    headers_b, _fb, _ub = _create_user_and_farm(client, "push.b@example.com")

    # Public key returned cleanly (never exposes private key)
    vk = client.get("/api/v2/push/vapid-public-key")
    assert vk.status_code == 200
    assert vk.json() == {"public_key": vapid_pub, "enabled": True}

    p256dh, auth = _gen_sub_keys()
    ep = "https://fcm.googleapis.com/fcm/send/unique-device-token-123"
    body = {"endpoint": ep, "keys": {"p256dh": p256dh, "auth": auth}, "user_agent": "ChromeTest"}

    # Unauth rejected
    assert client.post("/api/v2/push/subscriptions", json=body).status_code == 401
    assert client.get("/api/v2/push/subscriptions").status_code == 401

    # Register new -> 201, secrets NEVER echoed
    r1 = client.post("/api/v2/push/subscriptions", json=body, headers=headers_a)
    assert r1.status_code == 201, r1.text
    d1 = r1.json()
    assert d1["endpoint_host"] == "fcm.googleapis.com"
    assert ep not in r1.text and p256dh not in r1.text and auth not in r1.text
    sid = d1["subscription_id"]

    # Same owner re-register -> 200 idempotent refresh
    r2 = client.post("/api/v2/push/subscriptions", json=body, headers=headers_a)
    assert r2.status_code == 200 and r2.json()["subscription_id"] == sid

    # Different user trying same endpoint -> 409 Conflict (anti-hijacking!)
    r_hijack = client.post("/api/v2/push/subscriptions", json=body, headers=headers_b)
    assert r_hijack.status_code == 409

    # IDOR delete blocked
    assert client.delete(f"/api/v2/push/subscriptions/{sid}", headers=headers_b).status_code == 403
    assert client.get("/api/v2/push/subscriptions", headers=headers_b).json()["total"] == 0

    # Owner delete works
    assert client.delete(f"/api/v2/push/subscriptions/{sid}", headers=headers_a).status_code == 200
    assert client.get("/api/v2/push/subscriptions", headers=headers_a).json()["total"] == 0

    # Fail-closed 503 when VAPID config missing
    monkeypatch.delenv("VAPID_PRIVATE_KEY", raising=False)
    assert client.get("/api/v2/push/vapid-public-key").status_code == 503
    assert client.post("/api/v2/push/subscriptions", json=body, headers=headers_a).status_code == 503
    assert client.post("/api/v2/push/dispatch", json={}, headers={"X-Admin-Key": admin_key}).status_code == 503


def test_dispatcher_outbox_quiet_hours_critical_retry_cleanup_and_stale(m5_env):
    client, _u, sf, _ak, _vpub, _vpriv, _fk = m5_env
    headers_a, _fa, uid_a = _create_user_and_farm(client, "disp.a@example.com")

    # Configure IST quiet hours 22:00-06:00, leave allow_mute_critical=False
    client.put(
        "/api/v2/notifications/preferences",
        json={
            "enabled_hazards": ["DRY_SPELL_ML_14D", "FORECAST_HEAVY_RAIN_7D"],
            "min_severity": "INFO",
            "allow_mute_critical": False,
            "quiet_hours_start_ist": "22:00",
            "quiet_hours_end_ist": "06:00",
        },
        headers=headers_a,
    )

    p256dh, auth = _gen_sub_keys()
    sub_resp = client.post(
        "/api/v2/push/subscriptions",
        json={"endpoint": "https://fcm.googleapis.com/fcm/send/disp-dev-1", "keys": {"p256dh": p256dh, "auth": auth}},
        headers=headers_a,
    )
    assert sub_resp.status_code == 201
    sid = sub_resp.json()["subscription_id"]

    # Insert one MODERATE and one CRITICAL M4 notification via runner
    from v2.push_dispatcher import dispatch_push_deliveries
    from v2.reassessment_runner import acquire_lease, release_lease, run_reassessment_job
    from v2.web_push_service import PushSendResult

    # 2025-07-01 18:00 UTC == 23:30 IST (INSIDE quiet hours 22:00-06:00!)
    quiet_now = datetime(2025, 7, 1, 18, 0, tzinfo=timezone.utc)
    run_reassessment_job(
        sf,
        as_of_date=date(2025, 7, 1),
        include_live_forecast=True,
        include_ml_signals=True,
        forecast_fetcher=lambda _la, _lo: {
            "available": True, "max_daily_precip_mm": 130.0, "total_precip_mm": 150.0, "max_tmax_c": 31.0, "days_count": 7
        },
        ml_fetcher=lambda _la, _lo, _aod: {
            "dry_spell_14d": {"available": True, "model_version": "v3.0.0", "probability": 0.45, "risk_band": "MODERATE"}
        },
        onset_fetcher=lambda _la, _lo, _yr, _aod: {"status": "NORMAL", "delay_days": 0, "missing_days_in_window": 0},
        now_provider=lambda: quiet_now,
    )

    # Active lease blocks concurrent dispatch
    with sf() as ldb:
        assert acquire_lease(ldb, "web_push_dispatch", "other", 60, quiet_now) is True
    assert (
        dispatch_push_deliveries(sf, now_provider=lambda: quiet_now, require_config=False)["status"]
        == "skipped_locked"
    )
    with sf() as ldb:
        assert release_lease(ldb, "web_push_dispatch", "other") is True

    # During quiet hours: MODERATE deferred, CRITICAL sent immediately!
    sent_severities: list[str] = []
    def mock_send_ok(_ep, _p, _a, payload_json):
        import json as _j
        sent_severities.append(_j.loads(payload_json)["severity"])
        return PushSendResult("sent", 201, None)

    d1 = dispatch_push_deliveries(
        sf, sender_fn=mock_send_ok, now_provider=lambda: quiet_now, require_config=False
    )
    assert d1["sent"] == 1 and "CRITICAL" in sent_severities
    assert d1["deferred_quiet_hours"] >= 1

    # Idempotent repeat run -> 0 duplicate enqueues or sends!
    d_dup = dispatch_push_deliveries(
        sf, sender_fn=mock_send_ok, now_provider=lambda: quiet_now + timedelta(minutes=1), require_config=False
    )
    assert d_dup["enqueued"] == 0 and d_dup["sent"] == 0

    # Advance past IST quiet hours (01:00 UTC == 06:30 IST): transient 503 -> retry_pending
    after_quiet = datetime(2025, 7, 2, 1, 0, tzinfo=timezone.utc)
    d_retry = dispatch_push_deliveries(
        sf,
        sender_fn=lambda *a: PushSendResult("retryable", 503, "http_503"),
        now_provider=lambda: after_quiet,
        require_config=False,
    )
    assert d_retry["retried"] == 1

    # Advance past backoff -> 410 Gone immediately deactivates subscription & preserves M4 inbox!
    d_gone = dispatch_push_deliveries(
        sf,
        sender_fn=lambda *a: PushSendResult("expired", 410, "http_410_gone"),
        now_provider=lambda: after_quiet + timedelta(minutes=5),
        require_config=False,
    )
    assert d_gone["expired_cleaned"] == 1

    with sf() as db:
        sub_active = db.execute(
            sqlalchemy.text("SELECT active, deactivated_reason FROM push_subscriptions WHERE id=:sid"),
            {"sid": sid},
        ).first()
        notif_cnt = db.execute(
            sqlalchemy.text("SELECT COUNT(*) FROM notifications WHERE user_id=:uid"),
            {"uid": uid_a},
        ).scalar_one()
    assert sub_active == (0, "http_410_gone") or sub_active == (False, "http_410_gone")
    assert notif_cnt >= 2  # M4 in-app notifications completely untouched!

    # Owner deliveries audit endpoint works
    delivs = client.get("/api/v2/push/deliveries", headers=headers_a)
    assert delivs.status_code == 200 and delivs.json()["total"] >= 2

    # Stale 'sending' recovery test
    from v2.push_dispatcher import recover_stale_sending
    with sf() as db:
        first_did = delivs.json()["deliveries"][0]["delivery_id"]
        db.execute(
            sqlalchemy.text("UPDATE push_deliveries SET status='sending', attempt_count=1, updated_at_utc=:ts WHERE id=:did"),
            {"ts": after_quiet - timedelta(hours=1), "did": first_did},
        )
        db.commit()
        assert recover_stale_sending(db, after_quiet, stale_seconds=300, max_attempts=3) == 1
        new_st = db.execute(
            sqlalchemy.text("SELECT status FROM push_deliveries WHERE id=:did"),
            {"did": first_did},
        ).scalar_one()
        assert new_st == "retry_pending"


def test_frozen_v1_contract_and_model_hashes(m5_env):
    client, _u, _sf, _ak, _vpub, _vpriv, _fk = m5_env
    oas = client.get("/openapi.json").json()
    assert oas["info"]["version"] == "1.4.0"
    assert set(oas["paths"].keys()) == EXPECTED_V1_PATHS

    for path, expected in EXPECTED_MODEL_HASHES.items():
        assert hashlib.sha256(path.read_bytes()).hexdigest() == expected
