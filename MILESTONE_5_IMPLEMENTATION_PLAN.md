# SeasonShield Backend V2 — Milestone 5 Implementation Plan (FINAL PRE-IMPLEMENTATION)

> **Milestone:** Milestone 5 of 6 — Browser Web Push Notifications (**Option 2 Approved: `pywebpush==2.5.0`**)
> **Mode:** **PLANNING & SECURITY REVIEW ONLY** — zero implementation files modified, zero project virtual environments modified, zero files staged or committed.
> **Approved Baselines:** `backend-v1.0.0` (`17d95486eb390bb8c2508d97b474b2e6b0c65976`) · M1 (`7001eba`) · M2 (`e8961f5`) · M3 (`0acf078`) · M4 (`475d23e4c906b2cb05f6b0f53773e2f8d48d75b6`)
> **Date:** `2026-12-19`

---

## 1. Dependency Compatibility Verification Results (Isolated Temp Python 3.12.14 Venv)

Verified in an **isolated temporary venv** (`scratch/m5_pywebpush_probe`) — neither `.venv`, `.venv-ml`, nor `backend/requirements-v2.txt` was modified.

### 1.1 Exact Resolved & Installed Versions
| Package | Temp Venv Version | Existing `.venv-ml` Version | Downgrade Required? |
|---|---|---|---|
| `pywebpush` | **`2.5.0`** | not installed | No (new) |
| `py-vapid` | **`1.9.6`** | not installed | No (new) |
| `http-ece` | **`1.2.3`** | not installed | No (new) |
| `aiohttp` | **`3.14.5`** | not installed | No (new transitive) |
| `cryptography` | **`51.0.1`** | `51.0.1` | **No — exact match!** |
| `requests` | **`2.34.2`** | `2.34.2` | **No — exact match!** |
| `urllib3` | **`2.8.1`** | `2.8.1` | **No — exact match!** |
| `certifi` | **`2026.11.20`** | `2026.11.20` | **No — exact match!** |
| `charset-normalizer` | **`3.5.3`** | `3.5.3` | **No — exact match!** |
| `idna` | **`3.22`** | `3.22` | **No — exact match!** |
| `cffi` | **`2.1.1`** | `2.1.1` | **No — exact match!** |
| `pycparser` | **`3.12`** | `3.12` | **No — exact match!** |

### 1.2 Upstream Dependency Declarations Inspected
- `pywebpush==2.5.0`: `['aiohttp', 'cryptography>=47.0.0', 'http-ece>=1.1.0', 'requests>=2.21.0', 'py-vapid>=1.7.0']`
- `py-vapid==1.9.6`: `['cryptography>=46']`
- `http-ece==1.2.3`: `['cryptography>=46.0.1']`

### 1.3 Empirical Crypto & Behavior Tests (All PASSED)
- **VAPID ES256 signing (`py_vapid.Vapid.sign`):** `PASS` → returned `['Authorization']` starting with `'vapid t='`.
- **`aes128gcm` encryption/decryption (`http_ece.encrypt` / `decrypt`):** `PASS` → round-trip matched plaintext identically (`CT_LEN: 132` bytes for 28-byte payload).
- **Critical security finding inspected in `pywebpush.WebPusher.send`:**
  - `SEND_ALLOW_REDIRECTS_PRESENT: False`! `WebPusher.send()` calls `self.mod_or_session.post(..., timeout=timeout)` **without** `allow_redirects=False` — meaning standard `requests` follows `3xx` redirects by default!
  - **Mandatory mitigation:** Pass a hardened `requests.Session` subclass to `webpush(..., requests_session=...)` that **always forces `allow_redirects=False`** and rejects any `3xx` response as terminal failure (`status="failed"`, `last_error_code="redirect_blocked"`).

### 1.4 Exact Pins to Add to `backend/requirements-v2.txt` (On Implementation Approval)
```text
pywebpush==2.5.0
py-vapid==1.9.6
http-ece==1.2.3
```
*(Do **not** install into `.venv` Python 3.14; `.venv-ml` only. Also note `pywebpush` pulls `aiohttp==3.14.5` + `typing-extensions==4.16.0` cleanly with zero conflicts.)*

