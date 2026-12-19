"""Milestone 4 additive API routes ONLY (leaves v1, M1, M2, and M3 routers untouched).

Routes (mounted under /api/v2):
- GET  /alerts
- GET  /alerts/{alert_id}
- POST /alerts/{alert_id}/acknowledge
- GET  /notifications
- POST /notifications/{notification_id}/read
- POST /notifications/read-all
- GET  /notifications/preferences
- PUT  /notifications/preferences
- GET  /jobs/runs          (fail-closed X-Admin-Key, >= 32 chars, hmac.compare_digest)
- POST /jobs/reassess      (fail-closed X-Admin-Key, >= 32 chars, hmac.compare_digest)
"""

from __future__ import annotations

import hmac
import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from v2.auth import get_current_user
from v2.config import get_admin_api_key
from v2.db.models import Alert, JobRun, User
from v2.db.session import get_db
from v2.notification_service import (
    get_effective_preferences,
    list_notifications,
    mark_all_notifications_read,
    mark_notification_read,
    upsert_preferences,
)
from v2.reassessment_runner import LeaseLostError, run_reassessment_job
from v2.schemas_m4 import (
    AlertAckRequest,
    PreferencesUpdateRequest,
    TriggerReassessJobRequest,
)

router_m4 = APIRouter()


def _require_admin_key(x_admin_key: str | None = Header(default=None, alias="X-Admin-Key")) -> None:
    """Fail closed (403) if V2_ADMIN_API_KEY is unset, <32 chars, or mismatched."""
    configured = get_admin_api_key()
    if configured is None or not x_admin_key:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin endpoint is disabled or unauthorized.",
        )
    if not hmac.compare_digest(x_admin_key.encode("utf-8"), configured.encode("utf-8")):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid admin credentials.",
        )


def _alert_to_dict(a: Alert, include_details: bool = False) -> dict:
    base = {
        "alert_id": a.id,
        "farm_id": a.farm_id,
        "hazard_type": a.hazard_type,
        "severity": a.severity,
        "status": a.status,
        "title": a.title,
        "what_changed": a.what_changed,
        "why_triggered": a.why_triggered,
        "data_source": a.data_source,
        "recommended_action": a.recommended_action,
        "uncertainty_note": a.uncertainty_note,
        "escalated_from_alert_id": a.escalated_from_alert_id,
        "assessed_at_utc": a.assessed_at_utc.isoformat(),
        "created_at_utc": a.created_at_utc.isoformat(),
        "acked_at_utc": a.acked_at_utc.isoformat() if a.acked_at_utc else None,
        "resolved_at_utc": a.resolved_at_utc.isoformat() if a.resolved_at_utc else None,
        "spatial_provenance": json.loads(a.spatial_provenance_json),
    }
    if include_details:
        base["effective_window"] = a.effective_window
        base["snapshot_id"] = a.snapshot_id
        base["evidence"] = json.loads(a.evidence_json)
    return base


# ---------------------------------------------------------------------------
# Alerts (owner-scoped JWT)
# ---------------------------------------------------------------------------


