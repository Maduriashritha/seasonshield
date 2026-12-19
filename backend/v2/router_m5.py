"""Milestone 5 additive API routes ONLY (leaves v1 and M1-M4 routers untouched).

Routes (mounted under /api/v2):
- GET    /push/vapid-public-key
- POST   /push/subscriptions
- GET    /push/subscriptions
- DELETE /push/subscriptions/{subscription_id}
- GET    /push/deliveries
- POST   /push/dispatch                 (fail-closed X-Admin-Key)
"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from v2.auth import get_current_user
from v2.db.models import PushDelivery, PushSubscription, User
from v2.db.session import get_db
from v2.push_dispatcher import dispatch_push_deliveries
from v2.router_m4 import _require_admin_key
from v2.schemas_m5 import PushDispatchRequest, PushSubscriptionCreateRequest
from v2.web_push_service import (
    EndpointValidationError,
    WebPushConfigError,
    current_key_version,
    encrypt_secret,
    get_multi_fernet,
    get_vapid_config,
    hash_endpoint,
    is_web_push_configured,
    validate_push_endpoint,
    validate_subscription_keys,
)

router_m5 = APIRouter(prefix="/push", tags=["v2 Milestone 5 Web Push"])


def _sub_to_public_dict(sub: PushSubscription) -> dict:
    """Return safe public metadata ONLY (never endpoint, p256dh, or auth)."""
    return {
        "subscription_id": sub.id,
        "endpoint_host": sub.endpoint_host,
        "key_version": sub.key_version,
        "user_agent": sub.user_agent,
        "active": sub.active,
        "deactivated_reason": sub.deactivated_reason,
        "failure_count": sub.failure_count,
        "last_success_at_utc": sub.last_success_at_utc.isoformat() if sub.last_success_at_utc else None,
        "created_at_utc": sub.created_at_utc.isoformat(),
        "updated_at_utc": sub.updated_at_utc.isoformat(),
    }


@router_m5.get("/vapid-public-key")
def read_vapid_public_key():
    try:
        public_key, _priv, _sub = get_vapid_config()
        get_multi_fernet()
    except WebPushConfigError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Web Push is not configured on this server.",
        ) from exc
    return {"public_key": public_key, "enabled": True}


@router_m5.post("/subscriptions")
def register_push_subscription(
    body: PushSubscriptionCreateRequest,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not is_web_push_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Web Push is not configured on this server.",
        )

    try:
        norm_endpoint, host = validate_push_endpoint(body.endpoint, check_dns=True)
        validate_subscription_keys(body.keys.p256dh, body.keys.auth)
    except EndpointValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    ep_hash = hash_endpoint(norm_endpoint)
    mf = get_multi_fernet()
    now = datetime.now(timezone.utc)
    existing = db.execute(
        select(PushSubscription).where(PushSubscription.endpoint_hash == ep_hash)
    ).scalar_one_or_none()

    if existing is not None:
        if existing.user_id != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This push subscription endpoint is already registered to another account.",
            )
        existing.endpoint_enc = encrypt_secret(norm_endpoint, mf)
        existing.p256dh_enc = encrypt_secret(body.keys.p256dh.strip(), mf)
        existing.auth_enc = encrypt_secret(body.keys.auth.strip(), mf)
        existing.endpoint_host = host
        existing.key_version = current_key_version()
        existing.user_agent = body.user_agent.strip()[:180] if body.user_agent else existing.user_agent
        existing.active = True
        existing.deactivated_reason = None
        existing.failure_count = 0
        existing.updated_at_utc = now
        db.commit()
        db.refresh(existing)
        response.status_code = status.HTTP_200_OK
        return _sub_to_public_dict(existing)

    sub = PushSubscription(
        user_id=current_user.id,
        endpoint_hash=ep_hash,
        endpoint_enc=encrypt_secret(norm_endpoint, mf),
        p256dh_enc=encrypt_secret(body.keys.p256dh.strip(), mf),
        auth_enc=encrypt_secret(body.keys.auth.strip(), mf),
        endpoint_host=host,
        key_version=current_key_version(),
        user_agent=body.user_agent.strip()[:180] if body.user_agent else None,
        active=True,
        failure_count=0,
        created_at_utc=now,
        updated_at_utc=now,
    )
    db.add(sub)
    db.commit()
    db.refresh(sub)
    response.status_code = status.HTTP_201_CREATED
    return _sub_to_public_dict(sub)


@router_m5.get("/subscriptions")
def list_push_subscriptions(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = (
        db.execute(
            select(PushSubscription)
            .where(PushSubscription.user_id == current_user.id)
            .order_by(PushSubscription.created_at_utc.desc())
        )
        .scalars()
        .all()
    )
    return {"total": len(rows), "subscriptions": [_sub_to_public_dict(r) for r in rows]}


@router_m5.delete("/subscriptions/{subscription_id}")
def delete_push_subscription(
    subscription_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    sub = db.get(PushSubscription, subscription_id)
    if sub is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Push subscription not found.",
        )
    if sub.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this push subscription.",
        )
    db.delete(sub)
    db.commit()
    return {"deleted": True, "subscription_id": subscription_id}


@router_m5.get("/deliveries")
def list_push_deliveries(
    status_filter: str | None = Query(default=None, alias="status", max_length=24),
    notification_id: str | None = Query(default=None, max_length=36),
    limit: int = Query(default=25, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    filters = [PushDelivery.user_id == current_user.id]
    if status_filter:
        filters.append(PushDelivery.status == status_filter.strip().lower())
    if notification_id:
        filters.append(PushDelivery.notification_id == notification_id)

    total = int(db.execute(select(func.count(PushDelivery.id)).where(*filters)).scalar_one())
    rows = (
        db.execute(
            select(PushDelivery)
            .where(*filters)
            .order_by(PushDelivery.created_at_utc.desc(), PushDelivery.id.desc())
            .limit(limit)
            .offset(offset)
        )
        .scalars()
        .all()
    )
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "deliveries": [
            {
                "delivery_id": r.id,
                "notification_id": r.notification_id,
                "subscription_id": r.subscription_id,
                "status": r.status,
                "attempt_count": r.attempt_count,
                "http_status": r.http_status,
                "last_error_code": r.last_error_code,
                "next_retry_at_utc": r.next_retry_at_utc.isoformat() if r.next_retry_at_utc else None,
                "sent_at_utc": r.sent_at_utc.isoformat() if r.sent_at_utc else None,
                "created_at_utc": r.created_at_utc.isoformat(),
            }
            for r in rows
        ],
    }


@router_m5.post("/dispatch", dependencies=[Depends(_require_admin_key)], tags=["v2 Milestone 5 Admin"])
def trigger_push_dispatch(body: PushDispatchRequest):
    if not is_web_push_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Web Push is not configured on this server.",
        )
    result = dispatch_push_deliveries(dry_run=body.dry_run, limit=body.limit)
    if result["status"] == "skipped_locked":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Another push dispatcher currently holds the active lease lock.",
        )
    return result
