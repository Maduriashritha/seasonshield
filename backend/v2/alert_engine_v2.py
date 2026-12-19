"""Milestone 4: Traceable multi-hazard alert engine with race-safe dedup & resolution.

Strictly enforces:
- Missing/NaN/unavailable inputs produce ZERO alerts (never synthesize risk).
- M3 scenario simulations are NEVER accepted or evaluated as real alerts.
- Deterministic dedup_key = sha256(farm_id|hazard_type|effective_window).
- Severity-specific cooldown buckets + immediate bypass on severity escalation.
- Database UNIQUE(dedup_key, severity_rank, cooldown_bucket) IntegrityError handling.
- Cleared hazards transition active -> resolved so future recurrences trigger cleanly.
- excess_rain_14d P2 v2.0.0 ML model capped at MODERATE (low resolution disclosed).
"""

from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from v2.config import get_alert_cooldown_hours
from v2.db.models import Alert, Farm, VillageLGD
from v2.notification_service import create_notification_for_alert
from v2.village_intelligence import build_spatial_provenance

HAZARD_TYPES = (
    "DELAYED_MONSOON_ONSET",
    "DRY_SPELL_ML_14D",
    "EXCESS_RAIN_ML_14D",
    "FORECAST_HEAVY_RAIN_7D",
    "HEAT_STRESS_FORECAST_7D",
    "SEASON_PLAN_CHANGE",
)

SEVERITY_RANK: dict[str, int] = {
    "INFO": 1,
    "MODERATE": 2,
    "HIGH": 3,
    "CRITICAL": 4,
}


def compute_dedup_key(farm_id: str, hazard_type: str, effective_window: str) -> str:
    raw = f"{farm_id}|{hazard_type}|{effective_window}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def compute_cooldown_bucket(now_utc: datetime, severity: str, cooldown_hours: dict[str, int]) -> str:
    hours = int(cooldown_hours.get(severity, 24))
    bucket = int(now_utc.timestamp()) // (hours * 3600)
    return f"{severity}:{hours}h:{bucket}"


def _is_finite_num(val: Any) -> bool:
    try:
        return val is not None and math.isfinite(float(val))
    except (TypeError, ValueError):
        return False


