"""Milestone 5: Browser Web Push service (pywebpush 2.5.0 + MultiFernet + SSRF guard).

Security controls enforced:
- HTTPS-only endpoints; rejects embedded credentials, fragments, and non-443 ports.
- Strict allowlist of official browser push service hosts.
- Pre-flight DNS resolution rejecting private/loopback/link-local/multicast/
  reserved/unspecified IPv4 & IPv6 addresses at BOTH registration and dispatch time.
  NOTE: Pre-flight DNS checks reduce but cannot completely eliminate DNS rebinding
  TOCTOU windows; production deployments should also block RFC1918/metadata egress
  at the network/firewall layer.
- Hardened requests.Session subclass ALWAYS forcing allow_redirects=False
  (mitigates pywebpush 2.5.0's default redirect-following behavior); all 3xx
  responses are rejected as terminal failures ('redirect_blocked').
- Fernet/MultiFernet encryption at rest for endpoint, p256dh, and auth.
- Zero logging or echoing of plaintext endpoints, keys, or VAPID private keys.
- Fails closed when VAPID or Fernet configuration is missing/invalid.
"""

from __future__ import annotations

import base64
import hashlib
import ipaddress
import socket
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import urlparse

import requests
from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from py_vapid import Vapid
from pywebpush import WebPushException, webpush

from v2.config import (
    get_push_encryption_key_version,
    get_push_encryption_keys,
    get_push_timeout_seconds,
    get_vapid_private_key,
    get_vapid_public_key,
    get_vapid_subject,
)

ALLOWED_EXACT_PUSH_HOSTS = frozenset({
    "fcm.googleapis.com",
    "android.googleapis.com",
    "updates.push.services.mozilla.com",
    "web.push.apple.com",
})
ALLOWED_SUFFIX_PUSH_HOSTS = (
    ".notify.windows.com",
)
MAX_PAYLOAD_BYTES = 3800  # stay safely under 4 KB RFC 8291 ceiling


class WebPushConfigError(RuntimeError):
    """Raised when required VAPID or Fernet encryption configuration is missing/invalid."""


class EndpointValidationError(ValueError):
    """Raised when a push subscription endpoint or key fails security validation."""


class _NoRedirectSession(requests.Session):
    """requests.Session subclass that ALWAYS disables HTTP redirects (anti-SSRF)."""

    def request(self, method, url, *args, **kwargs):
        kwargs["allow_redirects"] = False
        return super().request(method, url, *args, **kwargs)


def _b64url_decode_strict(value: str, label: str) -> bytes:
    if not isinstance(value, str) or not value.strip():
        raise EndpointValidationError(f"{label} must be a non-empty base64url string.")
    cleaned = value.strip()
    padding = "=" * ((4 - len(cleaned) % 4) % 4)
    try:
        return base64.urlsafe_b64decode((cleaned + padding).encode("ascii"))
    except Exception as exc:
        raise EndpointValidationError(f"{label} is not valid base64url.") from exc


def validate_subscription_keys(p256dh: str, auth: str) -> None:
    """Validate Web Push ECDH P-256 public key (65 bytes) and auth secret (16 bytes)."""
    pub_bytes = _b64url_decode_strict(p256dh, "keys.p256dh")
    if len(pub_bytes) != 65 or pub_bytes[0] != 0x04:
        raise EndpointValidationError(
            "keys.p256dh must decode to a 65-byte uncompressed P-256 public key."
        )
    auth_bytes = _b64url_decode_strict(auth, "keys.auth")
    if len(auth_bytes) != 16:
        raise EndpointValidationError("keys.auth must decode to a 16-byte authentication secret.")


def is_allowed_push_host(hostname: str) -> bool:
    host = hostname.strip().lower().rstrip(".")
    if not host:
        return False
    if host in ALLOWED_EXACT_PUSH_HOSTS:
        return True
    return any(host.endswith(suffix) and len(host) > len(suffix) for suffix in ALLOWED_SUFFIX_PUSH_HOSTS)


