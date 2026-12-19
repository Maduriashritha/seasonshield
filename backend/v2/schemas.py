"""Pydantic v2 request/response schemas for SeasonShield v2 Milestone 1."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class SpatialProvenance(BaseModel):
    """Explicit honesty metadata guaranteeing no field-level ML overclaiming."""

    user_entity_level: str = "VILLAGE"
    geometry_source: str = "LGD_TELANGANA_SHAPEFILE (LCC_WGS84 -> EPSG:4326)"
    weather_source_resolution: str = "0.25_deg_grid (~25 km) / NASA_POWER (~50 km)"
    ml_training_support: str = "12_DISTRICT_REPRESENTATIVE_POINTS"
    soil_source_resolution: str
    soil_status: str
    field_level_calibrated: bool = False


class RegisterRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=8, max_length=128)
    display_name: str = Field(..., min_length=1, max_length=120)
    preferred_lang: str = Field(default="en", min_length=2, max_length=16)

    @field_validator("email")
    @classmethod
    def _clean_email(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if "@" not in cleaned or "." not in cleaned.split("@")[-1]:
            raise ValueError("Please provide a valid email address.")
        return cleaned

    @field_validator("display_name")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Display name cannot be blank.")
        return cleaned


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def _clean_email(cls, value: str) -> str:
        return value.strip().lower()


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    display_name: str
    preferred_lang: str
    is_active: bool
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut


class VillageSummaryOut(BaseModel):
    object_id: int
    lgd_code: str
    name: str
    mandal: str
    subdis_lgd: str
    district: str
    dist_lgd: str
    category: str
    lat: float
    lon: float
    nearest_grid_cell: dict[str, float]
    soil_status: str


class VillageListResponse(BaseModel):
    data_type: str = "LGD_ADMIN_GEOMETRY"
    total: int
    limit: int
    offset: int
    villages: list[VillageSummaryOut]
    spatial_provenance: dict[str, Any]


class VillageDetailResponse(BaseModel):
    data_type: str = "LGD_ADMIN_GEOMETRY"
    object_id: int
    lgd_code: str
    name: str
    mandal: str
    subdis_lgd: str
    subdis_type: str
    district: str
    dist_lgd: str
    state_lgd: str
    category: str
    lat: float
    lon: float
    bbox: dict[str, float]
    area_sq_km: float | None
    nearest_grid_cell: dict[str, float]
    shared_polygon_count: int
    mandal_matches: list[dict[str, Any]]
    soil_available: bool
    soil_status: str
    soil_profile: dict[str, Any] | None
    spatial_provenance: SpatialProvenance


class FarmCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    village_lgd_code: str = Field(..., min_length=1, max_length=50)
    village_object_id: int | None = Field(default=None, ge=1)
    latitude: float
    longitude: float
    acreage: float = Field(..., gt=0, le=10000)
    crop: str = Field(..., min_length=1, max_length=40)
    variety: str | None = Field(default=None, max_length=80)
    sowing_date: date
    water_source: str = Field(..., min_length=1, max_length=40)
    soil_override: dict[str, Any] | None = None


class FarmOut(BaseModel):
    id: str
    name: str
    village_object_id: int
    village_lgd_code: str
    village_name: str
    mandal: str
    district: str
    latitude: float
    longitude: float
    acreage: float
    crop: str
    variety: str | None
    sowing_date: date
    water_source: str
    nearest_grid_key: str
    soil_override: dict[str, Any] | None
    active: bool
    created_at: datetime
    updated_at: datetime
    spatial_provenance: SpatialProvenance


class FarmListResponse(BaseModel):
    total: int
    farms: list[FarmOut]
    spatial_provenance: dict[str, Any]
