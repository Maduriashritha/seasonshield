"""Milestone 4 (Option A): Synchronous CLI/cron reassessment runner with DB lease lock.

Zero external daemons (no APScheduler, Celery, or Redis).
Usage (from backend/ using .venv-ml):
    .venv-ml/Scripts/python.exe -m v2.reassessment_runner [--dry-run] [--include-live-forecast] [--no-ml] [--resume-from <run_id>]
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import socket
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from v2.alert_engine_v2 import evaluate_hazard_candidates, persist_farm_alerts
from v2.config import (
    get_alert_cooldown_hours,
    get_job_lease_seconds,
    get_job_max_retries,
)
from v2.db.models import AssessmentSnapshot, Farm, JobFarmAttempt, JobLock, JobRun, VillageLGD
from v2.db.session import get_session_factory
from v2.monsoon_onset import analyze_monsoon_onset, resolve_nearest_reference_district
from v2.plan_versioning import get_latest_plan_version, persist_reassessment
from v2.season_planner import build_season_plan

logger = logging.getLogger("seasonshield.v2.runner")
DEFAULT_LOCK_NAME = "farm_reassessment"


class LeaseLostError(RuntimeError):
    """Raised when a running job loses its DB lease ownership (fencing violation)."""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _new_owner_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:12]}"


def _log_event(event: str, **fields: Any) -> None:
    payload = {"event": event, "ts_utc": _utcnow().isoformat(), **fields}
    logger.info(json.dumps(payload, sort_keys=True, default=str))


# ---------------------------------------------------------------------------
# Portable Atomic DB Lease Lock (SQLite WAL + PostgreSQL compatible)
# ---------------------------------------------------------------------------


def acquire_lease(
    db: Session,
    lock_name: str,
    owner_id: str,
    lease_seconds: int,
    now_utc: datetime | None = None,
) -> bool:
    """Atomically acquire or recover an expired lease lock."""
    now = now_utc or _utcnow()
    expires = now + timedelta(seconds=lease_seconds)

    # 1. CAS reclaim if an expired lock row already exists.
    res = db.execute(
        update(JobLock)
        .where(JobLock.lock_name == lock_name, JobLock.expires_at_utc < now)
        .values(
            owner_id=owner_id,
            acquired_at_utc=now,
            heartbeat_at_utc=now,
            expires_at_utc=expires,
        )
    )
    if res.rowcount == 1:
        db.commit()
        return True
    db.rollback()

    # 2. Otherwise try atomic INSERT (fails with IntegrityError if active holder exists).
    try:
        db.add(
            JobLock(
                lock_name=lock_name,
                owner_id=owner_id,
                acquired_at_utc=now,
                heartbeat_at_utc=now,
                expires_at_utc=expires,
            )
        )
        db.commit()
        return True
    except IntegrityError:
        db.rollback()
        return False


def renew_lease(
    db: Session,
    lock_name: str,
    owner_id: str,
    lease_seconds: int,
    now_utc: datetime | None = None,
) -> bool:
    """Owner-checked heartbeat renewal. Returns False if lease ownership was lost."""
    now = now_utc or _utcnow()
    expires = now + timedelta(seconds=lease_seconds)
    res = db.execute(
        update(JobLock)
        .where(JobLock.lock_name == lock_name, JobLock.owner_id == owner_id)
        .values(heartbeat_at_utc=now, expires_at_utc=expires)
    )
    db.commit()
    return res.rowcount == 1


def release_lease(db: Session, lock_name: str, owner_id: str) -> bool:
    """Owner-checked release — NEVER deletes another runner's lock."""
    res = db.execute(
        delete(JobLock).where(JobLock.lock_name == lock_name, JobLock.owner_id == owner_id)
    )
    db.commit()
    return res.rowcount == 1


# ---------------------------------------------------------------------------
# Default Fetchers (injectable in tests; zero farm-specific state in caches)
# ---------------------------------------------------------------------------


