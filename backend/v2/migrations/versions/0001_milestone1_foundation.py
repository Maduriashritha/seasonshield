"""Milestone 1 foundation tables: users, villages_lgd, farms.

Revision ID: 0001_milestone1_foundation
Revises:
Create Date: 2026-12-19
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0001_milestone1_foundation"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("display_name", sa.String(length=120), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("preferred_lang", sa.String(length=16), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)

    op.create_table(
        "villages_lgd",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("lgd_code", sa.String(length=50), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("mandal", sa.String(length=120), nullable=False),
        sa.Column("subdis_lgd", sa.String(length=20), nullable=False),
        sa.Column("subdis_type", sa.String(length=30), nullable=False),
        sa.Column("district", sa.String(length=120), nullable=False),
        sa.Column("dist_lgd", sa.String(length=20), nullable=False),
        sa.Column("state_lgd", sa.String(length=10), nullable=False),
        sa.Column("category", sa.String(length=20), nullable=False),
        sa.Column("lat", sa.Float(), nullable=False),
        sa.Column("lon", sa.Float(), nullable=False),
        sa.Column("bbox_min_lat", sa.Float(), nullable=False),
        sa.Column("bbox_min_lon", sa.Float(), nullable=False),
        sa.Column("bbox_max_lat", sa.Float(), nullable=False),
        sa.Column("bbox_max_lon", sa.Float(), nullable=False),
        sa.Column("area_sq_km", sa.Float(), nullable=True),
        sa.Column("nearest_imd_lat", sa.Float(), nullable=False),
        sa.Column("nearest_imd_lon", sa.Float(), nullable=False),
        sa.Column("nearest_imd_dist_km", sa.Float(), nullable=False),
        sa.Column("soil_status", sa.String(length=40), nullable=False),
        sa.Column("soil_profile_json", sa.Text(), nullable=True),
        sa.Column("source_crs_name", sa.String(length=60), nullable=False),
        sa.Column("etl_loaded_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_villages_lgd_lgd_code", "villages_lgd", ["lgd_code"])
    op.create_index("ix_villages_lgd_name", "villages_lgd", ["name"])
    op.create_index("ix_villages_lgd_mandal", "villages_lgd", ["mandal"])
    op.create_index("ix_villages_lgd_subdis_lgd", "villages_lgd", ["subdis_lgd"])
    op.create_index("ix_villages_lgd_district", "villages_lgd", ["district"])
    op.create_index("ix_villages_lgd_dist_lgd", "villages_lgd", ["dist_lgd"])
    op.create_index("ix_villages_lgd_category", "villages_lgd", ["category"])
    op.create_index(
        "ix_villages_lgd_district_mandal", "villages_lgd", ["district", "mandal"]
    )
    op.create_index(
        "ix_villages_lgd_category_district", "villages_lgd", ["category", "district"]
    )

    op.create_table(
        "farms",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("village_id", sa.Integer(), nullable=False),
        sa.Column("village_lgd_code", sa.String(length=50), nullable=False),
        sa.Column("lat", sa.Float(), nullable=False),
        sa.Column("lon", sa.Float(), nullable=False),
        sa.Column("acreage", sa.Float(), nullable=False),
        sa.Column("crop", sa.String(length=40), nullable=False),
        sa.Column("variety", sa.String(length=80), nullable=True),
        sa.Column("sowing_date", sa.Date(), nullable=False),
        sa.Column("water_source", sa.String(length=40), nullable=False),
        sa.Column("nearest_grid_key", sa.String(length=40), nullable=False),
        sa.Column("soil_override_json", sa.Text(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["village_id"], ["villages_lgd.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_farms_user_id", "farms", ["user_id"])
    op.create_index("ix_farms_village_id", "farms", ["village_id"])
    op.create_index("ix_farms_village_lgd_code", "farms", ["village_lgd_code"])
    op.create_index("ix_farms_nearest_grid_key", "farms", ["nearest_grid_key"])
    op.create_index("ix_farms_user_active", "farms", ["user_id", "active"])


def downgrade() -> None:
    op.drop_index("ix_farms_user_active", table_name="farms")
    op.drop_index("ix_farms_nearest_grid_key", table_name="farms")
    op.drop_index("ix_farms_village_lgd_code", table_name="farms")
    op.drop_index("ix_farms_village_id", table_name="farms")
    op.drop_index("ix_farms_user_id", table_name="farms")
    op.drop_table("farms")

    op.drop_index("ix_villages_lgd_category_district", table_name="villages_lgd")
    op.drop_index("ix_villages_lgd_district_mandal", table_name="villages_lgd")
    op.drop_index("ix_villages_lgd_category", table_name="villages_lgd")
    op.drop_index("ix_villages_lgd_dist_lgd", table_name="villages_lgd")
    op.drop_index("ix_villages_lgd_district", table_name="villages_lgd")
    op.drop_index("ix_villages_lgd_subdis_lgd", table_name="villages_lgd")
    op.drop_index("ix_villages_lgd_mandal", table_name="villages_lgd")
    op.drop_index("ix_villages_lgd_name", table_name="villages_lgd")
    op.drop_index("ix_villages_lgd_lgd_code", table_name="villages_lgd")
    op.drop_table("villages_lgd")

    op.drop_index("ix_users_email", table_name="users")
    op.drop_table("users")
