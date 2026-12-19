# SeasonShield — Milestone 5 Completion Report (Backend Web Push, Option 2)

> **Scope:** Milestone 5 of 6 — Browser Web Push Notifications (`pywebpush==2.5.0`, `py-vapid==1.9.6`, `http-ece==1.2.3`)
> **Date:** `2026-12-19`
> **Approved Baselines:** `backend-v1.0.0` (`17d9548`) · M1 (`7001eba`) · M2 (`e8961f5`) · M3 (`0acf078`) · M4 (`475d23e`)
> **Git Status:** Unstaged & uncommitted (awaiting user review). Real browser E2E push delivery is **NOT** claimed verified (requires the future Figma frontend, HTTPS origin, and live push provider).

---

## 1. Delivered Backend Capabilities

1. **Dependencies Installed (`.venv-ml` ONLY — zero downgrades)**
   - `backend/requirements-v2.txt` pinned: `pywebpush==2.5.0`, `py-vapid==1.9.6`, `http-ece==1.2.3`.
   - Transitive installed: `aiohttp==3.14.5`, `aiohappyeyeballs==2.7.1`, `aiosignal==1.4.0`, `attrs==26.1.0`, `frozenlist==1.8.0`, `multidict==7.3.0`, `propcache==0.5.4`, `yarl==1.25.1`.
   - Existing `cryptography==51.0.1`, `requests==2.34.2`, `urllib3==2.8.1`, `certifi==2026.11.20`, `charset-normalizer==3.5.3`, `idna==3.22`, `cffi==2.1.1`, `pycparser==3.12` remained **unchanged**. `.venv` (Python 3.14.7) was **not modified**.

2. **Database Schema & Reversible Migration (`backend/v2/migrations/versions/0004_milestone5_web_push.py`)**
   - `push_subscriptions`: `endpoint_hash` (`UNIQUE`), Fernet/MultiFernet-encrypted `endpoint_enc`, `p256dh_enc`, `auth_enc`, safe `endpoint_host`, `key_version`, `active`, `deactivated_reason`, `failure_count`, `last_success_at_utc`.
   - `push_deliveries`: `UNIQUE(notification_id, subscription_id)`, `status` (`queued|sending|sent|retry_pending|failed|expired|deferred_quiet_hours`), `attempt_count`, `next_retry_at_utc`, `http_status`, `last_error_code`, `sent_at_utc`.
   - Dev DB upgraded `0003 → 0004`: all **`16`** tables present, **`10,455` `villages_lgd` rows preserved**.