def _assert_public_ips(hostname: str, resolver: Callable[..., list[Any]] | None = None) -> None:
    """Resolve hostname and reject private, loopback, link-local, multicast, reserved, or unspecified IPs.

    NOTE: Pre-flight DNS validation alone does not completely eliminate DNS rebinding
    TOCTOU races; pair with network/egress firewall blocks in production.
    """
    resolve_fn = resolver or socket.getaddrinfo
    try:
        infos = resolve_fn(hostname, 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise EndpointValidationError("Push endpoint host could not be resolved.") from exc
    if not infos:
        raise EndpointValidationError("Push endpoint host resolved to no addresses.")

    for entry in infos:
        ip_str = entry[4][0]
        try:
            ip_obj = ipaddress.ip_address(ip_str)
        except ValueError as exc:
            raise EndpointValidationError("Push endpoint resolved to an invalid IP address.") from exc
        if (
            ip_obj.is_private
            or ip_obj.is_loopback
            or ip_obj.is_link_local
            or ip_obj.is_multicast
            or ip_obj.is_reserved
            or ip_obj.is_unspecified
        ):
            raise EndpointValidationError(
                "Push endpoint resolved to a disallowed non-public IP address."
            )


def validate_push_endpoint(
    endpoint: str,
    *,
    check_dns: bool = True,
    dns_resolver: Callable[..., list[Any]] | None = None,
) -> tuple[str, str]:
    """Validate push endpoint URL and return (normalized_endpoint, endpoint_host)."""
    if not isinstance(endpoint, str) or not endpoint.strip():
        raise EndpointValidationError("Push endpoint is required.")
    raw = endpoint.strip()
    if len(raw) > 2048:
        raise EndpointValidationError("Push endpoint exceeds maximum allowed length.")

    parsed = urlparse(raw)
    if parsed.scheme.lower() != "https":
        raise EndpointValidationError("Push endpoint must use HTTPS.")
    if parsed.username or parsed.password:
        raise EndpointValidationError("Push endpoint must not contain embedded credentials.")
    if parsed.fragment:
        raise EndpointValidationError("Push endpoint must not contain a URL fragment.")
    if parsed.port not in (None, 443):
        raise EndpointValidationError("Push endpoint must use standard HTTPS port 443.")

    host = (parsed.hostname or "").strip().lower().rstrip(".")
    # Reject raw IP literals unconditionally
    try:
        ipaddress.ip_address(host)
        raise EndpointValidationError("Push endpoint must use an allowlisted hostname, not an IP literal.")
    except ValueError:
        pass

    if not is_allowed_push_host(host):
        raise EndpointValidationError(
            "Push endpoint host is not in the approved browser push service allowlist."
        )

    if check_dns:
        _assert_public_ips(host, resolver=dns_resolver)

    return raw, host


def hash_endpoint(normalized_endpoint: str) -> str:
    return hashlib.sha256(normalized_endpoint.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# MultiFernet Encryption & Configuration Validation
# ---------------------------------------------------------------------------


def get_multi_fernet() -> MultiFernet:
    raw_keys = get_push_encryption_keys()
    if not raw_keys:
        raise WebPushConfigError("PUSH_ENCRYPTION_KEY or PUSH_ENCRYPTION_KEYS must be set.")
    try:
        fernets = [Fernet(k.encode("ascii")) for k in raw_keys]
    except Exception as exc:
        raise WebPushConfigError("Invalid Fernet key in PUSH_ENCRYPTION_KEYS.") from exc
    return MultiFernet(fernets)


def get_vapid_config() -> tuple[str, str, str]:
    pub = get_vapid_public_key()
    priv = get_vapid_private_key()
    sub = get_vapid_subject()
    if not pub or not priv or not sub:
        raise WebPushConfigError(
            "VAPID_PUBLIC_KEY, VAPID_PRIVATE_KEY, and valid VAPID_SUBJECT must all be configured."
        )
    # Validate public key shape (65 bytes uncompressed P-256)
    try:
        pub_bytes = _b64url_decode_strict(pub, "VAPID_PUBLIC_KEY")
    except EndpointValidationError as exc:
        raise WebPushConfigError(str(exc)) from exc
    if len(pub_bytes) != 65 or pub_bytes[0] != 0x04:
        raise WebPushConfigError("VAPID_PUBLIC_KEY must be a base64url 65-byte uncompressed P-256 key.")
    return pub, priv, sub


def is_web_push_configured() -> bool:
    try:
        get_vapid_config()
        get_multi_fernet()
        return True
    except WebPushConfigError:
        return False


def encrypt_secret(plaintext: str, mf: MultiFernet | None = None) -> str:
    cipher = mf or get_multi_fernet()
    return cipher.encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_secret(ciphertext: str, mf: MultiFernet | None = None) -> str:
    cipher = mf or get_multi_fernet()
    try:
        return cipher.decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise WebPushConfigError("Failed to decrypt stored push subscription secret.") from exc


def rotate_encrypted_secret(ciphertext: str, mf: MultiFernet | None = None) -> str:
    """Re-encrypt ciphertext under the newest primary Fernet key."""
    cipher = mf or get_multi_fernet()
    try:
        return cipher.rotate(ciphertext.encode("ascii")).decode("ascii")
    except InvalidToken as exc:
        raise WebPushConfigError("Failed to rotate encrypted push subscription secret.") from exc


def current_key_version() -> str:
    return get_push_encryption_key_version()


# ---------------------------------------------------------------------------
# Hardened Web Push Delivery (pywebpush 2.5.0)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PushSendResult:
    outcome: str  # sent | expired | retryable | failed
    http_status: int | None
    error_code: str | None


def _build_vapid_aud(endpoint: str) -> str:
    parsed = urlparse(endpoint)
    return f"https://{parsed.hostname}"


def _classify_http_status(status_code: int) -> PushSendResult:
    if status_code in (200, 201, 202):
        return PushSendResult("sent", status_code, None)
    if 300 <= status_code < 400:
        return PushSendResult("failed", status_code, "redirect_blocked")
    if status_code == 410:
        return PushSendResult("expired", status_code, "http_410_gone")
    if status_code == 404:
        return PushSendResult("expired", status_code, "http_404")
    if status_code == 429 or 500 <= status_code < 600:
        return PushSendResult("retryable", status_code, f"http_{status_code}")
    return PushSendResult("failed", status_code, f"http_{status_code}")


def send_web_push(
    endpoint: str,
    p256dh: str,
    auth: str,
    payload_json: str,
    *,
    ttl_seconds: int = 3600,
    timeout_seconds: int | None = None,
    dns_resolver: Callable[..., list[Any]] | None = None,
    session_factory: Callable[[], requests.Session] | None = None,
) -> PushSendResult:
    """Validate endpoint (incl. DNS), sign VAPID, encrypt aes128gcm, send with redirects OFF."""
    payload_bytes = payload_json.encode("utf-8")
    if len(payload_bytes) > MAX_PAYLOAD_BYTES:
        return PushSendResult("failed", None, "payload_too_large")

    try:
        norm_endpoint, _host = validate_push_endpoint(
            endpoint, check_dns=True, dns_resolver=dns_resolver
        )
        validate_subscription_keys(p256dh, auth)
    except EndpointValidationError:
        return PushSendResult("failed", None, "endpoint_validation_failed")

    try:
        _pub, priv, subject = get_vapid_config()
    except WebPushConfigError:
        return PushSendResult("failed", None, "vapid_not_configured")

    timeout = timeout_seconds if timeout_seconds is not None else get_push_timeout_seconds()
    claims = {"sub": subject, "aud": _build_vapid_aud(norm_endpoint)}
    sub_info = {
        "endpoint": norm_endpoint,
        "keys": {"p256dh": p256dh, "auth": auth},
    }
    session = session_factory() if session_factory is not None else _NoRedirectSession()

    try:
        resp = webpush(
            subscription_info=sub_info,
            data=payload_json,
            vapid_private_key=priv,
            vapid_claims=claims,
            content_encoding="aes128gcm",
            timeout=timeout,
            ttl=ttl_seconds,
            requests_session=session,
        )
        status_code = getattr(resp, "status_code", None)
        if status_code is None:
            return PushSendResult("failed", None, "unexpected_response")
        return _classify_http_status(int(status_code))
    except WebPushException as exc:
        resp = getattr(exc, "response", None)
        code = getattr(resp, "status_code", None) if resp is not None else None
        if code is not None:
            return _classify_http_status(int(code))
        return PushSendResult("retryable", None, "webpush_exception")
    except (requests.Timeout, requests.ConnectionError):
        return PushSendResult("retryable", None, "network_timeout_or_error")
    except Exception:
        return PushSendResult("failed", None, "send_unexpected_error")
    finally:
        if session_factory is None:
            session.close()


def verify_vapid_signing_self_check(private_key_str: str) -> bool:
    """Helper validating that a configured VAPID private key can sign an ES256 header."""
    v = Vapid.from_string(private_key_str)
    hdr = v.sign({"aud": "https://fcm.googleapis.com", "sub": "mailto:check@example.com"})
    return isinstance(hdr, dict) and hdr.get("Authorization", "").startswith("vapid t=")
