"""Immutable append-only farming plan versioning & task-event audit log.

Strict immutability contract:
- plan_versions, plan_tasks, and assessment_snapshots are NEVER updated in place.
- Task status changes are appended to plan_task_events; current status is derived
  from the latest event (falling back to plan_tasks.initial_status).
- dry_run=True performs ZERO database writes.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from v2.db.models import AssessmentSnapshot, Farm, PlanTask, PlanTaskEvent, PlanVersion

ALLOWED_TASK_STATUSES = {"pending", "due", "completed", "skipped"}


def _derive_task_states(db: Session, tasks: list[PlanTask]) -> list[dict[str, Any]]:
    """Derive current task status from append-only plan_task_events (no row mutation)."""
    if not tasks:
        return []
    task_ids = [t.id for t in tasks]
    events = (
        db.execute(
            select(PlanTaskEvent)
            .where(PlanTaskEvent.task_id.in_(task_ids))
            .order_by(PlanTaskEvent.created_at_utc.asc(), PlanTaskEvent.id.asc())
        )
        .scalars()
        .all()
    )
    events_by_task: dict[str, list[PlanTaskEvent]] = {}
    for ev in events:
        events_by_task.setdefault(ev.task_id, []).append(ev)

    out: list[dict[str, Any]] = []
    for t in tasks:
        t_events = events_by_task.get(t.id, [])
        current_status = t_events[-1].new_status if t_events else t.initial_status
        out.append(
            {
                "task_id": t.id,
                "stage_name": t.stage_name,
                "das": t.das,
                "due_date": t.due_date.isoformat(),
                "action_text": t.action_text,
                "initial_status": t.initial_status,
                "current_status": current_status,
                "event_count": len(t_events),
                "last_updated_utc": t_events[-1].created_at_utc.isoformat() if t_events else None,
            }
        )
    return out


def compute_plan_diff(
    previous_plan: dict[str, Any] | None,
    new_plan: dict[str, Any],
    previous_onset: dict[str, Any] | None,
    new_onset: dict[str, Any],
    previous_ml: dict[str, Any] | None = None,
    new_ml: dict[str, Any] | None = None,
) -> tuple[bool, dict[str, Any], list[str], str]:
    """Compare previous vs new plan deterministically.

    Returns (meaningful_change, diff_dict, change_reasons, trigger_type).
    """
    if previous_plan is None:
        return (
            True,
            {"is_initial_version": True},
            ["Initial season plan created from historical 2010-2025 climatology and onset analysis."],
            "INITIAL_PLAN",
        )

    changes: dict[str, Any] = {}
    reasons: list[str] = []
    trigger_type = "WEATHER_SHIFT"

    # Sowing date change
    prev_sow = previous_plan.get("sowing_date")
    new_sow = new_plan.get("sowing_date")
    if prev_sow != new_sow:
        changes["sowing_date"] = {"from": prev_sow, "to": new_sow}
        reasons.append(f"Sowing date changed from {prev_sow} to {new_sow}.")
        trigger_type = "USER_EDIT"

    # Onset status / delay change
    prev_os = (previous_onset or {}).get("status")
    new_os = new_onset.get("status")
    prev_delay = (previous_onset or {}).get("delay_days")
    new_delay = new_onset.get("delay_days")
    if prev_os != new_os:
        changes["onset_status"] = {"from": prev_os, "to": new_os}
        reasons.append(f"Monsoon onset status changed from {prev_os} to {new_os}.")
        if new_os in ("MODERATELY_DELAYED", "SEVERELY_DELAYED"):
            trigger_type = "ONSET_DELAY"
    elif (prev_delay is not None) != (new_delay is not None) or (
        prev_delay is not None and new_delay is not None and abs(new_delay - prev_delay) >= 3
    ):
        changes["onset_delay_days"] = {"from": prev_delay, "to": new_delay}
        reasons.append(f"Monsoon onset delay shifted from {prev_delay}d to {new_delay}d vs median.")
        trigger_type = "ONSET_DELAY"

    # Historical mean hazard index change
    prev_h = (previous_plan.get("summary_hazards") or {}).get("mean_hazard_index")
    new_h = (new_plan.get("summary_hazards") or {}).get("mean_hazard_index")
    if prev_h is not None and new_h is not None and abs(float(new_h) - float(prev_h)) >= 0.01:
        changes["mean_hazard_index"] = {
            "from": prev_h,
            "to": new_h,
            "delta": round(float(new_h) - float(prev_h), 3),
        }
        reasons.append(
            f"Mean multi-year stage hazard index shifted from {prev_h:.3f} to {new_h:.3f}."
        )

    # Optional ML risk band / probability changes (>= 0.10 or band transition)
    for key in ("dry_spell_14d", "excess_rain_14d"):
        p_entry = (previous_ml or {}).get(key) or {}
        n_entry = (new_ml or {}).get(key) or {}
        if not n_entry.get("available"):
            continue
        p_band, n_band = p_entry.get("risk_band"), n_entry.get("risk_band")
        p_prob, n_prob = p_entry.get("probability"), n_entry.get("probability")
        if p_band != n_band and p_band is not None:
            changes[f"{key}_band"] = {"from": p_band, "to": n_band}
            reasons.append(f"{key} ML risk band changed from {p_band} to {n_band}.")
            trigger_type = "ML_REASSESSMENT"
        elif (
            p_prob is not None
            and n_prob is not None
            and abs(float(n_prob) - float(p_prob)) >= 0.10
        ):
            changes[f"{key}_prob"] = {
                "from": round(float(p_prob), 4),
                "to": round(float(n_prob), 4),
            }
            reasons.append(
                f"{key} ML probability changed from {float(p_prob):.2f} to {float(n_prob):.2f}."
            )
            trigger_type = "ML_REASSESSMENT"

    # Candidate sowing dates changed (lowest historical hazard shift)
    prev_best = previous_plan.get("lowest_historical_hazard_sowing")
    new_best = new_plan.get("lowest_historical_hazard_sowing")
    if prev_best != new_best:
        changes["lowest_historical_hazard_sowing"] = {"from": prev_best, "to": new_best}
        reasons.append(
            f"Lowest-hazard historical sowing candidate shifted from {prev_best} to {new_best}."
        )

    # As-of-date live forecast state change
    prev_fc = (previous_plan.get("live_forecast_7d") or {}).get("data_type")
    new_fc = (new_plan.get("live_forecast_7d") or {}).get("data_type")
    if prev_fc != new_fc and new_fc == "LIVE_FORECAST_7D_OPEN_METEO":
        changes["live_forecast_attached"] = {"from": prev_fc, "to": new_fc}
        reasons.append("Live 7-day Open-Meteo forecast overlay attached to reassessment.")

    meaningful = bool(changes)
    return meaningful, changes, reasons, trigger_type


def get_latest_plan_version(db: Session, farm_id: str) -> PlanVersion | None:
    return (
        db.execute(
            select(PlanVersion)
            .where(PlanVersion.farm_id == farm_id)
            .order_by(PlanVersion.version_num.desc())
            .limit(1)
        )
        .scalar_one_or_none()
    )


def serialize_plan_version(db: Session, pv: PlanVersion) -> dict[str, Any]:
    tasks = (
        db.execute(
            select(PlanTask)
            .where(PlanTask.plan_version_id == pv.id)
            .order_by(PlanTask.das.asc(), PlanTask.id.asc())
        )
        .scalars()
        .all()
    )
    plan_data = json.loads(pv.plan_json)
    diff_data = json.loads(pv.diff_json)
    return {
        "plan_version_id": pv.id,
        "version_num": pv.version_num,
        "parent_version_id": pv.parent_version_id,
        "snapshot_id": pv.snapshot_id,
        "trigger_type": pv.trigger_type,
        "reason": pv.reason,
        "diff_summary": diff_data.get("changes", diff_data),
        "change_reasons": diff_data.get("change_reasons", []),
        "created_at_utc": pv.created_at_utc.isoformat(),
        "plan": plan_data,
        "tasks": _derive_task_states(db, tasks),
    }


def persist_reassessment(
    db: Session,
    farm: Farm,
    as_of_date: date,
    plan_payload: dict[str, Any],
    onset_payload: dict[str, Any],
    ml_summary: dict[str, Any] | None = None,
    user_reason: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Evaluate diff against latest PlanVersion; persist append-only rows unless dry_run=True."""
    prev_pv = get_latest_plan_version(db, farm.id)
    prev_plan = json.loads(prev_pv.plan_json) if prev_pv is not None else None
    prev_snap = db.get(AssessmentSnapshot, prev_pv.snapshot_id) if (prev_pv and prev_pv.snapshot_id) else None
    prev_onset = (
        json.loads(prev_snap.payload_json).get("onset")
        if prev_snap is not None
        else None
    )
    prev_ml = (
        json.loads(prev_snap.payload_json).get("ml")
        if prev_snap is not None
        else None
    )

    changed, changes, change_reasons, trigger_type = compute_plan_diff(
        previous_plan=prev_plan,
        new_plan=plan_payload,
        previous_onset=prev_onset,
        new_onset=onset_payload,
        previous_ml=prev_ml,
        new_ml=ml_summary,
    )
    if user_reason and user_reason.strip() and prev_pv is not None:
        if not changed:
            changed = True
            changes["explicit_user_reason"] = user_reason.strip()
            trigger_type = "USER_EDIT"
        change_reasons.append(f"User note: {user_reason.strip()}")

    combined_plan = dict(plan_payload)
    combined_plan["onset"] = onset_payload
    if ml_summary is not None:
        combined_plan["ml_signals"] = ml_summary

    if dry_run or not changed:
        return {
            "changed": changed,
            "dry_run": dry_run,
            "new_version_num": None if dry_run or not changed else None,
            "existing_version_num": prev_pv.version_num if prev_pv else None,
            "trigger_type": trigger_type if changed else "NO_CHANGE",
            "diff_summary": changes,
            "change_reasons": change_reasons if changed else ["No material change vs latest stored plan version."],
            "snapshot_id": None,
            "plan": combined_plan,
        }

    # Append-only write: new AssessmentSnapshot + new PlanVersion + immutable PlanTasks
    dry_entry = (ml_summary or {}).get("dry_spell_14d") or {}
    wet_entry = (ml_summary or {}).get("excess_rain_14d") or {}
    model_versions = {
        "dry_spell_14d": dry_entry.get("model_version"),
        "excess_rain_14d": wet_entry.get("model_version"),
    }

    snapshot = AssessmentSnapshot(
        farm_id=farm.id,
        as_of_date=as_of_date,
        input_source=plan_payload.get("data_type", "HISTORICAL_OBSERVED_FREQUENCY_2010_2025"),
        dry_prob=dry_entry.get("probability"),
        dry_band=dry_entry.get("risk_band"),
        wet_prob=wet_entry.get("probability"),
        wet_band=wet_entry.get("risk_band"),
        onset_delay_days=onset_payload.get("delay_days"),
        onset_status=onset_payload.get("status"),
        model_versions_json=json.dumps(model_versions, sort_keys=True),
        payload_json=json.dumps({"onset": onset_payload, "ml": ml_summary}, sort_keys=True),
    )
    db.add(snapshot)
    db.flush()

    max_ver = db.execute(
        select(func.coalesce(func.max(PlanVersion.version_num), 0)).where(
            PlanVersion.farm_id == farm.id
        )
    ).scalar_one()
    next_ver = int(max_ver) + 1

    pv = PlanVersion(
        farm_id=farm.id,
        version_num=next_ver,
        parent_version_id=prev_pv.id if prev_pv is not None else None,
        snapshot_id=snapshot.id,
        trigger_type=trigger_type,
        reason=user_reason.strip() if user_reason and user_reason.strip() else None,
        plan_json=json.dumps(combined_plan, sort_keys=True),
        diff_json=json.dumps({"changes": changes, "change_reasons": change_reasons}, sort_keys=True),
    )
    db.add(pv)
    db.flush()

    for t in plan_payload.get("tasks", []):
        db.add(
            PlanTask(
                plan_version_id=pv.id,
                stage_name=t["stage_name"],
                das=int(t["das"]),
                due_date=date.fromisoformat(t["due_date"]),
                action_text=t["action_text"],
                initial_status=t["initial_status"],
            )
        )

    db.commit()
    db.refresh(pv)
    serialized = serialize_plan_version(db, pv)
    return {
        "changed": True,
        "dry_run": False,
        "new_version_num": pv.version_num,
        "existing_version_num": prev_pv.version_num if prev_pv else None,
        "trigger_type": pv.trigger_type,
        "diff_summary": changes,
        "change_reasons": change_reasons,
        "snapshot_id": snapshot.id,
        "plan_version_id": pv.id,
        "plan": serialized["plan"],
        "tasks": serialized["tasks"],
    }