---

## 2. Current Architecture Findings (Verified Against Repository)

- **M4 source of truth (UNCHANGED):**
  - `alerts` (`uq_alerts_dedup_sev_bucket`), `notifications` (`uq_notifications_user_alert`), `notification_preferences` (`allow_mute_critical=False` default).
  - `persist_farm_alerts()` → `create_notification_for_alert()` (`backend/v2/notification_service.py`).
  - `backend/v2/router_m4.py` (8 owner JWT routes + 2 fail-closed `X-Admin-Key` routes).
  - **M4 files remain completely untouched** (`alert_engine_v2.py`, `notification_service.py`, `reassessment_runner.py`, `router_m4.py`, `schemas_m4.py`, `0003_milestone4_automation.py`).
- **Actual migration directory:** `backend/v2/migrations/versions/` (`0001`, `0002`, `0003`). Next revision: **`0004_milestone5_web_push.py`**.
- **No frontend exists in repo:** Zero `frontend/` directory, Service Worker (`sw.js`), PWA manifest, or browser Notification API code.
- **Auth & CORS:** Bearer `HS256` JWT (no cookies → natural CSRF mitigation); strict `ALLOWED_ORIGINS` allowlist on `v2_api` in `backend/app_v2.py`.

---

## 3. M5 Architecture & Decoupled Outbox Flow

> **Architectural Guarantee:** M4 `notifications` rows remain the **single source of truth**. Push failures, timeouts, missing VAPID keys, or provider outages **never** invalidate, roll back, or block M4 in-app notifications.

```mermaid
flowchart TD
    M4["M4 Alert Engine & notification_service.py [UNTOUCHED]"] --> NOTIF[("notifications [SOURCE OF TRUTH]")]
    NOTIF --> ENQ["push_dispatcher.py: idempotent outbox enqueue"]
    SUBS[("push_subscriptions [Fernet/MultiFernet encrypted]")] --> ENQ
    PREFS[("notification_preferences [IST quiet hours + critical override]")] --> ENQ
    ENQ --> DEL[("push_deliveries [UNIQUE notification_id, subscription_id]")]

    CLI["CLI / Cron: python -m v2.push_dispatcher"] --> LOCK["Reuse M4 job_locks (lock_name='web_push_dispatch')"]
    API_TRIG["POST /api/v2/push/dispatch (X-Admin-Key)"] --> LOCK
    LOCK --> GUARD["SSRF Check: HTTPS + Host Allowlist + DNS IP Validation"]
    GUARD --> SEND["pywebpush 2.5.0 + Hardened Session (allow_redirects=False, timeout)"]
    SEND -->|"200 / 201 / 202"| SENT["status = sent"]
    SEND -->|"3xx Redirect"| REDIR["BLOCKED -> status = failed (redirect_blocked)"]
    SEND -->|"404 / 410 Gone"| EXP["Deactivate subscription + status = expired"]
    SEND -->|"429 / 5xx / timeout"| RETRY["Bounded backoff (60s -> 300s -> 900s, max 3) -> retry or failed"]
    SEND -->|"400 / 401 / 403"| TERM["Terminal status = failed (no retry loop)"]

    BROWSER["Future Figma Frontend (HTTPS + Service Worker)"] -->|"GET /api/v2/push/vapid-public-key"| API["router_m5.py"]
    BROWSER -->|"POST /api/v2/push/subscriptions (JWT)"| API
    SEND -. "Web Push Protocol (HTTPS, <=4 KB)" .-> BROWSER
```

### Scope Separation
| Scope | Items |
|---|---|
| **Backend now** | Alembic `0004`, encrypted `push_subscriptions` & `push_deliveries`, VAPID + `MultiFernet` config (fail-closed), 6 additive `/api/v2/push/*` routes, `web_push_service.py` (DNS/IP SSRF guard, `allow_redirects=False` session, `pywebpush 2.5.0`), `push_dispatcher.py` (transactional outbox, IST quiet hours, `CRITICAL` bypass, `404`/`410` cleanup, bounded retries, M4 `job_locks`), unit/mocked/TCP tests. |
| **Future Figma frontend** | User-gesture permission prompt, `manifest.json`, `sw.js` registration, `pushManager.subscribe()`, `POST /api/v2/push/subscriptions`, notification display/click handling, unsubscribe UI. |
| **Real browser / HTTPS** | Live end-to-end delivery to Chrome/Firefox/Edge/Safari push providers (never claimed complete without a real browser test). |