3. **Security & Protocol Service (`backend/v2/web_push_service.py`)**
   - **HTTPS-only & strict allowlist:** `fcm.googleapis.com`, `android.googleapis.com`, `updates.push.services.mozilla.com`, `*.notify.windows.com`, `web.push.apple.com`; rejects embedded credentials, fragments, non-`443` ports, and IP literals.
   - **Pre-flight DNS validation:** `socket.getaddrinfo` checks all returned IPv4/IPv6 addresses at **both** registration and dispatch, rejecting private, loopback, link-local, multicast, reserved, and unspecified IPs.
   - **Explicit DNS rebinding disclaimer:** Pre-flight DNS validation reduces but does **not** completely eliminate DNS rebinding TOCTOU windows; production deployments should also block RFC1918/metadata egress at the firewall/VPC layer.
   - **Hardened `_NoRedirectSession`:** Forces `allow_redirects=False` on every `pywebpush 2.5.0` request (fixing `pywebpush`'s default redirect-following behavior); all `3xx` responses become terminal `failed` (`redirect_blocked`).
   - **Encryption & Rotation:** `MultiFernet` via `PUSH_ENCRYPTION_KEYS` (comma-separated, newest first; falls back to `PUSH_ENCRYPTION_KEY`) + `key_version` metadata.
   - **Fail-closed config:** Returns `503` cleanly when VAPID or Fernet keys are missing/invalid. Zero logging or returning of plaintext endpoints, keys, or VAPID private keys.

4. **Decoupled Transactional Outbox Dispatcher (`backend/v2/push_dispatcher.py`)**
   - M4 `notifications` stays the single source of truth (**never mutated**). Push outages never affect in-app alerts.
   - Reuses M4 `job_locks` (`lock_name="web_push_dispatch"`).
   - Atomic `status='sending'` claim committed before outbound HTTP (zero DB lock held during network I/O).
   - Stale-`sending` crash recovery (`> V2_PUSH_STALE_SENDING_SECONDS`, default `300s`).
   - IST quiet-hours deferral with M4 `CRITICAL` bypass unless `allow_mute_critical=True`.
   - Bounded retries (`60s → 300s → 900s`, max `V2_PUSH_MAX_ATTEMPTS=3`), immediate `404`/`410 Gone` subscription deactivation, non-transient `3xx`/`400`/`401`/`403`/`413` terminal failure, auto-deactivate after `10` consecutive failures.
   - CLI/cron-compatible: `.venv-ml\Scripts\python.exe -m v2.push_dispatcher [--dry-run] [--limit 100]`.

5. **6 Additive API Routes (`backend/v2/router_m5.py`, mounted via `+2` lines in `backend/app_v2.py`)**
   - `GET /api/v2/push/vapid-public-key` (public, `503` fail-closed)
   - `POST /api/v2/push/subscriptions` (Bearer JWT; `201` new / `200` same-owner refresh / `409` cross-user conflict / `400` SSRF)
   - `GET /api/v2/push/subscriptions` (Bearer JWT; masked `endpoint_host` only)
   - `DELETE /api/v2/push/subscriptions/{subscription_id}` (Bearer JWT owner; `403` IDOR)
   - `GET /api/v2/push/deliveries` (Bearer JWT owner audit)
   - `POST /api/v2/push/dispatch` (fail-closed `X-Admin-Key`)

---

## 2. Exact Files Changed & Created

### Modified (strictly approved integration points, `+136` lines, `0` deletions)
- `backend/app_v2.py` (`+2` lines)
- `backend/requirements-v2.txt` (`+4` lines)
- `backend/v2/config.py` (`+53` lines)
- `backend/v2/db/models.py` (`+77` lines)

### Created
- `backend/v2/migrations/versions/0004_milestone5_web_push.py`
- `backend/v2/web_push_service.py`
- `backend/v2/push_dispatcher.py`
- `backend/v2/schemas_m5.py`
- `backend/v2/router_m5.py`
- `backend/tests/test_v2/test_milestone5.py`
- `MILESTONE_5_IMPLEMENTATION_PLAN.md`
- `MILESTONE_5_COMPLETION_REPORT.md`
- `MILESTONE_5_FINAL_VERIFICATION_REPORT.md`

### Untouched
- `backend/main.py`, `backend/services/*`, all datasets, all ML models & SHA-256 hashes, all M1–M4 implementation files & migrations (`0001–0003`), pre-existing tests, `.venv` (Python 3.14.7), and `SEASONSHIELD_ADVANCED_BACKEND_ROADMAP.md` (untracked & excluded).

---

## 3. Remaining Limitations (Honest Scope)
1. **Real browser E2E push NOT yet verified:** No frontend exists in this repo yet. Service Worker registration, explicit user-gesture permission prompt, and live FCM/Autopush/WNS/APNs delivery require the future Figma-generated frontend + HTTPS origin (or localhost dev browser).
2. **DNS rebinding residual risk:** Pre-flight DNS checks do not completely eliminate TOCTOU rebinding; block RFC1918/metadata egress at the production firewall/VPC layer.
3. **Key-loss risk:** Back up `PUSH_ENCRYPTION_KEYS` / `PUSH_ENCRYPTION_KEY` in a secret manager; losing the key renders stored encrypted subscriptions unreadable.
4. **Scheduling:** Same Option A pattern as M4 — run `python -m v2.push_dispatcher` via OS cron / Task Scheduler.