def evaluate_hazard_candidates(
    farm: Farm,
    as_of_iso: str,
    onset: dict[str, Any] | None,
    ml_signals: dict[str, Any] | None,
    forecast_7d: dict[str, Any] | None,
    plan_diff: dict[str, Any] | None,
    previous_ml: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], set[str]]:
    """Evaluate all supported multi-hazard alert rules for one farm.

    Returns (triggered_candidates, evaluated_hazards_set).
    Hazards whose required input data are missing/unavailable are NOT placed in
    evaluated_hazards_set so existing active alerts are NOT falsely auto-resolved
    solely due to a temporary outage!
    """
    triggered: list[dict[str, Any]] = []
    evaluated: set[str] = set()
    season_window = str(as_of_iso[:4])
    day_window = as_of_iso

    # 1. Delayed Monsoon Onset (RAINFALL_HEURISTIC_NOT_OFFICIAL_IMD)
    if onset and onset.get("status") in {"EARLY", "NORMAL", "MODERATELY_DELAYED", "SEVERELY_DELAYED", "NOT_YET_DETECTED"}:
        if onset.get("missing_days_in_window", 0) <= 5:
            evaluated.add("DELAYED_MONSOON_ONSET")
            o_status = onset["status"]
            delay = onset.get("delay_days")
            if o_status in ("MODERATELY_DELAYED", "SEVERELY_DELAYED") and _is_finite_num(delay):
                sev = "HIGH" if o_status == "SEVERELY_DELAYED" else "MODERATE"
                triggered.append(
                    {
                        "hazard_type": "DELAYED_MONSOON_ONSET",
                        "severity": sev,
                        "effective_window": f"season:{season_window}",
                        "title": f"Delayed monsoon onset ({o_status.replace('_', ' ').title()})",
                        "what_changed": f"Monsoon onset heuristic classified {o_status} ({int(delay):+d}d vs median).",
                        "why_triggered": (
                            f"Delay {int(delay)}d crossed {'+15d HIGH' if sev == 'HIGH' else '+7d MODERATE'} threshold "
                            f"using leave-target-year-out 2010-2025 baseline."
                        ),
                        "data_source": "RAINFALL_HEURISTIC_NOT_OFFICIAL_IMD (NASA_POWER_12_DISTRICTS)",
                        "recommended_action": (
                            "Review delayed-sowing candidates and consider shorter-duration verified varieties "
                            "where seed is not yet sown (confirm with local KVK/PJTSAU bulletin)."
                        ),
                        "uncertainty_note": (
                            "Heuristic rainfall rule (~50 km grid), NOT official IMD synoptic onset declaration."
                        ),
                        "evidence": {
                            "onset_status": o_status,
                            "delay_days": int(delay),
                            "median_onset_date": onset.get("median_onset_date"),
                            "is_false_onset": bool(onset.get("is_false_onset")),
                        },
                    }
                )

    # 2. Dry Spell 14d ML (v3.0.0 LogisticRegression + Platt)
    dry = (ml_signals or {}).get("dry_spell_14d") or {}
    if dry.get("available") and _is_finite_num(dry.get("probability")):
        evaluated.add("DRY_SPELL_ML_14D")
        prob = float(dry["probability"])
        prev_prob = ((previous_ml or {}).get("dry_spell_14d") or {}).get("probability")
        jump = (prob - float(prev_prob)) if _is_finite_num(prev_prob) else None
        if prob >= 0.35 or (jump is not None and jump >= 0.10 and prob >= 0.25):
            sev = "HIGH" if prob >= 0.55 else "MODERATE"
            change_txt = (
                f"dry_spell_14d probability moved from {float(prev_prob):.2f} to {prob:.2f} ({jump:+.2f})."
                if jump is not None
                else f"dry_spell_14d probability assessed at {prob:.2f} ({dry.get('risk_band')})."
            )
            triggered.append(
                {
                    "hazard_type": "DRY_SPELL_ML_14D",
                    "severity": sev,
                    "effective_window": f"14d:{day_window}",
                    "title": f"{'High' if sev == 'HIGH' else 'Moderate'} 14-day dry-spell risk",
                    "what_changed": change_txt,
                    "why_triggered": (
                        f"Calibrated probability {prob:.2f} crossed {'0.55 HIGH' if sev == 'HIGH' else '0.35 MODERATE'} threshold"
                        + (f" with {jump:+.2f} increase." if jump is not None and jump >= 0.10 else ".")
                    ),
                    "data_source": f"ML_DRY_SPELL_14D ({dry.get('model_version') or 'v3.0.0'})",
                    "recommended_action": (
                        f"Inspect soil moisture for {farm.crop}; prepare moisture conservation or supplemental "
                        "irrigation if your declared water source permits (water capacity unverified)."
                    ),
                    "uncertainty_note": (
                        "12-district ML training support; calibrated probability, NOT a guaranteed field outcome."
                    ),
                    "evidence": {
                        "probability": round(prob, 4),
                        "risk_band": dry.get("risk_band"),
                        "previous_probability": round(float(prev_prob), 4) if _is_finite_num(prev_prob) else None,
                        "model_version": dry.get("model_version"),
                    },
                }
            )

    # 3. Excess Rain 14d ML (P2 v2.0.0 — CAPPED at MODERATE due to low resolution!)
    wet = (ml_signals or {}).get("excess_rain_14d") or {}
    if wet.get("available") and _is_finite_num(wet.get("probability")):
        evaluated.add("EXCESS_RAIN_ML_14D")
        wprob = float(wet["probability"])
        if wprob >= 0.55:
            triggered.append(
                {
                    "hazard_type": "EXCESS_RAIN_ML_14D",
                    "severity": "MODERATE",  # Strictly capped below HIGH/CRITICAL
                    "effective_window": f"14d:{day_window}",
                    "title": "Elevated 14-day excess-rainfall signal (low-resolution model)",
                    "what_changed": f"excess_rain_14d probability assessed at {wprob:.2f} ({wet.get('risk_band')}).",
                    "why_triggered": "Crossed 0.55 MODERATE advisory threshold (capped at MODERATE pending model upgrade).",
                    "data_source": f"ML_EXCESS_RAIN_14D_LOW_RES ({wet.get('model_version') or 'v2.0.0'})",
                    "recommended_action": (
                        "Inspect field drainage channels proactively and cross-check live 7-day forecast before heavy operations."
                    ),
                    "uncertainty_note": (
                        "P2 v2.0.0 4-tree ExtraTrees model has weak probability resolution; severity is capped at MODERATE."
                    ),
                    "evidence": {
                        "probability": round(wprob, 4),
                        "risk_band": wet.get("risk_band"),
                        "model_version": wet.get("model_version"),
                        "severity_cap": "MODERATE",
                    },
                }
            )

    # 4 & 5. Live 7-day Open-Meteo Forecast hazards (heavy rain & heat stress)
    if forecast_7d and forecast_7d.get("available"):
        max_day_rain = forecast_7d.get("max_daily_precip_mm")
        total_rain = forecast_7d.get("total_precip_mm")
        if _is_finite_num(max_day_rain) and _is_finite_num(total_rain):
            evaluated.add("FORECAST_HEAVY_RAIN_7D")
            mdr = float(max_day_rain)
            tot = float(total_rain)
            if mdr >= 64.5 or tot >= 120.0:
                sev = "CRITICAL" if mdr >= 115.6 else "MODERATE"
                triggered.append(
                    {
                        "hazard_type": "FORECAST_HEAVY_RAIN_7D",
                        "severity": sev,
                        "effective_window": f"7d_fc:{day_window}",
                        "title": (
                            "Very heavy 7-day rainfall forecast"
                            if sev == "CRITICAL"
                            else "Heavy 7-day rainfall forecast"
                        ),
                        "what_changed": f"7-day forecast shows peak day {mdr:.1f} mm and 7-day total {tot:.1f} mm.",
                        "why_triggered": (
                            f"Peak daily rainfall >= {'115.6 mm CRITICAL' if sev == 'CRITICAL' else '64.5 mm (or 7d sum >= 120 mm) MODERATE'}."
                        ),
                        "data_source": "LIVE_FORECAST_7D_OPEN_METEO",
                        "recommended_action": (
                            "Clear drainage outlets immediately, avoid fertilizer/pesticide spraying ahead of downpour, "
                            "and protect harvested produce."
                        ),
                        "uncertainty_note": "Short-range numerical forecast (~11 km grid); subject to rapid convective changes.",
                        "evidence": {
                            "max_daily_precip_mm": round(mdr, 1),
                            "total_precip_mm": round(tot, 1),
                            "days_count": forecast_7d.get("days_count"),
                        },
                    }
                )

        max_tmax = forecast_7d.get("max_tmax_c")
        if _is_finite_num(max_tmax):
            evaluated.add("HEAT_STRESS_FORECAST_7D")
            mt = float(max_tmax)
            if mt >= 36.0:
                sev = "HIGH" if mt >= 40.0 else "MODERATE"
                triggered.append(
                    {
                        "hazard_type": "HEAT_STRESS_FORECAST_7D",
                        "severity": sev,
                        "effective_window": f"7d_fc:{day_window}",
                        "title": f"{'Severe' if sev == 'HIGH' else 'Elevated'} 7-day heat stress forecast",
                        "what_changed": f"7-day forecast peak daytime temperature reaches {mt:.1f} C.",
                        "why_triggered": f"Peak Tmax crossed {'40.0 C HIGH' if sev == 'HIGH' else '36.0 C MODERATE'} threshold.",
                        "data_source": "LIVE_FORECAST_7D_OPEN_METEO",
                        "recommended_action": (
                            f"Monitor {farm.crop} during flowering/grain-fill for moisture stress; schedule light irrigation "
                            "during cooler hours if water source permits."
                        ),
                        "uncertainty_note": "Forecast temperature is grid-scale (~11 km), not canopy microclimate.",
                        "evidence": {"max_tmax_c": round(mt, 1)},
                    }
                )

    # 6. Material Season Plan Change (from M2 immutable diff)
    if plan_diff and plan_diff.get("changed") and plan_diff.get("trigger_type") not in (None, "INITIAL_PLAN", "NO_CHANGE"):
        evaluated.add("SEASON_PLAN_CHANGE")
        reasons = plan_diff.get("change_reasons") or ["Season plan updated due to material input change."]
        summary = plan_diff.get("diff_summary") or {}
        has_big_hazard = (
            _is_finite_num((summary.get("mean_hazard_index") or {}).get("delta"))
            and abs(float(summary["mean_hazard_index"]["delta"])) >= 0.05
        )
        sev = "MODERATE" if (plan_diff.get("trigger_type") in ("ONSET_DELAY", "ML_REASSESSMENT") or has_big_hazard) else "INFO"
        triggered.append(
            {
                "hazard_type": "SEASON_PLAN_CHANGE",
                "severity": sev,
                "effective_window": f"plan_v:{plan_diff.get('new_version_num') or day_window}",
                "title": f"Season plan revised (v{plan_diff.get('new_version_num') or 'preview'})",
                "what_changed": " ".join(reasons[:3]),
                "why_triggered": f"Material plan transition ({plan_diff.get('trigger_type')}).",
                "data_source": "M2_IMMUTABLE_PLAN_VERSION_DIFF",
                "recommended_action": "Open your updated season plan to review shifted stages, tasks, and recommendations.",
                "uncertainty_note": "Plan diff reflects underlying historical/forecast/ML inputs; not a yield guarantee.",
                "evidence": {"trigger_type": plan_diff.get("trigger_type"), "diff_summary": summary},
            }
        )

    return triggered, evaluated


