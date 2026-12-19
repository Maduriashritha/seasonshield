"""Pydantic v2 request schemas with strict finite & range checks for Milestone 3."""

from __future__ import annotations

import math
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


def _check_finite(val: float, name: str) -> float:
    if not math.isfinite(val):
        raise ValueError(f"{name} must be a finite number.")
    return val


class CustomPerturbation(BaseModel):
    rainfall_scale_pct: float = Field(default=100.0, ge=20.0, le=200.0)
    onset_delay_days: int = Field(default=0, ge=-14, le=45)
    heat_delta_c: float = Field(default=0.0, ge=-2.0, le=6.0)
    dry_spell_injection_days: int = Field(default=0, ge=0, le=21)
    dry_spell_target_das: int | None = Field(default=None, ge=1, le=200)
    heavy_rain_spike_mm: float = Field(default=0.0, ge=0.0, le=200.0)
    heavy_rain_spike_days: int = Field(default=0, ge=0, le=7)
    heavy_rain_target_das: int | None = Field(default=None, ge=1, le=200)

    @field_validator("rainfall_scale_pct", "heat_delta_c", "heavy_rain_spike_mm")
    @classmethod
    def _finite_fields(cls, value: float, info) -> float:
        return _check_finite(value, info.field_name)


class SimulateScenarioRequest(BaseModel):
    scenario_preset: Literal[
        "normal_monsoon",
        "delayed_monsoon",
        "dry_spell_stress",
        "excess_rainfall_stress",
        "custom",
    ] = "normal_monsoon"
    custom_perturbation: CustomPerturbation | None = None
    analog_years: list[int] | None = Field(default=None, max_length=16)
    candidate_sowing_dates: list[date] | None = Field(default=None, max_length=6)
    compare_varieties: bool = False
    irrigation_strategies: list[
        Literal["rainfed_only", "life_saving_1", "critical_stage_2", "full_backup_4"]
    ] | None = None
    weight_preset: Literal[
        "balanced", "drought_focused", "waterlog_focused", "heat_focused"
    ] = "balanced"
    seed: int = Field(default=42, ge=0, le=2_147_483_647)
    dry_run: bool = True

    @model_validator(mode="after")
    def _require_custom_when_needed(self) -> "SimulateScenarioRequest":
        if self.scenario_preset == "custom" and self.custom_perturbation is None:
            raise ValueError("custom_perturbation is required when scenario_preset='custom'.")
        return self


class InputsInrPerAcre(BaseModel):
    seed: float = Field(..., ge=0.0)
    fertilizer: float = Field(..., ge=0.0)
    pesticide: float = Field(..., ge=0.0)
    labor: float = Field(..., ge=0.0)
    land_prep: float = Field(..., ge=0.0)
    other: float = Field(default=0.0, ge=0.0)

    @field_validator("seed", "fertilizer", "pesticide", "labor", "land_prep", "other")
    @classmethod
    def _finite_costs(cls, value: float, info) -> float:
        return _check_finite(value, info.field_name)


class YieldRangeQtlPerAcre(BaseModel):
    low: float = Field(..., ge=0.0)
    base: float = Field(..., ge=0.0)
    high: float = Field(..., ge=0.0)

    @field_validator("low", "base", "high")
    @classmethod
    def _finite_yields(cls, value: float, info) -> float:
        return _check_finite(value, info.field_name)

    @model_validator(mode="after")
    def _ordered_range(self) -> "YieldRangeQtlPerAcre":
        if not (self.low <= self.base <= self.high):
            raise ValueError("yield_range_qtl_per_acre must satisfy low <= base <= high.")
        return self


class MitigationActionInr(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    extra_cost_per_acre: float = Field(..., ge=0.0)

    @field_validator("extra_cost_per_acre")
    @classmethod
    def _finite_extra(cls, value: float) -> float:
        return _check_finite(value, "extra_cost_per_acre")


class CostBenefitRequest(BaseModel):
    acreage: float | None = Field(default=None, gt=0.0, le=10000.0)
    inputs_inr_per_acre: InputsInrPerAcre
    irrigation_cost_per_event_inr: float = Field(..., ge=0.0)
    planned_irrigation_events: int = Field(..., ge=0, le=20)
    price_per_quintal_inr: float = Field(..., gt=0.0)
    price_source: Literal[
        "user_entered", "msp_user_entered", "mandi_reference_user_entered"
    ]
    yield_range_qtl_per_acre: YieldRangeQtlPerAcre
    mitigation_actions_inr: list[MitigationActionInr] | None = Field(
        default=None, max_length=10
    )
    dry_run: bool = True

    @field_validator("acreage", "irrigation_cost_per_event_inr", "price_per_quintal_inr")
    @classmethod
    def _finite_nums(cls, value: float | None, info) -> float | None:
        if value is None:
            return None
        return _check_finite(value, info.field_name)
