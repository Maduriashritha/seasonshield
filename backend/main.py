import logging
import os
import uuid
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware

from services.alert_engine import generate_alerts
from services.crop_stage_analysis import analyze_crop_stage_risk
from services.crop_varieties import DISTRICT_RAINFALL_CSV, VARIETIES_CSV, get_crop_varieties, get_verified_districts
from services.dry_spell_analysis import detect_dry_spells
from services.gemini_service import is_gemini_configured
from services.historical_weather import (
    CACHE_DIR,
    fetch_open_meteo_forecast,
    get_historical_weather,
)
from services.location_service import get_coordinates
from services.ml_service import (
    compute_hybrid_risk,
    get_ml_status,
    predict_weather_risk,
)
from services.recommendation_engine import generate_recommendations
from services.risk_engine import run_risk_analysis
from services.weather_data import RAINFALL_FILE, get_weather_data

load_dotenv(Path(__file__).resolve().parent / ".env")

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)
logger = logging.getLogger("seasonshield.api")

_raw_origins = os.getenv(
    "ALLOWED_ORIGINS",
    "http://localhost:3000,http://localhost:5173,http://127.0.0.1:3000,http://127.0.0.1:5173"
)
ALLOWED_ORIGINS = [
    origin.strip() for origin in _raw_origins.split(",") if origin.strip()
]
ALLOW_CREDENTIALS = "*" not in ALLOWED_ORIGINS

