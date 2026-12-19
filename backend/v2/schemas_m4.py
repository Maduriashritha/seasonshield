"""Pydantic v2 request schemas for SeasonShield v2 Milestone 4."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field


class AlertAckRequest(BaseModel):
    action: Literal["acknowledge", "dismiss"]


class PreferencesUpdateRequest(BaseModel):
    enabled_hazards: list[str] = Field(..., max_length=12)
    min_severity: Literal["INFO", "MODERATE", "HIGH", "CRITICAL"] = "INFO"
    allow_mute_critical: bool = False
    quiet_hours_start_ist: str | None = Field(default=None, max_length=5)
    quiet_hours_end_ist: str | None = Field(default=None, max_length=5)


class TriggerReassessJobRequest(BaseModel):
    dry_run: bool = False
    include_live_forecast: bool = False
    include_ml_signals: bool = True
    as_of_date: date | None = None
    resume_from_run_id: str | None = Field(default=None, max_length=36)