def persist_farm_alerts(
    db: Session,
    farm: Farm,
    village: VillageLGD,
    candidates: list[dict[str, Any]],
    evaluated_hazards: set[str],
    now_utc: datetime,
    cooldown_hours: dict[str, int],
    snapshot_id: str | None = None,
    job_run_id: str | None = None,
    dry_run: bool = False,
) -> dict[str, int]:
    """Persist new/escalated alerts, suppress duplicates in cooldown, resolve cleared hazards.

    Caller commits the surrounding per-farm transaction (or calls inside a transaction).
    """
    counts = {"emitted": 0, "suppressed": 0, "resolved": 0}
    triggered_by_hazard = {c["hazard_type"]: c for c in candidates}
    prov_dict = build_spatial_provenance(village.soil_status, "FARM").model_dump()
    prov_json = json.dumps(prov_dict, sort_keys=True)

    # 1. Resolve previously active alerts whose hazard was EVALUATED cleanly and cleared
    for hz in evaluated_hazards:
        if hz in triggered_by_hazard:
            continue
        open_alerts = (
            db.execute(
                select(Alert).where(
                    Alert.farm_id == farm.id,
                    Alert.hazard_type == hz,
                    Alert.status == "active",
                )
            )
            .scalars()
            .all()
        )
        for old in open_alerts:
            counts["resolved"] += 1
            if not dry_run:
                old.status = "resolved"
                old.resolved_at_utc = now_utc

    # 2. Evaluate dedup, cooldown & immediate severity escalation for each triggered candidate
    for cand in candidates:
        hz = cand["hazard_type"]
        sev = cand["severity"]
        sev_rank = SEVERITY_RANK[sev]
        eff_win = cand["effective_window"]
        dedup_key = compute_dedup_key(farm.id, hz, eff_win)
        bucket = compute_cooldown_bucket(now_utc, sev, cooldown_hours)
        cooldown_delta = timedelta(hours=int(cooldown_hours.get(sev, 24)))

        # Latest non-resolved alert for same (farm, hazard, effective_window)
        prev = (
            db.execute(
                select(Alert)
                .where(
                    Alert.dedup_key == dedup_key,
                    Alert.status != "resolved",
                )
                .order_by(Alert.created_at_utc.desc(), Alert.severity_rank.desc())
                .limit(1)
            )
            .scalar_one_or_none()
        )

        escalated_from_id: str | None = None
        what_changed = cand["what_changed"]
        if prev is not None:
            prev_ts = prev.assessed_at_utc
            if prev_ts.tzinfo is None:
                prev_ts = prev_ts.replace(tzinfo=timezone.utc)
            within_cooldown = (now_utc - prev_ts) < cooldown_delta
            if within_cooldown:
                if sev_rank > prev.severity_rank:
                    # Immediate bypass on severity escalation!
                    escalated_from_id = prev.id
                    what_changed = f"Escalated from {prev.severity} to {sev}. {what_changed}"
                else:
                    counts["suppressed"] += 1
                    continue

        if dry_run:
            counts["emitted"] += 1
            continue

        # Savepoint handles race-condition IntegrityError cleanly without rolling back sibling alerts
        alert_obj = Alert(
            farm_id=farm.id,
            user_id=farm.user_id,
            snapshot_id=snapshot_id,
            job_run_id=job_run_id,
            hazard_type=hz,
            severity=sev,
            severity_rank=sev_rank,
            dedup_key=dedup_key,
            cooldown_bucket=bucket,
            effective_window=eff_win,
            title=cand["title"],
            what_changed=what_changed,
            why_triggered=cand["why_triggered"],
            data_source=cand["data_source"],
            recommended_action=cand["recommended_action"],
            uncertainty_note=cand["uncertainty_note"],
            spatial_provenance_json=prov_json,
            evidence_json=json.dumps(cand.get("evidence") or {}, sort_keys=True),
            escalated_from_alert_id=escalated_from_id,
            status="active",
            assessed_at_utc=now_utc,
            created_at_utc=now_utc,
        )
        try:
            with db.begin_nested():
                db.add(alert_obj)
                db.flush()
                create_notification_for_alert(db, alert_obj)
            counts["emitted"] += 1
        except IntegrityError:
            counts["suppressed"] += 1

    return counts