app = FastAPI(
    title="SeasonShield API",
    description=(
        "Weather-based agricultural risk assessment system. "
        "Explicitly distinguishes observed IMD 2025 rainfall, "
        "multi-year NASA POWER / Open-Meteo historical data, "
        "live short-range forecasts, single-year heuristic simulations, "
        "and validated ML probabilistic weather-risk predictions "
        "(dry_spell_14d v3.0.0 Logistic Regression + Platt; excess_rain_14d v2.0.0) "
        "with model-appropriate exact/cached SHAP explanations."
    ),
    version="1.4.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=ALLOW_CREDENTIALS,
    allow_methods=["GET", "OPTIONS"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_security_and_trace_headers(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
    response = await call_next(request)
    response.headers.setdefault("X-Request-ID", request_id)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    return response


def _handle_service_error(exc: Exception):
    """Map service exceptions to safe, semantically accurate HTTP errors."""
    if isinstance(exc, HTTPException):
        raise exc
    if isinstance(exc, ValueError):
        raise HTTPException(status_code=400, detail=str(exc))
    if isinstance(exc, FileNotFoundError):
        logger.error("Required dataset missing: %s", exc)
        raise HTTPException(
            status_code=503,
            detail="Weather dataset is temporarily unavailable."
        )
    logger.exception("Unhandled backend error")
    raise HTTPException(
        status_code=500,
        detail="An internal server error occurred."
    )


@app.get("/", tags=["System"])
def home():
    return {
        "message": "Welcome to SeasonShield!",
        "status": "Backend is running successfully",
        "version": app.version
    }


@app.get("/health", tags=["System"])
def health_check():
    dataset_available = RAINFALL_FILE.exists()
    varieties_available = VARIETIES_CSV.exists()
    districts_available = DISTRICT_RAINFALL_CSV.exists()
    cache_writable = False
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache_writable = os.access(CACHE_DIR, os.W_OK)
    except OSError:
        cache_writable = False
    ml_status = get_ml_status()
    return {
        "status": "healthy" if dataset_available else "degraded",
        "application": "SeasonShield",
        "dataset_available": dataset_available,
        "varieties_available": varieties_available,
        "districts_available": districts_available,
        "cache_writable": cache_writable,
        "ml_runtime_available": ml_status["ml_runtime_available"],
        "ml_artifacts_present": {
            t: info["artifact_present"] for t, info in ml_status["models"].items()
        },
        "gemini_configured": is_gemini_configured(),
    }


@app.get(
    "/districts",
    tags=["Agricultural Data"],
    summary="List verified Telangana districts"
)
def districts():
    """Return the 33 verified Telangana districts from the bundled IMD dataset."""
    try:
        return get_verified_districts()
    except Exception as e:
        _handle_service_error(e)


@app.get(
    "/villages",
    tags=["Agricultural Data"],
    summary="Village endpoint (placeholders removed; lists verified districts)"
)
def get_villages():
    """
    Placeholder village names (e.g., 'Village 4') have been removed so no
    fabricated location data is served. Verified Telangana districts are
    returned under `districts` until genuine village-level data is integrated.
    """
    try:
        district_data = get_verified_districts()
        return {
            "data_type": "VERIFIED_TELANGANA_DISTRICTS",
            "villages": [],
            "districts": district_data["districts"],
            "district_count": district_data["district_count"],
            "note": (
                "Placeholder village names were removed to avoid fabricated data. "
                "Verified village-level records are not yet bundled; use /districts "
                "for the 33 verified Telangana districts."
            )
        }
    except Exception as e:
        _handle_service_error(e)


@app.get(
    "/crop-varieties",
    tags=["Agricultural Data"],
    summary="Get verified PJTSAU/ICRISAT crop varieties"
)
def crop_varieties(
    crop: Optional[str] = Query(
        None,
        min_length=1,
        max_length=50,
        description="Optional crop filter (Rice, Cotton, Maize, Groundnut, Red gram)."
    )
):
    try:
        return get_crop_varieties(crop)
    except Exception as e:
        _handle_service_error(e)


@app.get("/location", tags=["Weather & Location"])
def location(place: str = Query(..., min_length=2, max_length=120)):
    try:
        result = get_coordinates(place)

        if not result["success"]:
            status_code = 503 if result.get("error_type") == "UNAVAILABLE" else 404
            raise HTTPException(
                status_code=status_code,
                detail=result["message"]
            )

        return {
            "message": "Location identified successfully",
            "location": result
        }

    except Exception as e:
        _handle_service_error(e)


@app.get("/weather", tags=["Weather & Location"])
def weather(
    latitude: float = Query(..., ge=-90, le=90),
    longitude: float = Query(..., ge=-180, le=180)
):
    """Return observed 2025 full-year IMD 0.25-degree gridded rainfall stats."""
    try:
        return get_weather_data(latitude, longitude)
    except Exception as e:
        _handle_service_error(e)


@app.get(
    "/weather/historical",
    tags=["Weather & Location"],
    summary="Multi-year historical weather (NASA POWER primary, Open-Meteo/IMD fallback)"
)
def weather_historical(
    latitude: float = Query(..., ge=-90, le=90),
    longitude: float = Query(..., ge=-180, le=180),
    start_date: str = Query("2020-01-01", pattern=r"^\d{4}-\d{2}-\d{2}$"),
    end_date: str = Query("2025-12-31", pattern=r"^\d{4}-\d{2}-\d{2}$"),
    include_records: bool = Query(
        False,
        description="Include raw daily records in addition to Kharif annual summaries."
    )
):
    try:
        return get_historical_weather(
            latitude=latitude,
            longitude=longitude,
            start_date=start_date,
            end_date=end_date,
            include_records=include_records,
        )
    except Exception as e:
        _handle_service_error(e)


@app.get(
    "/weather/forecast",
    tags=["Weather & Location"],
    summary="Short-range live forecast (Open-Meteo)"
)
def weather_forecast(
    latitude: float = Query(..., ge=-90, le=90),
    longitude: float = Query(..., ge=-180, le=180),
    forecast_days: int = Query(7, ge=1, le=16)
):
    try:
        return fetch_open_meteo_forecast(
            latitude=latitude,
            longitude=longitude,
            forecast_days=forecast_days,
        )
    except Exception as e:
        _handle_service_error(e)


@app.get("/dry-spells", tags=["Risk Analysis"])
def dry_spells(
    latitude: float = Query(..., ge=-90, le=90),
    longitude: float = Query(..., ge=-180, le=180)
):
    """Detect Kharif (Jun-Oct) consecutive dry spells in observed 2025 IMD rainfall."""
    try:
        return detect_dry_spells(latitude, longitude)
    except Exception as e:
        _handle_service_error(e)


@app.get(
    "/crop-stages",
    tags=["Risk Analysis"],
    summary="Analyze historical dry-spell overlap with critical crop stages"
)
def crop_stages(
    latitude: float = Query(..., ge=-90, le=90),
    longitude: float = Query(..., ge=-180, le=180),
    crop: str = Query(..., min_length=1, max_length=50),
    sowing_date: str = Query(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
):
    """
    Evaluate whether observed 2025 Kharif dry spells overlapped the Days-After-Sowing
    (Day 0) critical-stage windows for the specified crop and sowing date.
    Missing observation coverage is reported explicitly as `OUTSIDE_OBSERVATION_PERIOD`.
    """
    try:
        return analyze_crop_stage_risk(
            latitude,
            longitude,
            crop,
            sowing_date
        )
    except Exception as e:
        _handle_service_error(e)


@app.get(
    "/risk",
    tags=["Risk Analysis"],
    summary="Run single-year heuristic rainfall risk simulation"
)
def risk(
    latitude: float = Query(..., ge=-90, le=90),
    longitude: float = Query(..., ge=-180, le=180),
    crop: str = Query(..., min_length=1, max_length=50),
    sowing_date: str = Query(..., pattern=r"^\d{4}-\d{2}-\d{2}$"),
    acreage: float = Query(1.0, gt=0, le=10000)
):
    """
    Run the existing 500-iteration sliding-window simulation over observed 2025
    rainfall. Explicitly labeled `SINGLE_YEAR_HEURISTIC_SIMULATION` (not an ML
    prediction or multi-year calibrated probability).
    """
    try:
        return run_risk_analysis(
            latitude,
            longitude,
            crop,
            sowing_date,
            acreage
        )
    except Exception as e:
        _handle_service_error(e)


@app.get("/alerts", tags=["Advisories"])
def alerts(
    latitude: float = Query(..., ge=-90, le=90),
    longitude: float = Query(..., ge=-180, le=180),
    crop: str = Query(..., min_length=1, max_length=50),
    sowing_date: str = Query(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
):
    """Generate historical dry-spell alerts with batched, cached Gemini explanations."""
    try:
        return generate_alerts(
            latitude,
            longitude,
            crop,
            sowing_date
        )
    except Exception as e:
        _handle_service_error(e)


@app.get("/recommendations", tags=["Advisories"])
def recommendations(
    latitude: float = Query(..., ge=-90, le=90),
    longitude: float = Query(..., ge=-180, le=180),
    crop: str = Query(..., min_length=1, max_length=50),
    sowing_date: str = Query(..., pattern=r"^\d{4}-\d{2}-\d{2}$"),
    acreage: float = Query(1.0, gt=0, le=10000),
    water_source: str = Query("Borewell", min_length=1, max_length=50)
):
    """Generate preparedness recommendations plus verified PJTSAU/ICRISAT crop varieties."""
    try:
        return generate_recommendations(
            latitude,
            longitude,
            crop,
            sowing_date,
            acreage,
            water_source
        )
    except Exception as e:
        _handle_service_error(e)


@app.get("/analyze", tags=["Advisories"])
def analyze_location(
    place: str = Query(..., min_length=2, max_length=120),
    crop: str = Query(..., min_length=1, max_length=50),
    sowing_date: str = Query(..., pattern=r"^\d{4}-\d{2}-\d{2}$"),
    acreage: float = Query(1.0, gt=0, le=10000),
    water_source: str = Query("Borewell", min_length=1, max_length=50)
):
    try:
        # 1. Convert place name into coordinates
        location_data = get_coordinates(place)

        if not location_data["success"]:
            status_code = 503 if location_data.get("error_type") == "UNAVAILABLE" else 404
            raise HTTPException(
                status_code=status_code,
                detail=location_data["message"]
            )

        latitude = location_data["latitude"]
        longitude = location_data["longitude"]

        # 2. Get historical rainfall information
        weather_data = get_weather_data(latitude, longitude)

        # 3. Detect dry spells
        dry_spell_data = detect_dry_spells(latitude, longitude)

        # 4. Generate agricultural risk alerts
        alert_data = generate_alerts(
            latitude,
            longitude,
            crop,
            sowing_date
        )

        # 5. Generate farming recommendations
        recommendation_data = generate_recommendations(
            latitude,
            longitude,
            crop,
            sowing_date,
            acreage,
            water_source,
            alerts_result=alert_data
        )

        return {
            "project": "SeasonShield",
            "analysis_type": "HISTORICAL_RAINFALL_BASED_RISK_ANALYSIS",
            "location": location_data,
            "weather_analysis": weather_data,
            "dry_spell_analysis": dry_spell_data,
            "risk_alerts": alert_data,
            "farming_recommendations": recommendation_data
        }

    except Exception as e:
        _handle_service_error(e)


@app.get(
    "/ml/models",
    tags=["ML Intelligence"],
    summary="Inspect P2 ML model availability, versions, and validation metrics"
)
def ml_models():
    """Return status and untouched temporal/spatial validation summaries for trained ML models."""
    try:
        return get_ml_status()
    except Exception as e:
        _handle_service_error(e)


@app.get(
    "/ml/predict-risk",
    tags=["ML Intelligence"],
    summary="Predict 14-day forward weather risk probability with SHAP explanations"
)
def ml_predict_risk(
    latitude: float = Query(..., ge=-90, le=90),
    longitude: float = Query(..., ge=-180, le=180),
    target: str = Query(
        "dry_spell_14d",
        pattern=r"^(dry_spell_14d|excess_rain_14d)$",
        description="Target weather hazard: dry_spell_14d or excess_rain_14d."
    ),
    as_of_date: Optional[str] = Query(
        None,
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Optional ISO date for historical replay; defaults to latest available window."
    )
):
    """
    Predict calibrated 14-day forward weather-risk probabilities using models
    trained on 2010-2025 NASA POWER + Open-Meteo ERA5 ET0 data (0 SoilGrids
    features active in production), returning top-5 signed feature contributions
    with explicit units and explainer method. Enforces Telangana bounds and
    rejects future/out-of-range as_of_date values. Gracefully reports
    `available: false` if the ML runtime or model artifacts are absent.
    """
    try:
        return predict_weather_risk(
            latitude=latitude,
            longitude=longitude,
            target=target,
            as_of_date=as_of_date,
        )
    except Exception as e:
        _handle_service_error(e)


@app.get(
    "/hybrid-risk",
    tags=["ML Intelligence"],
    summary="Hybrid intelligence combining observed, forecast, heuristic, and ML risk"
)
def hybrid_risk(
    latitude: float = Query(..., ge=-90, le=90),
    longitude: float = Query(..., ge=-180, le=180),
    crop: str = Query(..., min_length=1, max_length=50),
    sowing_date: str = Query(..., pattern=r"^\d{4}-\d{2}-\d{2}$"),
    acreage: float = Query(1.0, gt=0, le=10000),
    as_of_date: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
):
    """
    Additive hybrid risk view keeping observed IMD 2025 data, Open-Meteo live
    forecast, heuristic simulation, and ML probabilistic predictions strictly separated.
    """
    try:
        return compute_hybrid_risk(
            latitude=latitude,
            longitude=longitude,
            crop=crop,
            sowing_date=sowing_date,
            acreage=acreage,
            as_of_date=as_of_date,
        )
    except Exception as e:
        _handle_service_error(e)