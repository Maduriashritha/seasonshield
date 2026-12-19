"""Additive SeasonShield v2 entrypoint (Option A).

Mounts /api/v2 onto an isolated FastAPI sub-application with v2 CORS methods
(GET, POST, PUT, PATCH, DELETE, OPTIONS) and mounts the untouched frozen
backend-v1.0.0 FastAPI app (main.app) at '/' with zero route duplication.

Run from backend/ using .venv-ml:
    .venv-ml/Scripts/python.exe -m uvicorn app_v2:app --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

import uuid

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

import main as frozen_v1
from v2.config import get_allowed_origins
from v2.router import router as v2_router
from v2.router_m2 import router_m2 as v2_router_m2
from v2.router_m3 import router_m3 as v2_router_m3
from v2.router_m4 import router_m4 as v2_router_m4
from v2.router_m5 import router_m5 as v2_router_m5
from v2.router_m6 import router_m6 as v2_router_m6

allowed_origins = get_allowed_origins()

v2_api = FastAPI(
    title="SeasonShield API v2 (Milestone 1)",
    description=(
        "Additive v2 foundation: JWT authentication, pre-indexed Telangana LGD "
        "village geometry (10,455 polygons), and owner-scoped farm registry. "
        "All spatial responses set field_level_calibrated=false."
    ),
    version="2.0.0-m1",
)

v2_api.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials="*" not in allowed_origins,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
)


@v2_api.middleware("http")
async def add_v2_security_headers(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
    response = await call_next(request)
    response.headers.setdefault("X-Request-ID", request_id)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    return response


v2_api.include_router(v2_router)
v2_api.include_router(v2_router_m2)
v2_api.include_router(v2_router_m3)
v2_api.include_router(v2_router_m4)
v2_api.include_router(v2_router_m5)
v2_api.include_router(v2_router_m6)

# Reuse the exact frozen v1 FastAPI app directly — zero edits to backend/main.py,
# zero duplication of its 18 routes.
app = FastAPI(
    title="SeasonShield Gateway",
    version=f"{frozen_v1.app.version}+v2.m1",
    openapi_url=None,
    docs_url=None,
    redoc_url=None,
)
app.mount("/api/v2", v2_api)
app.mount("/", frozen_v1.app)