@router_m4.get("/alerts", tags=["v2 Milestone 4"])
def list_alerts(
    farm_id: str | None = Query(default=None, max_length=36),
    hazard_type: str | None = Query(default=None, max_length=40),
    severity: str | None = Query(default=None, max_length=16),
    status_filter: str | None = Query(default=None, alias="status", max_length=20),
    limit: int = Query(default=25, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    filters = [Alert.user_id == current_user.id]
    if farm_id:
        filters.append(Alert.farm_id == farm_id)
    if hazard_type:
        filters.append(Alert.hazard_type == hazard_type.strip().upper())
    if severity:
        filters.append(Alert.severity == severity.strip().upper())
    if status_filter:
        filters.append(Alert.status == status_filter.strip().lower())

    total = int(db.execute(select(func.count(Alert.id)).where(*filters)).scalar_one())
    rows = (
        db.execute(
            select(Alert)
            .where(*filters)
            .order_by(Alert.created_at_utc.desc(), Alert.id.desc())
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
        "alerts": [_alert_to_dict(a) for a in rows],
    }


@router_m4.get("/alerts/{alert_id}", tags=["v2 Milestone 4"])
def get_alert_detail(
    alert_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    alert = db.get(Alert, alert_id)
    if alert is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found.")
    if alert.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this alert.",
        )
    return _alert_to_dict(alert, include_details=True)


@router_m4.post("/alerts/{alert_id}/acknowledge", tags=["v2 Milestone 4"])
def acknowledge_alert(
    alert_id: str,
    body: AlertAckRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    alert = db.get(Alert, alert_id)
    if alert is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found.")
    if alert.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this alert.",
        )
    target = "acknowledged" if body.action == "acknowledge" else "dismissed"
    if alert.status == "resolved":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Resolved alerts cannot be acknowledged or dismissed.",
        )
    if alert.status != target:
        alert.status = target
        alert.acked_at_utc = datetime.now(timezone.utc)
        db.commit()
        db.refresh(alert)
    return _alert_to_dict(alert, include_details=False)


# ---------------------------------------------------------------------------
# In-App Notification Inbox & Preferences (owner-scoped JWT)
# ---------------------------------------------------------------------------


@router_m4.get("/notifications", tags=["v2 Milestone 4"])
def get_notifications_inbox(
    unread_only: bool = Query(default=False),
    severity: str | None = Query(default=None, max_length=16),
    farm_id: str | None = Query(default=None, max_length=36),
    limit: int = Query(default=25, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return list_notifications(
        db=db,
        user_id=current_user.id,
        unread_only=unread_only,
        severity=severity,
        farm_id=farm_id,
        limit=limit,
        offset=offset,
    )


@router_m4.post("/notifications/{notification_id}/read", tags=["v2 Milestone 4"])
def read_single_notification(
    notification_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        n = mark_notification_read(db=db, notification_id=notification_id, user_id=current_user.id)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    return {
        "notification_id": n.id,
        "is_read": n.is_read,
        "read_at_utc": n.read_at_utc.isoformat() if n.read_at_utc else None,
    }


@router_m4.post("/notifications/read-all", tags=["v2 Milestone 4"])
def read_all_notifications(
    farm_id: str | None = Query(default=None, max_length=36),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    count = mark_all_notifications_read(db=db, user_id=current_user.id, farm_id=farm_id)
    return {"marked_read_count": count}


@router_m4.get("/notifications/preferences", tags=["v2 Milestone 4"])
def read_notification_preferences(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return get_effective_preferences(db, current_user.id)


@router_m4.put("/notifications/preferences", tags=["v2 Milestone 4"])
def update_notification_preferences(
    body: PreferencesUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return upsert_preferences(
            db=db,
            user_id=current_user.id,
            enabled_hazards=body.enabled_hazards,
            min_severity=body.min_severity,
            allow_mute_critical=body.allow_mute_critical,
            quiet_hours_start_ist=body.quiet_hours_start_ist,
            quiet_hours_end_ist=body.quiet_hours_end_ist,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Admin Job Audit & Manual Trigger (fail-closed X-Admin-Key)
# ---------------------------------------------------------------------------


@router_m4.get("/jobs/runs", tags=["v2 Milestone 4 Admin"], dependencies=[Depends(_require_admin_key)])
def list_job_runs(
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    total = int(db.execute(select(func.count(JobRun.id))).scalar_one())
    rows = (
        db.execute(
            select(JobRun)
            .order_by(JobRun.started_at_utc.desc(), JobRun.id.desc())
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
        "runs": [
            {
                "job_run_id": r.id,
                "parent_job_run_id": r.parent_job_run_id,
                "job_name": r.job_name,
                "trigger_source": r.trigger_source,
                "status": r.status,
                "dry_run": r.dry_run,
                "as_of_date": r.as_of_date.isoformat(),
                "grid_cells_total": r.grid_cells_total,
                "reference_districts_total": r.reference_districts_total,
                "farms_total": r.farms_total,
                "farms_succeeded": r.farms_succeeded,
                "farms_skipped_missing": r.farms_skipped_missing,
                "farms_failed": r.farms_failed,
                "alerts_emitted": r.alerts_emitted,
                "alerts_suppressed_dedup": r.alerts_suppressed_dedup,
                "alerts_resolved": r.alerts_resolved,
                "started_at_utc": r.started_at_utc.isoformat(),
                "finished_at_utc": r.finished_at_utc.isoformat() if r.finished_at_utc else None,
            }
            for r in rows
        ],
    }


@router_m4.post("/jobs/reassess", tags=["v2 Milestone 4 Admin"], dependencies=[Depends(_require_admin_key)])
def trigger_reassessment_job(body: TriggerReassessJobRequest):
    try:
        result = run_reassessment_job(
            as_of_date=body.as_of_date,
            trigger_source="manual",
            dry_run=body.dry_run,
            include_live_forecast=body.include_live_forecast,
            include_ml_signals=body.include_ml_signals,
            resume_from_run_id=body.resume_from_run_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except LeaseLostError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    if result["status"] == "skipped_locked":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Another reassessment job currently holds the active lease lock.",
        )
    return result
