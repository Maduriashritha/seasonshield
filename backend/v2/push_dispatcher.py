"""Milestone 5: Decoupled transactional Web Push outbox dispatcher & CLI runner.

Guarantees:
- M4 notifications table remains the single source of truth (never mutated here).
- Push failures, outages, or missing VAPID keys NEVER affect in-app notifications.
- Reuses M4's portable DB lease lock (job_locks: lock_name='web_push_dispatch').
- Atomic claim (status='sending') committed before outbound HTTP prevents double-send.
- Stale 'sending' rows recover automatically after V2_PUSH_STALE_SENDING_SECONDS.
- IST quiet-hours deferral with M4 CRITICAL safety bypass (unless allow_mute_critical=True).
- Bounded exponential backoff retries (60s -> 300s -> 900s).
- Immediate deactivation of subscriptions returning HTTP 404 or 410 Gone.
- Zero plaintext endpoints, keys, or secrets in logs.

CLI usage (from backend/ using .venv-ml):
    .venv-ml/Scripts/python.exe -m v2.push_dispatcher [--dry-run] [--limit 100]
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import socket
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from sqlalchemy import and_, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from v2.config import (
    get_job_lease_seconds,
    get_push_max_attempts,
    get_push_max_consecutive_failures,
    get_push_stale_sending_seconds,
)
from v2.db.models import Notification, PushDelivery, PushSubscription
from v2.db.session import get_session_factory
from v2.notification_service import get_effective_preferences
from v2.reassessment_runner import acquire_lease, release_lease, renew_lease
from v2.web_push_service import (
    PushSendResult,
    decrypt_secret,
    is_web_push_configured,
    send_web_push,
)

logger = logging.getLogger("seasonshield.v2.push")
PUSH_LOCK_NAME = "web_push_dispatch"
IST_OFFSET = timedelta(hours=5, minutes=30)
RETRY_BACKOFF_SECONDS = (60, 300, 900)
MAX_NOTIFICATION_AGE_DAYS = 7


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _log_push_event(event: str, **fields: Any) -> None:
    payload = {"event": event, "ts_utc": _utcnow().isoformat(), **fields}
    logger.info(json.dumps(payload, sort_keys=True, default=str))


def _quiet_hours_end_utc(
    now_utc: datetime,
    start_hhmm: str | None,
    end_hhmm: str | None,
) -> datetime | None:
    """Return UTC timestamp when IST quiet hours end if now_utc is inside window, else None."""
    if not start_hhmm or not end_hhmm:
        return None
    try:
        sh, sm = map(int, start_hhmm.split(":"))
        eh, em = map(int, end_hhmm.split(":"))
    except ValueError:
        return None

    now_ist = now_utc.astimezone(timezone(IST_OFFSET))
    cur_min = now_ist.hour * 60 + now_ist.minute
    start_min = sh * 60 + sm
    end_min = eh * 60 + em
    if start_min == end_min:
        return None

    if start_min < end_min:
        in_window = start_min <= cur_min < end_min
        if not in_window:
            return None
        end_ist = now_ist.replace(hour=eh, minute=em, second=0, microsecond=0)
    else:
        # Overnight window e.g. 22:00 -> 06:00
        in_window = cur_min >= start_min or cur_min < end_min
        if not in_window:
            return None
        end_ist = now_ist.replace(hour=eh, minute=em, second=0, microsecond=0)
        if cur_min >= start_min:
            end_ist = end_ist + timedelta(days=1)

    return end_ist.astimezone(timezone.utc)


def _build_minimal_payload(notif: Notification) -> str:
    """Build minimal privacy-safe push payload (no precise coordinates, PII, or raw secrets)."""
    return json.dumps(
        {
            "notification_id": notif.id,
            "title": notif.title[:120],
            "body": notif.body[:280],
            "severity": notif.severity,
            "hazard_type": notif.hazard_type,
            "url": "/notifications",
        },
        separators=(",", ":"),
    )


def recover_stale_sending(
    db: Session,
    now_utc: datetime,
    stale_seconds: int,
    max_attempts: int,
) -> int:
    """Recover delivery rows left stuck in 'sending' after a worker crash."""
    cutoff = now_utc - timedelta(seconds=stale_seconds)
    rows = (
        db.execute(
            select(PushDelivery).where(
                PushDelivery.status == "sending",
                PushDelivery.updated_at_utc < cutoff,
            )
        )
        .scalars()
        .all()
    )
    recovered = 0
    for row in rows:
        if row.attempt_count >= max_attempts:
            row.status = "failed"
            row.last_error_code = "stale_sending_max_attempts"
            row.next_retry_at_utc = None
        else:
            row.status = "retry_pending"
            row.last_error_code = "stale_sending_recovered"
            row.next_retry_at_utc = now_utc
        row.updated_at_utc = now_utc
        recovered += 1
    if recovered:
        db.commit()
    return recovered


def enqueue_pending_deliveries(
    db: Session,
    now_utc: datetime,
    dry_run: bool = False,
) -> int:
    """Idempotently enqueue push_deliveries for unread recent M4 notifications x active subs."""
    cutoff = now_utc - timedelta(days=MAX_NOTIFICATION_AGE_DAYS)
    subs = (
        db.execute(
            select(PushSubscription).where(PushSubscription.active.is_(True))
        )
        .scalars()
        .all()
    )
    if not subs:
        return 0

    subs_by_user: dict[str, list[PushSubscription]] = {}
    for sub in subs:
        subs_by_user.setdefault(sub.user_id, []).append(sub)

    user_ids = list(subs_by_user.keys())
    notifs = (
        db.execute(
            select(Notification).where(
                Notification.user_id.in_(user_ids),
                Notification.is_read.is_(False),
                Notification.created_at_utc >= cutoff,
            )
        )
        .scalars()
        .all()
    )

    enqueued = 0
    for notif in notifs:
        for sub in subs_by_user.get(notif.user_id, []):
            exists = db.execute(
                select(PushDelivery.id).where(
                    PushDelivery.notification_id == notif.id,
                    PushDelivery.subscription_id == sub.id,
                )
            ).first()
            if exists is not None:
                continue
            if dry_run:
                enqueued += 1
                continue
            try:
                with db.begin_nested():
                    db.add(
                        PushDelivery(
                            notification_id=notif.id,
                            subscription_id=sub.id,
                            user_id=notif.user_id,
                            status="queued",
                            attempt_count=0,
                            created_at_utc=now_utc,
                            updated_at_utc=now_utc,
                        )
                    )
                    db.flush()
                enqueued += 1
            except IntegrityError:
                pass
    if not dry_run:
        db.commit()
    return enqueued


def dispatch_push_deliveries(
    db_factory: Callable[[], Session] | None = None,
    *,
    dry_run: bool = False,
    limit: int = 100,
    sender_fn: Callable[..., PushSendResult] | None = None,
    now_provider: Callable[[], datetime] | None = None,
    owner_id: str | None = None,
    require_config: bool = True,
) -> dict[str, Any]:
    """Run one lease-protected, idempotent push dispatch cycle."""
    if require_config and sender_fn is None and not is_web_push_configured():
        return {
            "status": "unconfigured",
            "reason": "Web Push VAPID or Fernet encryption configuration is missing.",
        }

    sf = db_factory or get_session_factory()
    now_fn = now_provider or _utcnow
    my_owner = owner_id or f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:12]}"
    lease_sec = get_job_lease_seconds()
    max_attempts = get_push_max_attempts()
    stale_sec = get_push_stale_sending_seconds()
    max_consec_fail = get_push_max_consecutive_failures()
    do_send = sender_fn or send_web_push

    with sf() as lock_db:
        if not acquire_lease(lock_db, PUSH_LOCK_NAME, my_owner, lease_sec, now_fn()):
            _log_push_event("push_dispatch_skipped_locked")
            return {"status": "skipped_locked", "dry_run": dry_run}

    stats = {
        "status": "completed",
        "dry_run": dry_run,
        "stale_recovered": 0,
        "enqueued": 0,
        "sent": 0,
        "deferred_quiet_hours": 0,
        "retried": 0,
        "expired_cleaned": 0,
        "failed": 0,
    }

    try:
        with sf() as db:
            now_utc = now_fn()
            if not dry_run:
                stats["stale_recovered"] = recover_stale_sending(db, now_utc, stale_sec, max_attempts)
            stats["enqueued"] = enqueue_pending_deliveries(db, now_utc, dry_run=dry_run)

            if dry_run:
                due_count = len(
                    db.execute(
                        select(PushDelivery.id).where(
                            PushDelivery.status.in_(("queued", "retry_pending", "deferred_quiet_hours")),
                            or_(
                                PushDelivery.next_retry_at_utc.is_(None),
                                PushDelivery.next_retry_at_utc <= now_utc,
                            ),
                        ).limit(limit)
                    ).all()
                )
                stats["would_attempt"] = due_count
                return stats

            due_ids = [
                r[0]
                for r in db.execute(
                    select(PushDelivery.id)
                    .where(
                        PushDelivery.status.in_(("queued", "retry_pending", "deferred_quiet_hours")),
                        or_(
                            PushDelivery.next_retry_at_utc.is_(None),
                            PushDelivery.next_retry_at_utc <= now_utc,
                        ),
                    )
                    .order_by(PushDelivery.created_at_utc.asc(), PushDelivery.id.asc())
                    .limit(limit)
                ).all()
            ]

        for delivery_id in due_ids:
            now_utc = now_fn()
            with sf() as hb_db:
                if not renew_lease(hb_db, PUSH_LOCK_NAME, my_owner, lease_sec, now_utc):
                    stats["status"] = "aborted_lease_lost"
                    break

            # Atomic claim: transition to 'sending' and commit BEFORE outbound HTTP
            with sf() as db:
                claim = db.execute(
                    update(PushDelivery)
                    .where(
                        and_(
                            PushDelivery.id == delivery_id,
                            PushDelivery.status.in_(("queued", "retry_pending", "deferred_quiet_hours")),
                        )
                    )
                    .values(
                        status="sending",
                        attempt_count=PushDelivery.attempt_count + 1,
                        updated_at_utc=now_utc,
                    )
                )
                if claim.rowcount != 1:
                    db.rollback()
                    continue
                db.commit()

                deliv = db.get(PushDelivery, delivery_id)
                notif = db.get(Notification, deliv.notification_id) if deliv else None
                sub = db.get(PushSubscription, deliv.subscription_id) if deliv else None
                if deliv is None or notif is None or sub is None:
                    continue

                if not sub.active:
                    deliv.status = "expired"
                    deliv.last_error_code = "subscription_inactive"
                    deliv.next_retry_at_utc = None
                    deliv.updated_at_utc = now_utc
                    db.commit()
                    stats["expired_cleaned"] += 1
                    continue

                # IST quiet-hours deferral (CRITICAL bypasses unless allow_mute_critical=True)
                prefs = get_effective_preferences(db, notif.user_id)
                defer_until = _quiet_hours_end_utc(
                    now_utc,
                    prefs.get("quiet_hours_start_ist"),
                    prefs.get("quiet_hours_end_ist"),
                )
                if defer_until is not None:
                    bypass_critical = notif.severity == "CRITICAL" and not prefs.get(
                        "allow_mute_critical", False
                    )
                    if not bypass_critical:
                        deliv.status = "deferred_quiet_hours"
                        # Deferral does not burn a delivery attempt
                        deliv.attempt_count = max(0, deliv.attempt_count - 1)
                        deliv.next_retry_at_utc = defer_until
                        deliv.updated_at_utc = now_utc
                        db.commit()
                        stats["deferred_quiet_hours"] += 1
                        continue

                attempt_num = deliv.attempt_count
                endpoint_host = sub.endpoint_host
                sub_id = sub.id
                notif_id = notif.id
                payload_json = _build_minimal_payload(notif)
                try:
                    endpoint = decrypt_secret(sub.endpoint_enc)
                    p256dh = decrypt_secret(sub.p256dh_enc)
                    auth = decrypt_secret(sub.auth_enc)
                except Exception:
                    deliv.status = "failed"
                    deliv.last_error_code = "decryption_error"
                    deliv.next_retry_at_utc = None
                    deliv.updated_at_utc = now_utc
                    db.commit()
                    stats["failed"] += 1
                    continue

            # Outbound HTTP executed outside DB transaction (zero lock held during I/O!)
            result = do_send(endpoint, p256dh, auth, payload_json)

            with sf() as db:
                deliv = db.get(PushDelivery, delivery_id)
                sub = db.get(PushSubscription, sub_id)
                fin_now = now_fn()
                if deliv is None:
                    continue
                deliv.http_status = result.http_status
                deliv.last_error_code = result.error_code
                deliv.updated_at_utc = fin_now

                if result.outcome == "sent":
                    deliv.status = "sent"
                    deliv.sent_at_utc = fin_now
                    deliv.next_retry_at_utc = None
                    if sub is not None:
                        sub.failure_count = 0
                        sub.last_success_at_utc = fin_now
                    stats["sent"] += 1
                elif result.outcome == "expired":
                    deliv.status = "expired"
                    deliv.next_retry_at_utc = None
                    if sub is not None:
                        sub.active = False
                        sub.deactivated_reason = result.error_code or "expired"
                    stats["expired_cleaned"] += 1
                elif result.outcome == "retryable" and attempt_num < max_attempts:
                    idx = min(attempt_num - 1, len(RETRY_BACKOFF_SECONDS) - 1)
                    deliv.status = "retry_pending"
                    deliv.next_retry_at_utc = fin_now + timedelta(seconds=RETRY_BACKOFF_SECONDS[idx])
                    if sub is not None:
                        sub.failure_count += 1
                        if sub.failure_count >= max_consec_fail:
                            sub.active = False
                            sub.deactivated_reason = "max_failures"
                    stats["retried"] += 1
                else:
                    deliv.status = "failed"
                    deliv.next_retry_at_utc = None
                    if sub is not None and result.outcome == "retryable":
                        sub.failure_count += 1
                        if sub.failure_count >= max_consec_fail:
                            sub.active = False
                            sub.deactivated_reason = "max_failures"
                    stats["failed"] += 1

                db.commit()
                _log_push_event(
                    "push_delivery_processed",
                    delivery_id=delivery_id,
                    notification_id=notif_id,
                    subscription_id=sub_id,
                    endpoint_host=endpoint_host,
                    status=deliv.status,
                    http_status=result.http_status,
                    error_code=result.error_code,
                )

        return stats
    finally:
        with sf() as rel_db:
            release_lease(rel_db, PUSH_LOCK_NAME, my_owner)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description="SeasonShield v2 synchronous Web Push dispatcher")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--limit", type=int, default=100)
    args = parser.parse_args()

    summary = dispatch_push_deliveries(dry_run=args.dry_run, limit=max(1, min(args.limit, 500)))
    print(json.dumps(summary, indent=2))
    return 0 if summary["status"] in ("completed", "skipped_locked") else 1


if __name__ == "__main__":
    raise SystemExit(main())