def _default_forecast_fetcher(lat: float, lon: float) -> dict[str, Any]:
    from services.historical_weather import fetch_open_meteo_forecast

    fc = fetch_open_meteo_forecast(lat, lon, forecast_days=7)
    if not fc or not fc.get("success", False):
        return {
            "available": False,
            "data_type": "LIVE_FORECAST_UNAVAILABLE",
            "reason": (fc or {}).get("message", "Live forecast unavailable."),
        }
    days = fc.get("daily", []) or fc.get("forecast", [])
    if not days:
        return {"available": False, "data_type": "LIVE_FORECAST_UNAVAILABLE", "reason": "Empty forecast."}
    rain_vals = [float(d["precipitation_mm"]) for d in days if d.get("precipitation_mm") is not None]
    tmax_vals = [float(d["temp_max_c"]) for d in days if d.get("temp_max_c") is not None]
    return {
        "available": True,
        "data_type": "LIVE_FORECAST_7D_OPEN_METEO",
        "days_count": len(days),
        "total_precip_mm": round(sum(rain_vals), 1) if rain_vals else None,
        "max_daily_precip_mm": round(max(rain_vals), 1) if rain_vals else None,
        "max_tmax_c": round(max(tmax_vals), 1) if tmax_vals else None,
    }


def _default_ml_fetcher(lat: float, lon: float, as_of_date: date) -> dict[str, Any]:
    from services.ml_service import predict_weather_risk

    out: dict[str, Any] = {}
    for target in ("dry_spell_14d", "excess_rain_14d"):
        res = predict_weather_risk(
            latitude=lat,
            longitude=lon,
            target=target,
            as_of_date=as_of_date.isoformat(),
        )
        out[target] = {
            "available": bool(res.get("available", False)),
            "model_version": res.get("model_version"),
            "probability": res.get("probability"),
            "risk_band": res.get("risk_band"),
        }
    return out


def _call_with_retry(
    fn: Callable[[], dict[str, Any]],
    max_retries: int,
    base_delay_s: float = 0.25,
) -> tuple[dict[str, Any], int]:
    last_exc: Exception | None = None
    for attempt in range(1, max_retries + 2):
        try:
            return fn(), attempt
        except Exception as exc:
            last_exc = exc
            if attempt <= max_retries:
                time.sleep(base_delay_s * (2 ** (attempt - 1)))
    assert last_exc is not None
    raise last_exc


