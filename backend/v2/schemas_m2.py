"""Pydantic v2 schemas for SeasonShield v2 Milestone 2 endpoints."""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import BaseModel, Field, field_validator


class ReassessRequest(BaseModel):
    candidate_sowing_dates: list[date] | None = Field(default=None, max_length=10)
    as_of_date: date | None = None
    include_live_forecast: bool = False
    include_ml_signals: bool = False
    dry_run: bool = False
    reason: str | None = Field(default=None, max_length=500)


class OptimizeRequest(BaseModel):
    candidate_sowing_dates: list[date] | None = Field(default=None, max_length=10)
    as_of_date: date | None = None
    include_live_forecast: bool = False
    include_ml_signals: bool = False
    weight_preset: str = Field(default="balanced", max_length=32)


class TaskStatusUpdateRequest(BaseModel):
    status: str = Field(..., min_length=3, max_length=20)
    note: str | None = Field(default=None, max_length=500)

    @field_validator("status")
    @classmethod
    def _normalize_status(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if cleaned not in {"pending", "due", "completed", "skipped"}:
            raise ValueError("status must be one of: pending, due, completed, skipped.")
        return cleaned


class PlanHistoryResponse(BaseModel):
    farm_id: str
    total: int
    limit: int
    offset: int
    versions: list[dict[str, Any]]
    spatial_provenance: dict[str, Any]
