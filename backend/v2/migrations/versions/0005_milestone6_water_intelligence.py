"""Milestone 6 Water Intelligence tables: water_stations, water_station_sensors, water_daily_telemetry.

Revision ID: 0005_milestone6_water_intelligence
Revises: 0004_milestone5_web_push
Create Date: 2026-12-19
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0005_milestone6_water_intelligence"
down_revision = "0004_milestone5_web_push"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "water_stations",
        sa.Column("station_code", sa.String(length=32), nullable=False),
        sa.Column("station_name", sa.String(length=120), nullable=False),
        sa.Column("station_role", sa.String(length=32), nullable=False),
        sa.Column("source_reservoir_flag", sa.String(length=8), nullable=False),
        sa.Column("district", sa.String(length=80), nullable=False),
        sa.Column("state", sa.String(length=40), nullable=False),
        sa.Column("lat", sa.Float(), nullable=False),
        sa.Column("lon", sa.Float(), nullable=False),
        sa.Column("agency_name", sa.String(length=80), nullable=False),
        sa.Column("project_name", sa.String(length=40), nullable=False),
        sa.Column("telemetric", sa.String(length=16), nullable=False),
        sa.Column("first_ts_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_ts_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("unique_timestamps", sa.Integer(), nullable=False),
        sa.Column("total_source_rows", sa.Integer(), nullable=False),
        sa.Column("active_sensor_count", sa.Integer(), nullable=False),
        sa.Column("constant_zero_sensor_count", sa.Integer(), nullable=False),
        sa.Column("source_file", sa.String(length=160), nullable=False),
        sa.Column("etl_loaded_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("station_code"),
    )
    op.create_index("ix_water_stations_district", "water_stations", ["district"])

    op.create_table(
        "water_station_sensors",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("station_code", sa.String(length=32), nullable=False),
        sa.Column("data_type", sa.String(length=16), nullable=False),
        sa.Column("description", sa.String(length=160), nullable=False),
        sa.Column("parameter_type", sa.String(length=32), nullable=False),
        sa.Column("original_unit", sa.String(length=16), nullable=False),
        sa.Column("canonical_unit", sa.String(length=16), nullable=False),
        sa.Column("canonical_metric", sa.String(length=64), nullable=False),
        sa.Column("is_redundant_of", sa.String(length=16), nullable=True),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("nonzero_count", sa.Integer(), nullable=False),
        sa.Column("zero_fraction", sa.Float(), nullable=False),
        sa.Column("raw_min", sa.Float(), nullable=False),
        sa.Column("raw_max", sa.Float(), nullable=False),
        sa.Column("data_quality_flag", sa.String(length=32), nullable=False),
        sa.ForeignKeyConstraint(["station_code"], ["water_stations.station_code"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("station_code", "data_type", name="uq_water_station_sensors_st_dt"),
    )

    op.create_table(
        "water_daily_telemetry",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("station_code", sa.String(length=32), nullable=False),
        sa.Column("data_type", sa.String(length=16), nullable=False),
        sa.Column("obs_date", sa.Date(), nullable=False),
        sa.Column("obs_count", sa.Integer(), nullable=False),
        sa.Column("nonzero_count", sa.Integer(), nullable=False),
        sa.Column("original_unit", sa.String(length=16), nullable=False),
        sa.Column("value_min", sa.Float(), nullable=False),
        sa.Column("value_avg", sa.Float(), nullable=False),
        sa.Column("value_max", sa.Float(), nullable=False),
        sa.Column("canonical_unit", sa.String(length=16), nullable=False),
        sa.Column("canonical_min", sa.Float(), nullable=False),
        sa.Column("canonical_avg", sa.Float(), nullable=False),
        sa.Column("canonical_max", sa.Float(), nullable=False),
        sa.Column("source_file", sa.String(length=160), nullable=False),
        sa.ForeignKeyConstraint(["station_code"], ["water_stations.station_code"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "station_code",
            "data_type",
            "obs_date",
            name="uq_water_daily_telemetry_st_dt_date",
        ),
    )
    op.create_index(
        "ix_water_daily_telemetry_st_date",
        "water_daily_telemetry",
        ["station_code", "obs_date"],
    )


def downgrade() -> None:
    op.drop_index("ix_water_daily_telemetry_st_date", table_name="water_daily_telemetry")
    op.drop_table("water_daily_telemetry")

    op.drop_table("water_station_sensors")

    op.drop_index("ix_water_stations_district", table_name="water_stations")
    op.drop_table("water_stations")