def run_reassessment_job(
    db_factory: Callable[[], Session] | None = None,
    *,
    as_of_date: date | None = None,
    trigger_source: str = "cli",
    dry_run: bool = False,
    include_live_forecast: bool = False,
    include_ml_signals: bool = True,
    resume_from_run_id: str | None = None,
    lock_name: str = DEFAULT_LOCK_NAME,
    lease_seconds: int | None = None,
    max_retries: int | None = None,
    forecast_fetcher: Callable[[float, float], dict[str, Any]] | None = None,
    ml_fetcher: Callable[[float, float, date], dict[str, Any]] | None = None,
    onset_fetcher: Callable[[float, float, int, date | None], dict[str, Any]] | None = None,
    now_provider: Callable[[], datetime] | None = None,
    owner_id: str | None = None,
) -> dict[str, Any]:
    """Execute one idempotent, lease-protected, dual-layer cached reassessment run."""
    session_factory = db_factory or get_session_factory()
    lease_sec = lease_seconds if lease_seconds is not None else get_job_lease_seconds()
    retries = max_retries if max_retries is not None else get_job_max_retries()
    cooldowns = get_alert_cooldown_hours()
    now_fn = now_provider or _utcnow
    my_owner = owner_id or _new_owner_id()
    eff_as_of = as_of_date or now_fn().date()
    onset_year = eff_as_of.year if 2010 <= eff_as_of.year <= 2025 else 2025

    fc_fn = forecast_fetcher or _default_forecast_fetcher
    ml_fn = ml_fetcher or _default_ml_fetcher
    on_fn = onset_fetcher or (
        lambda lat, lon, yr, aod: analyze_monsoon_onset(
            latitude=lat,
            longitude=lon,
            year=yr,
            as_of_date=aod,
            exclude_target_from_baseline=True,
        )
    )

    with session_factory() as lock_db:
        if not acquire_lease(lock_db, lock_name, my_owner, lease_sec, now_fn()):
            _log_event("reassessment_skipped_locked", lock_name=lock_name, owner_id=my_owner)
            return {
                "status": "skipped_locked",
                "job_run_id": None,
                "lock_name": lock_name,
                "dry_run": dry_run,
            }

    job_run_id: str | None = None
    try:
        with session_factory() as db:
            # Resolve resume skip set (retry ONLY failed/unprocessed farms)
            skip_farm_ids: set[str] = set()
            if resume_from_run_id:
                parent_run = db.get(JobRun, resume_from_run_id)
                if parent_run is None:
                    raise ValueError(f"resume_from_run_id '{resume_from_run_id}' not found.")
                done_rows = db.execute(
                    select(JobFarmAttempt.farm_id).where(
                        JobFarmAttempt.job_run_id == resume_from_run_id,
                        JobFarmAttempt.status.in_(("succeeded", "skipped_missing_data")),
                    )
                ).all()
                skip_farm_ids = {r[0] for r in done_rows}
                trigger_source = "resume"

            farm_rows = db.execute(
                select(Farm, VillageLGD)
                .join(VillageLGD, Farm.village_id == VillageLGD.id)
                .where(Farm.active.is_(True))
                .order_by(Farm.nearest_grid_key, Farm.id)
            ).all()

            eligible = [(f, v) for f, v in farm_rows if f.id not in skip_farm_ids]
            grid_keys = {f.nearest_grid_key for f, _ in eligible}

            ref_by_farm: dict[str, dict[str, Any]] = {}
            ref_districts: set[str] = set()
            for f, _v in eligible:
                ref = resolve_nearest_reference_district(f.lat, f.lon)
                ref_by_farm[f.id] = ref
                ref_districts.add(ref["reference_district"])

            run = JobRun(
                job_name=lock_name,
                trigger_source=trigger_source,
                parent_job_run_id=resume_from_run_id,
                status="running",
                dry_run=dry_run,
                as_of_date=eff_as_of,
                include_live_forecast=include_live_forecast,
                include_ml_signals=include_ml_signals,
                grid_cells_total=len(grid_keys),
                reference_districts_total=len(ref_districts),
                farms_total=len(eligible),
                started_at_utc=now_fn(),
            )
            db.add(run)
            db.commit()
            db.refresh(run)
            job_run_id = run.id

        # Dual-layer read-only caches (ZERO farm-specific attributes stored inside!)
        forecast_cache: dict[str, tuple[dict[str, Any], int]] = {}
        reference_cache: dict[str, tuple[dict[str, Any] | None, dict[str, Any] | None, int]] = {}

        succeeded = skipped_missing = failed = 0
        emitted_total = suppressed_total = resolved_total = 0
        errors_sample: list[str] = []

        for farm, village in eligible:
            t0 = time.perf_counter()
            grid_key = farm.nearest_grid_key
            ref_info = ref_by_farm[farm.id]
            ref_dist = ref_info["reference_district"]
            attempt_count = 1

            # Heartbeat + fencing check before processing each farm
            with session_factory() as hb_db:
                if not renew_lease(hb_db, lock_name, my_owner, lease_sec, now_fn()):
                    raise LeaseLostError(
                        f"Lease '{lock_name}' lost during run '{job_run_id}'; aborting safely."
                    )

            try:
                # Layer 1 cache: Open-Meteo 7d forecast (1 call per 0.25-deg grid cell)
                fc_data: dict[str, Any] | None = None
                if include_live_forecast:
                    if grid_key not in forecast_cache:
                        try:
                            fc_res, tries = _call_with_retry(
                                lambda lat=farm.lat, lon=farm.lon: fc_fn(lat, lon),
                                max_retries=retries,
                            )
                            forecast_cache[grid_key] = (fc_res, tries)
                        except Exception as exc:
                            forecast_cache[grid_key] = (
                                {"available": False, "reason": type(exc).__name__},
                                retries + 1,
                            )
                    fc_data, fc_tries = forecast_cache[grid_key]
                    attempt_count = max(attempt_count, fc_tries)

                # Layer 2 cache: onset + ML (1 call per reference district, max 12!)
                if ref_dist not in reference_cache:
                    ref_lat = ref_info["reference_lat"]
                    ref_lon = ref_info["reference_lon"]
                    on_res, on_tries = _call_with_retry(
                        lambda la=ref_lat, lo=ref_lon: on_fn(
                            la,
                            lo,
                            onset_year,
                            eff_as_of if eff_as_of.year == onset_year else None,
                        ),
                        max_retries=retries,
                    )
                    ml_res: dict[str, Any] | None = None
                    ml_tries = 1
                    if include_ml_signals:
                        ml_res, ml_tries = _call_with_retry(
                            lambda la=ref_lat, lo=ref_lon: ml_fn(la, lo, eff_as_of),
                            max_retries=retries,
                        )
                    reference_cache[ref_dist] = (on_res, ml_res, max(on_tries, ml_tries))

                onset_data, ml_data, ref_tries = reference_cache[ref_dist]
                attempt_count = max(attempt_count, ref_tries)

                # Missing-data gate: if onset AND ML AND forecast are all unavailable -> skip cleanly
                onset_ok = bool(onset_data and onset_data.get("missing_days_in_window", 99) <= 5)
                ml_ok = bool(
                    ml_data and any((v or {}).get("available") for v in ml_data.values())
                )
                fc_ok = bool(fc_data and fc_data.get("available"))
                if not (onset_ok or ml_ok or fc_ok):
                    with session_factory() as db:
                        db.add(
                            JobFarmAttempt(
                                job_run_id=job_run_id,
                                farm_id=farm.id,
                                grid_key=grid_key,
                                reference_district=ref_dist,
                                status="skipped_missing_data",
                                attempt_count=attempt_count,
                                duration_ms=int((time.perf_counter() - t0) * 1000),
                            )
                        )
                        db.commit()
                    skipped_missing += 1
                    continue

                # Build farm-specific season plan (NEVER shared across farms!)
                soil_profile = (
                    json.loads(village.soil_profile_json) if village.soil_profile_json else None
                )
                plan_payload = build_season_plan(
                    latitude=farm.lat,
                    longitude=farm.lon,
                    crop=farm.crop,
                    sowing_date=farm.sowing_date,
                    soil_status=village.soil_status,
                    soil_profile=soil_profile,
                    variety=farm.variety,
                    include_live_forecast=False,  # injected from Layer-1 cache below
                    as_of_date=eff_as_of,
                )
                if fc_data is not None:
                    plan_payload["live_forecast_7d"] = fc_data

                # Step 1 (M2 internal commit): append-only snapshot + plan_version
                with session_factory() as db:
                    prev_pv = get_latest_plan_version(db, farm.id)
                    prev_ml = None
                    if prev_pv and prev_pv.snapshot_id:
                        prev_snap = db.get(AssessmentSnapshot, prev_pv.snapshot_id)
                        if prev_snap is not None:
                            prev_ml = json.loads(prev_snap.payload_json).get("ml")

                    plan_diff = persist_reassessment(
                        db=db,
                        farm=farm,
                        as_of_date=eff_as_of,
                        plan_payload=plan_payload,
                        onset_payload=onset_data or {},
                        ml_summary=ml_data,
                        dry_run=dry_run,
                    )

                # Step 2 (atomic alert + notification + attempt TX)
                with session_factory() as db:
                    if not renew_lease(db, lock_name, my_owner, lease_sec, now_fn()):
                        raise LeaseLostError(
                            f"Lease '{lock_name}' lost before alert write for farm '{farm.id}'."
                        )
                    candidates, evaluated = evaluate_hazard_candidates(
                        farm=farm,
                        as_of_iso=eff_as_of.isoformat(),
                        onset=onset_data,
                        ml_signals=ml_data,
                        forecast_7d=fc_data,
                        plan_diff=plan_diff,
                        previous_ml=prev_ml,
                    )
                    ac = persist_farm_alerts(
                        db=db,
                        farm=farm,
                        village=village,
                        candidates=candidates,
                        evaluated_hazards=evaluated,
                        now_utc=now_fn(),
                        cooldown_hours=cooldowns,
                        snapshot_id=plan_diff.get("snapshot_id"),
                        job_run_id=job_run_id,
                        dry_run=dry_run,
                    )
                    db.add(
                        JobFarmAttempt(
                            job_run_id=job_run_id,
                            farm_id=farm.id,
                            grid_key=grid_key,
                            reference_district=ref_dist,
                            status="succeeded",
                            attempt_count=attempt_count,
                            snapshot_id=plan_diff.get("snapshot_id"),
                            duration_ms=int((time.perf_counter() - t0) * 1000),
                        )
                    )
                    db.commit()

                succeeded += 1
                emitted_total += ac["emitted"]
                suppressed_total += ac["suppressed"]
                resolved_total += ac["resolved"]

            except LeaseLostError:
                raise
            except Exception as exc:
                failed += 1
                err_name = type(exc).__name__
                err_msg = str(exc)[:300]
                errors_sample.append(f"{farm.id}:{err_name}")
                with session_factory() as db:
                    db.add(
                        JobFarmAttempt(
                            job_run_id=job_run_id,
                            farm_id=farm.id,
                            grid_key=grid_key,
                            reference_district=ref_dist,
                            status="failed",
                            attempt_count=attempt_count,
                            duration_ms=int((time.perf_counter() - t0) * 1000),
                            error_type=err_name,
                            error_message=err_msg,
                        )
                    )
                    db.commit()
                _log_event(
                    "reassessment_farm_failed",
                    job_run_id=job_run_id,
                    farm_id=farm.id,
                    grid_key=grid_key,
                    error_type=err_name,
                )

        if failed == 0:
            final_status = "completed"
        elif succeeded > 0 or skipped_missing > 0:
            final_status = "partial_failure"
        else:
            final_status = "failed"

        with session_factory() as db:
            run_row = db.get(JobRun, job_run_id)
            if run_row is not None:
                run_row.status = final_status
                run_row.farms_succeeded = succeeded
                run_row.farms_skipped_missing = skipped_missing
                run_row.farms_failed = failed
                run_row.alerts_emitted = emitted_total
                run_row.alerts_suppressed_dedup = suppressed_total
                run_row.alerts_resolved = resolved_total
                run_row.finished_at_utc = now_fn()
                run_row.error_summary = "; ".join(errors_sample[:10]) if errors_sample else None
                db.commit()

        summary = {
            "job_run_id": job_run_id,
            "parent_job_run_id": resume_from_run_id,
            "status": final_status,
            "dry_run": dry_run,
            "as_of_date": eff_as_of.isoformat(),
            "grid_cells_total": len(grid_keys),
            "reference_districts_total": len(ref_districts),
            "farms_total": len(eligible),
            "farms_succeeded": succeeded,
            "farms_skipped_missing": skipped_missing,
            "farms_failed": failed,
            "alerts_emitted": emitted_total,
            "alerts_suppressed_dedup": suppressed_total,
            "alerts_resolved": resolved_total,
        }
        _log_event("reassessment_finished", **summary)
        return summary

    except LeaseLostError as exc:
        if job_run_id is not None:
            with session_factory() as db:
                run_row = db.get(JobRun, job_run_id)
                if run_row is not None:
                    run_row.status = "failed"
                    run_row.finished_at_utc = now_fn()
                    run_row.error_summary = str(exc)[:300]
                    db.commit()
        raise
    finally:
        with session_factory() as rel_db:
            release_lease(rel_db, lock_name, my_owner)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description="SeasonShield v2 synchronous reassessment runner")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--include-live-forecast", action="store_true")
    parser.add_argument("--no-ml", action="store_true")
    parser.add_argument("--as-of-date", type=str, default=None)
    parser.add_argument("--resume-from", type=str, default=None)
    args = parser.parse_args()

    aod = date.fromisoformat(args.as_of_date) if args.as_of_date else None
    result = run_reassessment_job(
        as_of_date=aod,
        trigger_source="cli",
        dry_run=args.dry_run,
        include_live_forecast=args.include_live_forecast,
        include_ml_signals=not args.no_ml,
        resume_from_run_id=args.resume_from,
    )
    print(json.dumps(result, indent=2))
    return 0 if result["status"] in ("completed", "partial_failure", "skipped_locked") else 1


if __name__ == "__main__":
    raise SystemExit(main())
