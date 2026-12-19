"""Pydantic v2 request schemas for SeasonShield v2 Milestone 5 Browser Web Push."""

from __future__ import annotations

from pydantic import BaseModel, Field


class PushKeys(BaseModel):
    p256dh: str = Field(..., min_length=40, max_length=256)
    auth: str = Field(..., min_length=16, max_length=128)


class PushSubscriptionCreateRequest(BaseModel):
    endpoint: str = Field(..., min_length=12, max_length=2048)
    keys: PushKeys
    user_agent: str | None = Field(default=None, max_length=180)


class PushDispatchRequest(BaseModel):
    dry_run: bool = False
    limit: int = Field(default=100, ge=1, le=500)
