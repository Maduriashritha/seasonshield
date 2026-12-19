"""Pydantic v2 response metadata schemas for SeasonShield v2 Milestone 6."""

from __future__ import annotations

from pydantic import BaseModel


class WaterCoverageMeta(BaseModel):
    covered_districts_count: int
    total_telangana_districts: int
    uncovered_districts_count: int
    groundwater_available: bool = False
    is_live_telemetry: bool = False
