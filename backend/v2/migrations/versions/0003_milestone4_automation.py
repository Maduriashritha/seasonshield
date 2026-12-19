"""Milestone 4 automation tables: job_locks, job_runs, job_farm_attempts, alerts, notifications, notification_preferences.

Revision ID: 0003_milestone4_automation
Revises: 0002_milestone2_planning
Create Date: 2026-12-19
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0003_milestone4_automation"
down_revision = "0002_milestone2_planning"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "job_locks",
        sa.Column("lock_name", sa.String(length=64), nullable=False),
        sa.Column("owner_id", sa.String(length=120), nullable=False),
        sa.Column("acquired_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("heartbeat_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("lock_name"),
    )
    op.create_index("ix_job_locks_expires_at", "job_locks", ["expires_at_utc"])

    op.create_table(
        "job_runs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("job_name", sa.String(length=64), nullable=False),
        sa.Column("trigger_source", sa.String(length=24), nullable=False),
        sa.Column("parent_job_run_id", sa.String(length=36), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("dry_run", sa.Boolean(), nullable=False),
        sa.Column("as_of_date", sa.Date(), nullable=False),
        sa.Column("include_live_forecast", sa.Boolean(), nullable=False),
        sa.Column("include_ml_signals", sa.Boolean(), nullable=False),
        sa.Column("grid_cells_total", sa.Integer(), nullable=False),
        sa.Column("reference_districts_total", sa.Integer(), nullable=False),
        sa.Column("farms_total", sa.Integer(), nullable=False),
        sa.Column("farms_succeeded", sa.Integer(), nullable=False),
        sa.Column("farms_skipped_missing", sa.Integer(), nullable=False),
        sa.Column("farms_failed", sa.Integer(), nullable=False),
        sa.Column("alerts_emitted", sa.Integer(), nullable=False),
        sa.Column("alerts_suppressed_dedup", sa.Integer(), nullable=False),
        sa.Column("alerts_resolved", sa.Integer(), nullable=False),
        sa.Column("started_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at_utc", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_summary", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["parent_job_run_id"], ["job_runs.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_job_runs_name_started", "job_runs", ["job_name", "started_at_utc"])

    op.create_table(
        "job_farm_attempts",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("job_run_id", sa.String(length=36), nullable=False),
        sa.Column("farm_id", sa.String(length=36), nullable=False),
        sa.Column("grid_key", sa.String(length=40), nullable=False),
        sa.Column("reference_district", sa.String(length=80), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("snapshot_id", sa.String(length=36), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("error_type", sa.String(length=80), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["job_run_id"], ["job_runs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["farm_id"], ["farms.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["snapshot_id"], ["assessment_snapshots.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("job_run_id", "farm_id", name="uq_job_farm_attempts_run_farm"),
    )
    op.create_index("ix_job_farm_attempts_run_status", "job_farm_attempts", ["job_run_id", "status"])

    op.create_table(
        "alerts",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("farm_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("snapshot_id", sa.String(length=36), nullable=True),
        sa.Column("job_run_id", sa.String(length=36), nullable=True),
        sa.Column("hazard_type", sa.String(length=40), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("severity_rank", sa.Integer(), nullable=False),
        sa.Column("dedup_key", sa.String(length=64), nullable=False),
        sa.Column("cooldown_bucket", sa.String(length=32), nullable=False),
        sa.Column("effective_window", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=180), nullable=False),
        sa.Column("what_changed", sa.Text(), nullable=False),
        sa.Column("why_triggered", sa.Text(), nullable=False),
        sa.Column("data_source", sa.String(length=180), nullable=False),
        sa.Column("recommended_action", sa.Text(), nullable=False),
        sa.Column("uncertainty_note", sa.Text(), nullable=False),
        sa.Column("spatial_provenance_json", sa.Text(), nullable=False),
        sa.Column("evidence_json", sa.Text(), nullable=False),
        sa.Column("escalated_from_alert_id", sa.String(length=36), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("assessed_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("acked_at_utc", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_at_utc", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["farm_id"], ["farms.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["snapshot_id"], ["assessment_snapshots.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["job_run_id"], ["job_runs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["escalated_from_alert_id"], ["alerts.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "dedup_key",
            "severity_rank",
            "cooldown_bucket",
            name="uq_alerts_dedup_sev_bucket",
        ),
    )
    op.create_index(
        "ix_alerts_farm_hazard_status",
        "alerts",
        ["farm_id", "hazard_type", "status", "created_at_utc"],
    )
    op.create_index(
        "ix_alerts_user_status_created",
        "alerts",
        ["user_id", "status", "created_at_utc"],
    )

    op.create_table(
        "notifications",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("farm_id", sa.String(length=36), nullable=False),
        sa.Column("alert_id", sa.String(length=36), nullable=False),
        sa.Column("title", sa.String(length=180), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("hazard_type", sa.String(length=40), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("recommended_action", sa.Text(), nullable=False),
        sa.Column("critical_override_applied", sa.Boolean(), nullable=False),
        sa.Column("is_read", sa.Boolean(), nullable=False),
        sa.Column("read_at_utc", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dismissed_at_utc", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["farm_id"], ["farms.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["alert_id"], ["alerts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "alert_id", name="uq_notifications_user_alert"),
    )
    op.create_index(
        "ix_notifications_user_read_created",
        "notifications",
        ["user_id", "is_read", "created_at_utc"],
    )

    op.create_table(
        "notification_preferences",
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("enabled_hazards_json", sa.Text(), nullable=False),
        sa.Column("min_severity", sa.String(length=16), nullable=False),
        sa.Column("allow_mute_critical", sa.Boolean(), nullable=False),
        sa.Column("quiet_hours_start_ist", sa.String(length=5), nullable=True),
        sa.Column("quiet_hours_end_ist", sa.String(length=5), nullable=True),
        sa.Column("updated_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id"),
    )


def downgrade() -> None:
    op.drop_table("notification_preferences")

    op.drop_index("ix_notifications_user_read_created", table_name="notifications")
    op.drop_table("notifications")

    op.drop_index("ix_alerts_user_status_created", table_name="alerts")
    op.drop_index("ix_alerts_farm_hazard_status", table_name="alerts")
    op.drop_table("alerts")

    op.drop_index("ix_job_farm_attempts_run_status", table_name="job_farm_attempts")
    op.drop_table("job_farm_attempts")

    op.drop_index("ix_job_runs_name_started", table_name="job_runs")
    op.drop_table("job_runs")

    op.drop_index("ix_job_locks_expires_at", table_name="job_locks")
    op.drop_table("job_locks")