def append_task_status_event(
    db: Session,
    farm_id: str,
    task_id: str,
    user_id: str,
    new_status: str,
    note: str | None = None,
) -> dict[str, Any]:
    """Append a task status event without ever mutating PlanTask or PlanVersion rows."""
    cleaned_status = new_status.strip().lower()
    if cleaned_status not in ALLOWED_TASK_STATUSES:
        raise ValueError(
            "Invalid task status. Choose from: " + ", ".join(sorted(ALLOWED_TASK_STATUSES))
        )

    row = db.execute(
        select(PlanTask, PlanVersion)
        .join(PlanVersion, PlanTask.plan_version_id == PlanVersion.id)
        .where(PlanTask.id == task_id, PlanVersion.farm_id == farm_id)
    ).first()
    if row is None:
        raise LookupError("Task not found for this farm.")

    task, pv = row
    latest_event = (
        db.execute(
            select(PlanTaskEvent)
            .where(PlanTaskEvent.task_id == task.id)
            .order_by(PlanTaskEvent.created_at_utc.desc(), PlanTaskEvent.id.desc())
            .limit(1)
        )
        .scalar_one_or_none()
    )
    previous_status = latest_event.new_status if latest_event is not None else task.initial_status

    event = PlanTaskEvent(
        task_id=task.id,
        changed_by_user_id=user_id,
        previous_status=previous_status,
        new_status=cleaned_status,
        note=note.strip() if note and note.strip() else None,
    )
    db.add(event)
    db.commit()
    db.refresh(event)

    return {
        "event_id": event.id,
        "task_id": task.id,
        "plan_version_num": pv.version_num,
        "stage_name": task.stage_name,
        "previous_status": previous_status,
        "current_status": cleaned_status,
        "note": event.note,
        "recorded_at_utc": event.created_at_utc.isoformat(),
        "immutable_task_preserved": True,
    }


def list_plan_history(
    db: Session,
    farm_id: str,
    limit: int = 20,
    offset: int = 0,
) -> tuple[int, list[dict[str, Any]]]:
    total = int(
        db.execute(
            select(func.count(PlanVersion.id)).where(PlanVersion.farm_id == farm_id)
        ).scalar_one()
    )
    rows = (
        db.execute(
            select(PlanVersion)
            .where(PlanVersion.farm_id == farm_id)
            .order_by(PlanVersion.version_num.desc())
            .limit(limit)
            .offset(offset)
        )
        .scalars()
        .all()
    )
    items = []
    for pv in rows:
        diff_data = json.loads(pv.diff_json)
        items.append(
            {
                "plan_version_id": pv.id,
                "version_num": pv.version_num,
                "parent_version_id": pv.parent_version_id,
                "snapshot_id": pv.snapshot_id,
                "trigger_type": pv.trigger_type,
                "reason": pv.reason,
                "diff_summary": diff_data.get("changes", diff_data),
                "change_reasons": diff_data.get("change_reasons", []),
                "created_at_utc": pv.created_at_utc.isoformat(),
            }
        )
    return total, items
