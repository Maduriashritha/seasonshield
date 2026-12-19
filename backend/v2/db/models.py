"""Milestone 1 ORM tables ONLY: users, villages_lgd, farms."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from v2.db.session import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _new_uuid() -> str:
    return str(uuid.uuid4())


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    preferred_lang: Mapped[str] = mapped_column(String(16), default="en", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    farms: Mapped[list["Farm"]] = relationship(
        back_populates="owner", cascade="all, delete-orphan"
    )


class VillageLGD(Base):
    """Telangana administrative polygon record (1 row per shapefile OBJECTID)."""

    __tablename__ = "villages_lgd"
    __table_args__ = (
        Index("ix_villages_lgd_district_mandal", "district", "mandal"),
        Index("ix_villages_lgd_category_district", "category", "district"),
    )

    # Shapefile OBJECTID (1..10455) uniquely identifies every polygon row;
    # Vill_LGD is indexed non-unique because GHMC/GWMC/RF/WATER BODY span multiple rows.
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    lgd_code: Mapped[str] = mapped_column(String(50), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), index=True, nullable=False)
    mandal: Mapped[str] = mapped_column(String(120), index=True, nullable=False)
    subdis_lgd: Mapped[str] = mapped_column(String(20), index=True, nullable=False)
    subdis_type: Mapped[str] = mapped_column(String(30), nullable=False, default="MANDAL")
    district: Mapped[str] = mapped_column(String(120), index=True, nullable=False)
    dist_lgd: Mapped[str] = mapped_column(String(20), index=True, nullable=False)
    state_lgd: Mapped[str] = mapped_column(String(10), nullable=False, default="36")
    category: Mapped[str] = mapped_column(String(20), index=True, nullable=False)

    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lon: Mapped[float] = mapped_column(Float, nullable=False)
    bbox_min_lat: Mapped[float] = mapped_column(Float, nullable=False)
    bbox_min_lon: Mapped[float] = mapped_column(Float, nullable=False)
    bbox_max_lat: Mapped[float] = mapped_column(Float, nullable=False)
    bbox_max_lon: Mapped[float] = mapped_column(Float, nullable=False)
    area_sq_km: Mapped[float | None] = mapped_column(Float, nullable=True)

    nearest_imd_lat: Mapped[float] = mapped_column(Float, nullable=False)
    nearest_imd_lon: Mapped[float] = mapped_column(Float, nullable=False)
    nearest_imd_dist_km: Mapped[float] = mapped_column(Float, nullable=False)

    soil_status: Mapped[str] = mapped_column(String(40), nullable=False)
    soil_profile_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    source_crs_name: Mapped[str] = mapped_column(String(60), nullable=False)
    etl_loaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class Farm(Base):
    __tablename__ = "farms"
    __table_args__ = (
        Index("ix_farms_user_active", "user_id", "active"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    village_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("villages_lgd.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    village_lgd_code: Mapped[str] = mapped_column(String(50), index=True, nullable=False)
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lon: Mapped[float] = mapped_column(Float, nullable=False)
    acreage: Mapped[float] = mapped_column(Float, nullable=False)
    crop: Mapped[str] = mapped_column(String(40), nullable=False)
    variety: Mapped[str | None] = mapped_column(String(80), nullable=True)
    sowing_date: Mapped[date] = mapped_column(Date, nullable=False)
    water_source: Mapped[str] = mapped_column(String(40), nullable=False)
    nearest_grid_key: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    soil_override_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    owner: Mapped["User"] = relationship(back_populates="farms")
    village: Mapped["VillageLGD"] = relationship()


# ---------------------------------------------------------------------------
# Milestone 2 ORM tables (append-only immutable planning & audit history)
# ---------------------------------------------------------------------------


class AssessmentSnapshot(Base):
    """Immutable snapshot of ML/weather/onset assessment inputs & outputs."""

    __tablename__ = "assessment_snapshots"
    __table_args__ = (
        Index("ix_assessment_snapshots_farm_created", "farm_id", "created_at_utc"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    farm_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("farms.id", ondelete="CASCADE"), index=True, nullable=False
    )
    as_of_date: Mapped[date] = mapped_column(Date, nullable=False)
    input_source: Mapped[str] = mapped_column(String(80), nullable=False)
    dry_prob: Mapped[float | None] = mapped_column(Float, nullable=True)
    dry_band: Mapped[str | None] = mapped_column(String(24), nullable=True)
    wet_prob: Mapped[float | None] = mapped_column(Float, nullable=True)
    wet_band: Mapped[str | None] = mapped_column(String(24), nullable=True)
    onset_delay_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    onset_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    model_versions_json: Mapped[str] = mapped_column(Text, nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class PlanVersion(Base):
    """Immutable append-only farming plan version (never overwritten in place)."""

    __tablename__ = "plan_versions"
    __table_args__ = (
        UniqueConstraint("farm_id", "version_num", name="uq_plan_versions_farm_ver"),
        Index("ix_plan_versions_farm_created", "farm_id", "created_at_utc"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    farm_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("farms.id", ondelete="CASCADE"), index=True, nullable=False
    )
    version_num: Mapped[int] = mapped_column(Integer, nullable=False)
    parent_version_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("plan_versions.id", ondelete="RESTRICT"), nullable=True
    )
    snapshot_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("assessment_snapshots.id", ondelete="RESTRICT"), nullable=True
    )
    trigger_type: Mapped[str] = mapped_column(String(40), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    plan_json: Mapped[str] = mapped_column(Text, nullable=False)
    diff_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    tasks: Mapped[list["PlanTask"]] = relationship(
        back_populates="plan_version", cascade="all, delete-orphan"
    )


class PlanTask(Base):
    """Immutable stage task created with a PlanVersion (initial_status never overwritten)."""

    __tablename__ = "plan_tasks"
    __table_args__ = (
        Index("ix_plan_tasks_plan_version", "plan_version_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    plan_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("plan_versions.id", ondelete="CASCADE"), nullable=False
    )
    stage_name: Mapped[str] = mapped_column(String(120), nullable=False)
    das: Mapped[int] = mapped_column(Integer, nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    action_text: Mapped[str] = mapped_column(Text, nullable=False)
    initial_status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    created_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    plan_version: Mapped["PlanVersion"] = relationship(back_populates="tasks")
    events: Mapped[list["PlanTaskEvent"]] = relationship(
        back_populates="task", cascade="all, delete-orphan"
    )


class PlanTaskEvent(Base):
    """Append-only audit log of task status transitions (resolves immutability vs PATCH)."""

    __tablename__ = "plan_task_events"
    __table_args__ = (
        Index("ix_plan_task_events_task_created", "task_id", "created_at_utc"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    task_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("plan_tasks.id", ondelete="CASCADE"), nullable=False
    )
    changed_by_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    previous_status: Mapped[str] = mapped_column(String(20), nullable=False)
    new_status: Mapped[str] = mapped_column(String(20), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    task: Mapped["PlanTask"] = relationship(back_populates="events")


# ---------------------------------------------------------------------------
# Milestone 4 ORM tables (automation, lease locking, alerts & inbox)
# ---------------------------------------------------------------------------


class JobLock(Base):
    """Portable atomic lease row (SQLite WAL + PostgreSQL compatible)."""

    __tablename__ = "job_locks"
    __table_args__ = (
        Index("ix_job_locks_expires_at", "expires_at_utc"),
    )

    lock_name: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(120), nullable=False)
    acquired_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    heartbeat_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class JobRun(Base):
    """Audit record for each reassessment runner invocation & resume anchor."""

    __tablename__ = "job_runs"
    __table_args__ = (
        Index("ix_job_runs_name_started", "job_name", "started_at_utc"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    job_name: Mapped[str] = mapped_column(String(64), nullable=False, default="farm_reassessment")
    trigger_source: Mapped[str] = mapped_column(String(24), nullable=False)
    parent_job_run_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("job_runs.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="running")
    dry_run: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    as_of_date: Mapped[date] = mapped_column(Date, nullable=False)
    include_live_forecast: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    include_ml_signals: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    grid_cells_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reference_districts_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    farms_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    farms_succeeded: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    farms_skipped_missing: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    farms_failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    alerts_emitted: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    alerts_suppressed_dedup: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    alerts_resolved: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    finished_at_utc: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)


class JobFarmAttempt(Base):
    """Per-farm attempt record enabling idempotent retry-failed-only resume."""

    __tablename__ = "job_farm_attempts"
    __table_args__ = (
        UniqueConstraint("job_run_id", "farm_id", name="uq_job_farm_attempts_run_farm"),
        Index("ix_job_farm_attempts_run_status", "job_run_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    job_run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("job_runs.id", ondelete="CASCADE"), nullable=False
    )
    farm_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("farms.id", ondelete="CASCADE"), nullable=False
    )
    grid_key: Mapped[str] = mapped_column(String(40), nullable=False)
    reference_district: Mapped[str | None] = mapped_column(String(80), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    snapshot_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("assessment_snapshots.id", ondelete="SET NULL"), nullable=True
    )
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class Alert(Base):
    """Traceable multi-hazard alert ledger with race-safe dedup & resolution lifecycle."""

    __tablename__ = "alerts"
    __table_args__ = (
        UniqueConstraint(
            "dedup_key",
            "severity_rank",
            "cooldown_bucket",
            name="uq_alerts_dedup_sev_bucket",
        ),
        Index("ix_alerts_farm_hazard_status", "farm_id", "hazard_type", "status", "created_at_utc"),
        Index("ix_alerts_user_status_created", "user_id", "status", "created_at_utc"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    farm_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("farms.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    snapshot_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("assessment_snapshots.id", ondelete="RESTRICT"), nullable=True
    )
    job_run_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("job_runs.id", ondelete="SET NULL"), nullable=True
    )
    hazard_type: Mapped[str] = mapped_column(String(40), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    severity_rank: Mapped[int] = mapped_column(Integer, nullable=False)
    dedup_key: Mapped[str] = mapped_column(String(64), nullable=False)
    cooldown_bucket: Mapped[str] = mapped_column(String(32), nullable=False)
    effective_window: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    what_changed: Mapped[str] = mapped_column(Text, nullable=False)
    why_triggered: Mapped[str] = mapped_column(Text, nullable=False)
    data_source: Mapped[str] = mapped_column(String(180), nullable=False)
    recommended_action: Mapped[str] = mapped_column(Text, nullable=False)
    uncertainty_note: Mapped[str] = mapped_column(Text, nullable=False)
    spatial_provenance_json: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_json: Mapped[str] = mapped_column(Text, nullable=False)
    escalated_from_alert_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("alerts.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    assessed_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    acked_at_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_at_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Notification(Base):
    """Owner-scoped in-app notification inbox record."""

    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("user_id", "alert_id", name="uq_notifications_user_alert"),
        Index("ix_notifications_user_read_created", "user_id", "is_read", "created_at_utc"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    farm_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("farms.id", ondelete="CASCADE"), nullable=False
    )
    alert_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("alerts.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    hazard_type: Mapped[str] = mapped_column(String(40), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    recommended_action: Mapped[str] = mapped_column(Text, nullable=False)
    critical_override_applied: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    read_at_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    dismissed_at_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class NotificationPreference(Base):
    """Per-user alert preference settings with critical-alert protection default."""

    __tablename__ = "notification_preferences"

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    enabled_hazards_json: Mapped[str] = mapped_column(Text, nullable=False)
    min_severity: Mapped[str] = mapped_column(String(16), nullable=False, default="INFO")
    allow_mute_critical: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    quiet_hours_start_ist: Mapped[str | None] = mapped_column(String(5), nullable=True)
    quiet_hours_end_ist: Mapped[str | None] = mapped_column(String(5), nullable=True)
    updated_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )


# ---------------------------------------------------------------------------
# Milestone 5 ORM tables (Browser Web Push — decoupled from M4 notifications)
# ---------------------------------------------------------------------------


class PushSubscription(Base):
    """Fernet/MultiFernet-encrypted browser push subscription (no plaintext secrets)."""

    __tablename__ = "push_subscriptions"
    __table_args__ = (
        Index("ix_push_subscriptions_user_active", "user_id", "active"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    endpoint_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    endpoint_enc: Mapped[str] = mapped_column(Text, nullable=False)
    p256dh_enc: Mapped[str] = mapped_column(Text, nullable=False)
    auth_enc: Mapped[str] = mapped_column(Text, nullable=False)
    endpoint_host: Mapped[str] = mapped_column(String(120), nullable=False)
    key_version: Mapped[str] = mapped_column(String(16), nullable=False, default="k1")
    user_agent: Mapped[str | None] = mapped_column(String(180), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    deactivated_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    failure_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_success_at_utc: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )


class PushDelivery(Base):
    """Independent Web Push outbox/delivery audit row (never mutates M4 notifications)."""

    __tablename__ = "push_deliveries"
    __table_args__ = (
        UniqueConstraint(
            "notification_id",
            "subscription_id",
            name="uq_push_deliveries_notif_sub",
        ),
        Index("ix_push_deliveries_status_retry", "status", "next_retry_at_utc"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    notification_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("notifications.id", ondelete="CASCADE"), nullable=False
    )
    subscription_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("push_subscriptions.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="queued")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_retry_at_utc: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    sent_at_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )


# ---------------------------------------------------------------------------
# Milestone 6 ORM tables (Stage-1 Historical NHP Surface-Water Telemetry)
# ---------------------------------------------------------------------------


class WaterStation(Base):
    """NHP SCADA surface-water monitoring station metadata (5 stations, 3 districts)."""

    __tablename__ = "water_stations"

    station_code: Mapped[str] = mapped_column(String(32), primary_key=True)
    station_name: Mapped[str] = mapped_column(String(120), nullable=False)
    station_role: Mapped[str] = mapped_column(String(32), nullable=False)
    source_reservoir_flag: Mapped[str] = mapped_column(String(8), nullable=False)
    district: Mapped[str] = mapped_column(String(80), index=True, nullable=False)
    state: Mapped[str] = mapped_column(String(40), nullable=False)
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lon: Mapped[float] = mapped_column(Float, nullable=False)
    agency_name: Mapped[str] = mapped_column(String(80), nullable=False)
    project_name: Mapped[str] = mapped_column(String(40), nullable=False)
    telemetric: Mapped[str] = mapped_column(String(16), nullable=False)
    first_ts_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_ts_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    unique_timestamps: Mapped[int] = mapped_column(Integer, nullable=False)
    total_source_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    active_sensor_count: Mapped[int] = mapped_column(Integer, nullable=False)
    constant_zero_sensor_count: Mapped[int] = mapped_column(Integer, nullable=False)
    source_file: Mapped[str] = mapped_column(String(160), nullable=False)
    etl_loaded_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class WaterStationSensor(Base):
    """Per-station SCADA sensor catalog preserving units, redundancy & zero-value flags."""

    __tablename__ = "water_station_sensors"
    __table_args__ = (
        UniqueConstraint("station_code", "data_type", name="uq_water_station_sensors_st_dt"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    station_code: Mapped[str] = mapped_column(
        String(32), ForeignKey("water_stations.station_code", ondelete="CASCADE"), nullable=False
    )
    data_type: Mapped[str] = mapped_column(String(16), nullable=False)
    description: Mapped[str] = mapped_column(String(160), nullable=False)
    parameter_type: Mapped[str] = mapped_column(String(32), nullable=False)
    original_unit: Mapped[str] = mapped_column(String(16), nullable=False)
    canonical_unit: Mapped[str] = mapped_column(String(16), nullable=False)
    canonical_metric: Mapped[str] = mapped_column(String(64), nullable=False)
    is_redundant_of: Mapped[str | None] = mapped_column(String(16), nullable=True)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False)
    nonzero_count: Mapped[int] = mapped_column(Integer, nullable=False)
    zero_fraction: Mapped[float] = mapped_column(Float, nullable=False)
    raw_min: Mapped[float] = mapped_column(Float, nullable=False)
    raw_max: Mapped[float] = mapped_column(Float, nullable=False)
    data_quality_flag: Mapped[str] = mapped_column(String(32), nullable=False)


class WaterDailyTelemetry(Base):
    """Compact daily aggregate rollups for active non-redundant sensors only."""

    __tablename__ = "water_daily_telemetry"
    __table_args__ = (
        UniqueConstraint(
            "station_code",
            "data_type",
            "obs_date",
            name="uq_water_daily_telemetry_st_dt_date",
        ),
        Index("ix_water_daily_telemetry_st_date", "station_code", "obs_date"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    station_code: Mapped[str] = mapped_column(
        String(32), ForeignKey("water_stations.station_code", ondelete="CASCADE"), nullable=False
    )
    data_type: Mapped[str] = mapped_column(String(16), nullable=False)
    obs_date: Mapped[date] = mapped_column(Date, nullable=False)
    obs_count: Mapped[int] = mapped_column(Integer, nullable=False)
    nonzero_count: Mapped[int] = mapped_column(Integer, nullable=False)
    original_unit: Mapped[str] = mapped_column(String(16), nullable=False)
    value_min: Mapped[float] = mapped_column(Float, nullable=False)
    value_avg: Mapped[float] = mapped_column(Float, nullable=False)
    value_max: Mapped[float] = mapped_column(Float, nullable=False)
    canonical_unit: Mapped[str] = mapped_column(String(16), nullable=False)
    canonical_min: Mapped[float] = mapped_column(Float, nullable=False)
    canonical_avg: Mapped[float] = mapped_column(Float, nullable=False)
    canonical_max: Mapped[float] = mapped_column(Float, nullable=False)
    source_file: Mapped[str] = mapped_column(String(160), nullable=False)