---

## 4. Database Schema & Migration (`backend/v2/migrations/versions/0004_milestone5_web_push.py`)

Reversible (`down_revision = "0003_milestone4_automation"`), `render_as_batch=True` on SQLite:

### 4.1 `push_subscriptions`
- `id (String(36) PK)`
- `user_id (String(36) FK users.id CASCADE, indexed)`
- `endpoint_hash (String(64) UNIQUE NOT NULL)` — `sha256(normalized_endpoint)` (uniqueness without plaintext endpoint indexing)
- `endpoint_enc (Text NOT NULL)` — Fernet/MultiFernet-encrypted full endpoint URL
- `p256dh_enc (Text NOT NULL)` — Fernet/MultiFernet-encrypted P-256 ECDH public key
- `auth_enc (Text NOT NULL)` — Fernet/MultiFernet-encrypted 16-byte auth secret
- `endpoint_host (String(120) NOT NULL)` — allowlisted hostname only (safe for diagnostics/UI)
- `key_version (String(16) NOT NULL default 'k1')` — tracks active Fernet encryption key rotation metadata
- `user_agent (String(180) nullable)`
- `active (Boolean NOT NULL default True)`
- `deactivated_reason (String(64) nullable)` — `http_410_gone | http_404 | max_failures | user_deleted`
- `failure_count (Integer NOT NULL default 0)`
- `last_success_at_utc (DateTime(tz) nullable)`, `created_at_utc`, `updated_at_utc`
- *Indexes/Constraints:* `UNIQUE(endpoint_hash)`, `INDEX(user_id, active)`.

### 4.2 `push_deliveries`
- `id (String(36) PK)`
- `notification_id (String(36) FK notifications.id CASCADE)`
- `subscription_id (String(36) FK push_subscriptions.id CASCADE)`
- `user_id (String(36) FK users.id CASCADE, indexed)`
- `status (String(24) NOT NULL)` — `queued | sending | sent | retry_pending | failed | expired | deferred_quiet_hours`
- `attempt_count (Integer NOT NULL default 0)`
- `next_retry_at_utc (DateTime(tz) nullable)`
- `http_status (Integer nullable)`
- `last_error_code (String(80) nullable)` — sanitized code only (never raw endpoint, keys, or exception text containing URLs!)
- `sent_at_utc (DateTime(tz) nullable)`, `created_at_utc`, `updated_at_utc`
- *Indexes/Constraints:* **`UNIQUE(notification_id, subscription_id)`**, `INDEX(status, next_retry_at_utc)`.

---

## 5. Refined Security Controls (All Step-2 Items Resolved)

1. **SSRF Protection (Allowlist + DNS Resolution + IP Rejection):**
   - Require `https://` scheme; reject embedded credentials (`user:pass@host`), fragments, and non-`443` ports.
   - Require exact/suffix hostname match against allowlisted push origins:
     - `fcm.googleapis.com`
     - `android.googleapis.com`
     - `updates.push.services.mozilla.com`
     - `*.notify.windows.com`
     - `web.push.apple.com`
   - **Pre-flight DNS validation (`socket.getaddrinfo`):** Resolve **every** returned IPv4/IPv6 address and **reject** the request if *any* resolved address is `is_private`, `is_loopback`, `is_link_local`, `is_multicast`, `is_reserved`, or `is_unspecified` (blocks DNS rebinding / metadata endpoints like `169.254.169.254`, `127.0.0.1`, `::1`, `10.0.0.0/8`, `fc00::/7`).
   - Re-validate DNS at **both** registration time (reject invalid host/IP format) **and** dispatch time (blocks delayed DNS rebinding). Note: DNS rebinding between `getaddrinfo` and TCP connect can be further narrowed via connection-pool socket hook in prod proxy/egress firewall.
