"""Milestone 4: Owner-scoped in-app notification inbox & preference management.

Enforces:
- Safe defaults: all hazards enabled, min_severity=INFO, allow_mute_critical=False.
- Explicit critical-alert safety override: CRITICAL alerts are STILL delivered
  unless the user explicitly sets allow_mute_critical=True (sets
  critical_override_applied=True on the inbox notification when overridden).
- UNIQUE(user_id, alert_id) prevents duplicate inbox entries.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from v2.db.models import Alert, Notification, NotificationPreference

ALL_HAZARDS = (
    "DELAYED_MONSOON_ONSET",
    "DRY_SPELL_ML_14D",
    "EXCESS_RAIN_ML_14D",
    "FORECAST_HEAVY_RAIN_7D",
    "HEAT_STRESS_FORECAST_7D",
    "SEASON_PLAN_CHANGE",
)
SEVERITY_RANK = {"INFO": 1, "MODERATE": 2, "HIGH": 3, "CRITICAL": 4}
_HH_MM_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def get_effective_preferences(db: Session, user_id: str) -> dict[str, Any]:
    row = db.get(NotificationPreference, user_id)
    if row is None:
        return {
            "user_id": user_id,
            "enabled_hazards": list(ALL_HAZARDS),
            "min_severity": "INFO",
            "allow_mute_critical": False,
            "quiet_hours_start_ist": None,
            "quiet_hours_end_ist": None,
            "is_default": True,
            "updated_at_utc": None,
        }
    return {
        "user_id": row.user_id,
        "enabled_hazards": json.loads(row.enabled_hazards_json),
        "min_severity": row.min_severity,
        "allow_mute_critical": bool(row.allow_mute_critical),
        "quiet_hours_start_ist": row.quiet_hours_start_ist,
        "quiet_hours_end_ist": row.quiet_hours_end_ist,
        "is_default": False,
        "updated_at_utc": row.updated_at_utc.isoformat(),
    }


def upsert_preferences(
    db: Session,
    user_id: str,
    enabled_hazards: list[str],
    min_severity: str,
    allow_mute_critical: bool = False,
    quiet_hours_start_ist: str | None = None,
    quiet_hours_end_ist: str | None = None,
) -> dict[str, Any]:
    cleaned_hazards = sorted({h.strip().upper() for h in enabled_hazards})
    invalid = [h for h in cleaned_hazards if h not in ALL_HAZARDS]
    if invalid:
        raise ValueError(f"Unsupported hazard type(s): {invalid}")

    sev = min_severity.strip().upper()
    if sev not in SEVERITY_RANK:
        raise ValueError(f"Unsupported min_severity '{min_severity}'.")

    for label, val in (
        ("quiet_hours_start_ist", quiet_hours_start_ist),
        ("quiet_hours_end_ist", quiet_hours_end_ist),
    ):
        if val is not None and not _HH_MM_RE.match(val.strip()):
            raise ValueError(f"{label} must match HH:MM (24-hour IST format).")

    row = db.get(NotificationPreference, user_id)
    now = _utcnow()
    if row is None:
        row = NotificationPreference(
            user_id=user_id,
            enabled_hazards_json=json.dumps(cleaned_hazards),
            min_severity=sev,
            allow_mute_critical=bool(allow_mute_critical),
            quiet_hours_start_ist=quiet_hours_start_ist.strip() if quiet_hours_start_ist else None,
            quiet_hours_end_ist=quiet_hours_end_ist.strip() if quiet_hours_end_ist else None,
            updated_at_utc=now,
        )
        db.add(row)
    else:
        row.enabled_hazards_json = json.dumps(cleaned_hazards)
        row.min_severity = sev
        row.allow_mute_critical = bool(allow_mute_critical)
        row.quiet_hours_start_ist = quiet_hours_start_ist.strip() if quiet_hours_start_ist else None
        row.quiet_hours_end_ist = quiet_hours_end_ist.strip() if quiet_hours_end_ist else None
        row.updated_at_utc = now

    db.commit()
    db.refresh(row)
    return get_effective_preferences(db, user_id)


def create_notification_for_alert(db: Session, alert: Alert) -> Notification | None:
    """Create inbox notification respecting user preferences & CRITICAL override safety."""
    prefs = get_effective_preferences(db, alert.user_id)
    enabled = set(prefs["enabled_hazards"])
    min_rank = SEVERITY_RANK.get(prefs["min_severity"], 1)
    alert_rank = SEVERITY_RANK.get(alert.severity, 1)

    would_suppress = (alert.hazard_type not in enabled) or (alert_rank < min_rank)
    critical_override = False
    if would_suppress:
        if alert.severity == "CRITICAL" and not prefs["allow_mute_critical"]:
            # Safety policy: NEVER silently suppress CRITICAL alerts without explicit opt-out.
            critical_override = True
        else:
            return None

    notif = Notification(
        user_id=alert.user_id,
        farm_id=alert.farm_id,
        alert_id=alert.id,
        title=alert.title,
        body=f"{alert.what_changed} {alert.why_triggered}",
        hazard_type=alert.hazard_type,
        severity=alert.severity,
        recommended_action=alert.recommended_action,
        critical_override_applied=critical_override,
        is_read=False,
    )
    db.add(notif)
    db.flush()
    return notif


def list_notifications(
    db: Session,
    user_id: str,
    unread_only: bool = False,
    severity: str | None = None,
    farm_id: str | None = None,
    limit: int = 25,
    offset: int = 0,
) -> dict[str, Any]:
    filters = [Notification.user_id == user_id]
    if unread_only:
        filters.append(Notification.is_read.is_(False))
    if severity:
        filters.append(Notification.severity == severity.strip().upper())
    if farm_id:
        filters.append(Notification.farm_id == farm_id)

    total = int(db.execute(select(func.count(Notification.id)).where(*filters)).scalar_one())
    unread_count = int(
        db.execute(
            select(func.count(Notification.id)).where(
                Notification.user_id == user_id,
                Notification.is_read.is_(False),
            )
        ).scalar_one()
    )
    rows = (
        db.execute(
            select(Notification)
            .where(*filters)
            .order_by(Notification.created_at_utc.desc(), Notification.id.desc())
            .limit(limit)
            .offset(offset)
        )
        .scalars()
        .all()
    )
    items = [
        {
            "notification_id": n.id,
            "farm_id": n.farm_id,
            "alert_id": n.alert_id,
            "title": n.title,
            "body": n.body,
            "hazard_type": n.hazard_type,
            "severity": n.severity,
            "recommended_action": n.recommended_action,
            "critical_override_applied": n.critical_override_applied,
            "is_read": n.is_read,
            "read_at_utc": n.read_at_utc.isoformat() if n.read_at_utc else None,
            "created_at_utc": n.created_at_utc.isoformat(),
        }
        for n in rows
    ]
    return {
        "total": total,
        "unread_count": unread_count,
        "limit": limit,
        "offset": offset,
        "notifications": items,
    }


def mark_notification_read(db: Session, notification_id: str, user_id: str) -> Notification:
    notif = db.get(Notification, notification_id)
    if notif is None:
        raise LookupError("Notification not found.")
    if notif.user_id != user_id:
        raise PermissionError("You do not have access to this notification.")
    if not notif.is_read:
        notif.is_read = True
        notif.read_at_utc = _utcnow()
        db.commit()
        db.refresh(notif)
    return notif


def mark_all_notifications_read(
    db: Session,
    user_id: str,
    farm_id: str | None = None,
) -> int:
    filters = [Notification.user_id == user_id, Notification.is_read.is_(False)]
    if farm_id:
        filters.append(Notification.farm_id == farm_id)
    rows = db.execute(select(Notification).where(*filters)).scalars().all()
    now = _utcnow()
    for n in rows:
        n.is_read = True
        n.read_at_utc = now
    db.commit()
    return len(rows)
