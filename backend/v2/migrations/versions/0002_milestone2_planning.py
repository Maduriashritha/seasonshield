"""Milestone 2 immutable planning tables: assessment_snapshots, plan_versions, plan_tasks, plan_task_events.

Revision ID: 0002_milestone2_planning
Revises: 0001_milestone1_foundation
Create Date: 2026-12-19
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0002_milestone2_planning"
down_revision = "0001_milestone1_foundation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "assessment_snapshots",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("farm_id", sa.String(length=36), nullable=False),
        sa.Column("as_of_date", sa.Date(), nullable=False),
        sa.Column("input_source", sa.String(length=80), nullable=False),
        sa.Column("dry_prob", sa.Float(), nullable=True),
        sa.Column("dry_band", sa.String(length=24), nullable=True),
        sa.Column("wet_prob", sa.Float(), nullable=True),
        sa.Column("wet_band", sa.String(length=24), nullable=True),
        sa.Column("onset_delay_days", sa.Integer(), nullable=True),
        sa.Column("onset_status", sa.String(length=32), nullable=True),
        sa.Column("model_versions_json", sa.Text(), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("created_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["farm_id"], ["farms.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_assessment_snapshots_farm_id", "assessment_snapshots", ["farm_id"])
    op.create_index(
        "ix_assessment_snapshots_farm_created",
        "assessment_snapshots",
        ["farm_id", "created_at_utc"],
    )

    op.create_table(
        "plan_versions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("farm_id", sa.String(length=36), nullable=False),
        sa.Column("version_num", sa.Integer(), nullable=False),
        sa.Column("parent_version_id", sa.String(length=36), nullable=True),
        sa.Column("snapshot_id", sa.String(length=36), nullable=True),
        sa.Column("trigger_type", sa.String(length=40), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("plan_json", sa.Text(), nullable=False),
        sa.Column("diff_json", sa.Text(), nullable=False),
        sa.Column("created_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["farm_id"], ["farms.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["parent_version_id"], ["plan_versions.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["snapshot_id"], ["assessment_snapshots.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("farm_id", "version_num", name="uq_plan_versions_farm_ver"),
    )
    op.create_index("ix_plan_versions_farm_id", "plan_versions", ["farm_id"])
    op.create_index(
        "ix_plan_versions_farm_created", "plan_versions", ["farm_id", "created_at_utc"]
    )

    op.create_table(
        "plan_tasks",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("plan_version_id", sa.String(length=36), nullable=False),
        sa.Column("stage_name", sa.String(length=120), nullable=False),
        sa.Column("das", sa.Integer(), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("action_text", sa.Text(), nullable=False),
        sa.Column("initial_status", sa.String(length=20), nullable=False),
        sa.Column("created_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["plan_version_id"], ["plan_versions.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_plan_tasks_plan_version", "plan_tasks", ["plan_version_id"])

    op.create_table(
        "plan_task_events",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("task_id", sa.String(length=36), nullable=False),
        sa.Column("changed_by_user_id", sa.String(length=36), nullable=False),
        sa.Column("previous_status", sa.String(length=20), nullable=False),
        sa.Column("new_status", sa.String(length=20), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["task_id"], ["plan_tasks.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["changed_by_user_id"], ["users.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_plan_task_events_task_created",
        "plan_task_events",
        ["task_id", "created_at_utc"],
    )


def downgrade() -> None:
    op.drop_index("ix_plan_task_events_task_created", table_name="plan_task_events")
    op.drop_table("plan_task_events")

    op.drop_index("ix_plan_tasks_plan_version", table_name="plan_tasks")
    op.drop_table("plan_tasks")

    op.drop_index("ix_plan_versions_farm_created", table_name="plan_versions")
    op.drop_index("ix_plan_versions_farm_id", table_name="plan_versions")
    op.drop_table("plan_versions")

    op.drop_index(
        "ix_assessment_snapshots_farm_created", table_name="assessment_snapshots"
    )
    op.drop_index("ix_assessment_snapshots_farm_id", table_name="assessment_snapshots")
    op.drop_table("assessment_snapshots")