2. **Redirect Handling:**
   - Custom `requests.Session` subclass passed into `pywebpush.webpush()` enforces **`allow_redirects=False`** on every request (fixing `pywebpush 2.5.0`'s default redirect-following gap!).
   - Any `300–399` response is treated as terminal failure (`status="failed"`, `last_error_code="redirect_blocked"`), never followed.
3. **Fernet Key Storage, Backup & Rotation (`MultiFernet`):**
   - Support `PUSH_ENCRYPTION_KEYS` (comma-separated Fernet keys, **newest first**) with fallback to single `PUSH_ENCRYPTION_KEY`.
   - Use `cryptography.fernet.MultiFernet`: encrypts new/updated rows with key #1, decrypts historical rows with any listed key during rotation.
   - Provide rotation runbook note: keep previous key(s) in `PUSH_ENCRYPTION_KEYS` while re-encrypting rows, back up keys offline in a secret manager (losing the Fernet key renders stored subscriptions permanently unreadable — requiring users to re-subscribe).
   - Never hardcode, never commit, never log any key.
4. **Endpoint Uniqueness & Cross-User Conflicts:**
   - `UNIQUE(endpoint_hash)` (`sha256(normalized_endpoint)`).
   - Same owner re-registering same endpoint → idempotent `200 OK` key refresh & reactivation.
   - Different owner registering an existing `endpoint_hash` → **`409 Conflict`** (never steals another user's subscription; device owner must unsubscribe first).
5. **Push Delivery Idempotency & Transactional Outbox:**
   - Enqueue inserts into `push_deliveries` guarded by `UNIQUE(notification_id, subscription_id)` (savepoint `IntegrityError` skip).
   - Claim each due row atomically (`UPDATE push_deliveries SET status='sending', attempt_count=attempt_count+1, updated_at_utc=:now WHERE id=:id AND status IN ('queued','retry_pending','deferred_quiet_hours')`) and **commit before outbound HTTP** so crashed/concurrent workers cannot double-send silently.
   - On startup/dispatch, rows stuck in `status='sending'` older than `V2_PUSH_STALE_SENDING_SECONDS` (e.g. `300s`) transition safely to `retry_pending` (up to `max_attempts`) or `failed`.
   - Commit terminal outcome immediately after HTTP call.
6. **Retry Limits & Terminal Failure States:**
   - Transient (`429`, `5xx`, timeout, connection error): backoff `60s → 300s → 900s` up to `V2_PUSH_MAX_ATTEMPTS=3` (then terminal `status="failed"`).
   - Invalid subscription (`404`, `410 Gone`): terminal `status="expired"` + immediately deactivate `push_subscriptions` (`active=False`, `deactivated_reason`).
   - Non-transient (`3xx`, `400`, `401`, `403`, payload too large `413`): terminal `status="failed"` immediately (no retry storm).
   - Consecutive subscription failures `>= 10`: auto-deactivate (`deactivated_reason="max_failures"`).
7. **Zero Secret / Endpoint Leakage in Logs & APIs:**
   - Structured JSON logs emit only `delivery_id`, `notification_id`, `subscription_id`, `endpoint_host`, `status`, `http_status`, `error_code` — **never** full `endpoint`, `p256dh`, `auth`, `VAPID_PRIVATE_KEY`, or Fernet keys.
   - API responses return only `subscription_id`, `endpoint_host`, `user_agent`, `active`, timestamps, and counters.
8. **Critical-Alert Delivery Behavior:**
   - M4 `CRITICAL` override (`critical_override_applied=True`) is honored identically.
   - `CRITICAL` notifications **bypass IST quiet hours** unless the user explicitly set `allow_mute_critical=True` in M4 preferences.
   - Transient failures for `CRITICAL` alerts still obey bounded retry limits (no infinite loops).
9. **Concurrent Dispatch Worker Protection:**
   - Reuses M4's portable CAS `acquire_lease` / `renew_lease` / `release_lease` on `job_locks` (`lock_name="web_push_dispatch"`), returning `skipped_locked` / HTTP `409` when another dispatcher holds the active lease.
10. **Fail-Closed Configuration:**
    - If any of `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT`, or `PUSH_ENCRYPTION_KEY(S)` is missing or invalid, `GET /vapid-public-key`, `POST /subscriptions`, and `POST /dispatch` return `503 Service Unavailable`. M1–M4 stay 100% unaffected.

---

## 6. API Endpoints (`backend/v2/router_m5.py` Under `/api/v2/push/*`)

| Method & Route | Auth | Summary |
|---|---|---|
| `GET /api/v2/push/vapid-public-key` | Public | `200 {public_key, enabled: true}` or `503` fail-closed. Never returns private key. |
| `POST /api/v2/push/subscriptions` | Bearer JWT | Validates HTTPS + allowlist + DNS IP + base64url key lengths (`p256dh` = 65 bytes, `auth` = 16 bytes). `201` new / `200` same-owner refresh / `409` other-owner conflict / `400` SSRF rejected / `503` unconfigured. |
| `GET /api/v2/push/subscriptions` | Bearer JWT | Lists caller's devices (`subscription_id`, `endpoint_host`, `user_agent`, `active`, `failure_count`, `last_success_at_utc`). Zero secrets. |
| `DELETE /api/v2/push/subscriptions/{id}` | Bearer JWT (owner) | Deletes caller's subscription (`403` IDOR, `404` missing). |
| `GET /api/v2/push/deliveries` | Bearer JWT (owner) | Paginated delivery audit (`status?`, `notification_id?`, `limit<=50`, `offset=0`). |
| `POST /api/v2/push/dispatch` | `X-Admin-Key` | Fail-closed admin trigger `{dry_run=false, limit=100}`. Uses `web_push_dispatch` lease lock (`409` if busy). |

---

## 7. Exact Files Expected on Implementation Approval
- **New:**
  - `backend/v2/migrations/versions/0004_milestone5_web_push.py`
  - `backend/v2/web_push_service.py`
  - `backend/v2/push_dispatcher.py`
  - `backend/v2/schemas_m5.py`
  - `backend/v2/router_m5.py`
  - `backend/tests/test_v2/test_milestone5.py`
  - `MILESTONE_5_COMPLETION_REPORT.md`, `MILESTONE_5_FINAL_VERIFICATION_REPORT.md`
- **Minimal additive edits:**
  - `backend/requirements-v2.txt` (`+3` pins: `pywebpush==2.5.0`, `py-vapid==1.9.6`, `http-ece==1.2.3`)
  - `backend/v2/config.py` (VAPID, `MultiFernet`, push retry/timeout/stale-sending env getters)
  - `backend/v2/db/models.py` (append `PushSubscription`, `PushDelivery`)
  - `backend/app_v2.py` (`+2` lines to mount `router_m5`)
- **Untouched:** `backend/main.py`, `backend/services/*`, all datasets, all ML models & hashes, all M1–M4 files & migrations (`0001–0003`), pre-existing tests, `.venv` (Python 3.14).

---

## 8. Remaining Risks & Deployment Notes
1. **No frontend / real browser yet:** Backend tests verify crypto, SSRF, redirects, outbox, retries, cleanup, and API contracts with mocked transport. Real FCM/Autopush/WNS/APNs E2E delivery remains unverified until the Figma-generated frontend + HTTPS origin exist.
2. **DNS TOCTOU window:** Pre-flight DNS validation blocks known private/loopback/link-local hosts; production deployments should also block egress to RFC1918/metadata CIDRs at the firewall/VPC level.
3. **Key loss risk:** Losing `PUSH_ENCRYPTION_KEYS` invalidates stored encrypted subscriptions (users must re-subscribe). Store keys in a secret manager with offline backup.
4. **Estimated backend effort:** **`~2.3–2.5` dev days** (unchanged).

---

*Ready for final explicit approval to install `pywebpush==2.5.0` (+ deps) into `.venv-ml` and begin Milestone 5 backend implementation.*
