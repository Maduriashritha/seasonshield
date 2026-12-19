import hashlib
import json
import logging
import math
import os
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from services.weather_data import get_daily_rainfall, validate_coordinates

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent
CACHE_DIR = BASE_DIR / "data" / "cache"

NASA_POWER_URL = "https://power.larc.nasa.gov/api/temporal/daily/point"
OPEN_METEO_ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
OPEN_METEO_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

NASA_PARAMETERS = "PRECTOTCORR,T2M_MAX,T2M_MIN,RH2M,ALLSKY_SFC_SW_DWN"
NASA_SENTINELS = {-999.0, -999, -99.0, -99}

HISTORICAL_CACHE_TTL_SECONDS = 30 * 24 * 3600  # 30 days
STALE_CACHE_MAX_AGE_SECONDS = 180 * 24 * 3600  # 180 days max stale fallback
FORECAST_CACHE_TTL_SECONDS = 3 * 3600  # 3 hours
DRY_DAY_THRESHOLD_MM = 2.5
HEAVY_RAIN_THRESHOLD_MM = 64.5
DEFAULT_TIMEOUT_SECONDS = 20.0

_HTTP_CLIENT_LOCK = threading.Lock()
_HTTP_CLIENT: httpx.Client | None = None


def _get_http_client() -> httpx.Client:
    global _HTTP_CLIENT
    with _HTTP_CLIENT_LOCK:
        if _HTTP_CLIENT is None or _HTTP_CLIENT.is_closed:
            _HTTP_CLIENT = httpx.Client(
                timeout=DEFAULT_TIMEOUT_SECONDS,
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
                headers={"User-Agent": "SeasonShield-Backend/1.4"},
            )
        return _HTTP_CLIENT


class _TransientWeatherAPIError(RuntimeError):
    """Raised on retryable HTTP 429/5xx or network failures."""


def _clean_numeric(value, *, min_val=None, max_val=None, sentinels=()):
    """Convert raw API value to finite float or None if missing/sentinel/invalid."""
    if value is None:
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num):
        return None
    if num in sentinels:
        return None
    if min_val is not None and num < min_val:
        return None
    if max_val is not None and num > max_val:
        return None
    return round(num, 3)


def _cache_path(source: str, lat: float, lon: float, start_date: str, end_date: str) -> Path:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    key = f"{source}:{lat:.2f}:{lon:.2f}:{start_date}:{end_date}"
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]
    return CACHE_DIR / f"{source}_{digest}.json"


def _read_cache(path: Path, max_age_seconds: int):
    if not path.exists():
        return None, False
    try:
        with path.open("r", encoding="utf-8") as fh:
            payload = json.load(fh)
        age = time.time() - payload.get("_cached_at", 0)
        is_fresh = age <= max_age_seconds
        return payload.get("data"), is_fresh
    except Exception as exc:
        logger.warning("Failed reading weather cache %s: %s", path.name, exc)
        return None, False


def _write_cache(path: Path, data: dict):
    """Atomically write JSON cache via temp file + os.replace to prevent partial reads."""
    tmp_path = None
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=CACHE_DIR, suffix=".tmp", delete=False
        ) as tmp:
            tmp_path = Path(tmp.name)
            json.dump({"_cached_at": time.time(), "data": data}, tmp)
        os.replace(tmp_path, path)
    except Exception as exc:
        logger.warning("Failed writing weather cache %s: %s", path.name, exc)
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass


@retry(
    reraise=True,
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=0.5, min=0.5, max=4.0),
    retry=retry_if_exception_type(_TransientWeatherAPIError),
)
def _http_get_json(url: str, params: dict, timeout: float = DEFAULT_TIMEOUT_SECONDS) -> dict:
    try:
        response = _get_http_client().get(url, params=params, timeout=timeout)
    except (httpx.TimeoutException, httpx.TransportError) as exc:
        raise _TransientWeatherAPIError(f"Network error contacting {url}: {exc}") from exc

    if response.status_code in (429, 500, 502, 503, 504):
        raise _TransientWeatherAPIError(
            f"Transient HTTP {response.status_code} from {url}"
        )

    response.raise_for_status()
    return response.json()


def _deduplicate_and_sort(records: list[dict]) -> tuple[list[dict], int]:
    """Deduplicate daily records by ISO date and sort chronologically."""
    seen = {}
    duplicates = 0
    for rec in records:
        d = rec["date"]
        if d in seen:
            duplicates += 1
        seen[d] = rec
    ordered = [seen[k] for k in sorted(seen.keys())]
    return ordered, duplicates


def _longest_dry_spell(precip_values: list[float]) -> int:
    longest = 0
    current = 0
    for val in precip_values:
        if val is None:
            current = 0
            continue
        if val < DRY_DAY_THRESHOLD_MM:
            current += 1
            longest = max(longest, current)
        else:
            current = 0
    return longest


def _summarize_records(records: list[dict]) -> dict:
    """Compute annual and Kharif (Jun–Oct) summary statistics without treating nulls as 0."""
    valid_rain = [r["precipitation_mm"] for r in records if r.get("precipitation_mm") is not None]
    missing_rain = len(records) - len(valid_rain)
    valid_tmax = [r["temp_max_c"] for r in records if r.get("temp_max_c") is not None]
    valid_tmin = [r["temp_min_c"] for r in records if r.get("temp_min_c") is not None]

    kharif_by_year = {}
    for r in records:
        dt = datetime.strptime(r["date"], "%Y-%m-%d")
        if 6 <= dt.month <= 10:
            kharif_by_year.setdefault(dt.year, []).append(r)

    kharif_yearly = []
    for year in sorted(kharif_by_year.keys()):
        yr_rows = kharif_by_year[year]
        yr_rain = [x["precipitation_mm"] for x in yr_rows if x.get("precipitation_mm") is not None]
        yr_rain_seq = [x.get("precipitation_mm") for x in yr_rows]
        kharif_yearly.append({
            "year": year,
            "observation_days": len(yr_rows),
            "valid_precipitation_days": len(yr_rain),
            "missing_precipitation_days": len(yr_rows) - len(yr_rain),
            "total_rainfall_mm": round(sum(yr_rain), 2) if yr_rain else None,
            "rainy_days": sum(1 for v in yr_rain if v >= DRY_DAY_THRESHOLD_MM),
            "heavy_rain_days": sum(1 for v in yr_rain if v >= HEAVY_RAIN_THRESHOLD_MM),
            "longest_dry_spell_days": _longest_dry_spell(yr_rain_seq),
        })

    return {
        "total_records": len(records),
        "valid_precipitation_days": len(valid_rain),
        "missing_precipitation_days": missing_rain,
        "missing_temperature_max_days": len(records) - len(valid_tmax),
        "missing_temperature_min_days": len(records) - len(valid_tmin),
        "completeness_pct": round((len(valid_rain) / len(records)) * 100, 2) if records else 0.0,
        "total_rainfall_mm": round(sum(valid_rain), 2) if valid_rain else None,
        "mean_temp_max_c": round(sum(valid_tmax) / len(valid_tmax), 2) if valid_tmax else None,
        "mean_temp_min_c": round(sum(valid_tmin) / len(valid_tmin), 2) if valid_tmin else None,
        "kharif_year_count": len(kharif_yearly),
        "kharif_yearly_summary": kharif_yearly,
    }


def _parse_nasa_power_response(payload: dict) -> list[dict]:
    params_data = payload.get("properties", {}).get("parameter", {})
    precip = params_data.get("PRECTOTCORR", {})
    tmax = params_data.get("T2M_MAX", {})
    tmin = params_data.get("T2M_MIN", {})
    rh = params_data.get("RH2M", {})
    solar = params_data.get("ALLSKY_SFC_SW_DWN", {})

    all_keys = sorted(
        set(precip.keys()) | set(tmax.keys()) | set(tmin.keys()) | set(rh.keys()) | set(solar.keys())
    )

    records = []
    for raw_date in all_keys:
        try:
            iso_date = datetime.strptime(raw_date, "%Y%m%d").strftime("%Y-%m-%d")
        except ValueError:
            continue
        records.append({
            "date": iso_date,
            "precipitation_mm": _clean_numeric(precip.get(raw_date), min_val=0.0, max_val=1500.0, sentinels=NASA_SENTINELS),
            "temp_max_c": _clean_numeric(tmax.get(raw_date), min_val=-20.0, max_val=60.0, sentinels=NASA_SENTINELS),
            "temp_min_c": _clean_numeric(tmin.get(raw_date), min_val=-30.0, max_val=50.0, sentinels=NASA_SENTINELS),
            "relative_humidity_pct": _clean_numeric(rh.get(raw_date), min_val=0.0, max_val=100.0, sentinels=NASA_SENTINELS),
            "solar_radiation_mj_m2": _clean_numeric(solar.get(raw_date), min_val=0.0, max_val=50.0, sentinels=NASA_SENTINELS),
        })
    return records


def _parse_open_meteo_response(payload: dict) -> list[dict]:
    daily = payload.get("daily", {})
    dates = daily.get("time", [])
    precip = daily.get("precipitation_sum", [])
    tmax = daily.get("temperature_2m_max", [])
    tmin = daily.get("temperature_2m_min", [])
    et0 = daily.get("et0_fao_evapotranspiration", [])

    records = []
    for idx, raw_date in enumerate(dates):
        try:
            iso_date = datetime.strptime(raw_date, "%Y-%m-%d").strftime("%Y-%m-%d")
        except (TypeError, ValueError):
            continue
        records.append({
            "date": iso_date,
            "precipitation_mm": _clean_numeric(precip[idx] if idx < len(precip) else None, min_val=0.0, max_val=1500.0),
            "temp_max_c": _clean_numeric(tmax[idx] if idx < len(tmax) else None, min_val=-20.0, max_val=60.0),
            "temp_min_c": _clean_numeric(tmin[idx] if idx < len(tmin) else None, min_val=-30.0, max_val=50.0),
            "et0_mm": _clean_numeric(et0[idx] if idx < len(et0) else None, min_val=0.0, max_val=30.0),
        })
    return records


def _validate_date_range(start_date: str, end_date: str):
    try:
        start_dt = datetime.strptime(start_date, "%Y-%m-%d").date()
        end_dt = datetime.strptime(end_date, "%Y-%m-%d").date()
    except ValueError as exc:
        raise ValueError("start_date and end_date must use YYYY-MM-DD format.") from exc
    if start_dt > end_dt:
        raise ValueError("start_date must be on or before end_date.")
    if (end_dt - start_dt).days > 366 * 15:
        raise ValueError("Requested date range exceeds maximum of 15 years.")
    return start_dt, end_dt


def fetch_nasa_power_history(
    latitude: float,
    longitude: float,
    start_date: str,
    end_date: str,
    *,
    use_cache: bool = True,
) -> dict:
    """Fetch and cache daily agro-climatology from NASA POWER (primary historical source)."""
    lat, lon = validate_coordinates(latitude, longitude)
    start_dt, end_dt = _validate_date_range(start_date, end_date)
    cpath = _cache_path("nasa_power", lat, lon, start_date, end_date)

    if use_cache:
        cached, is_fresh = _read_cache(cpath, HISTORICAL_CACHE_TTL_SECONDS)
        if cached and is_fresh:
            return {**cached, "cache_status": "HIT"}

    params = {
        "parameters": NASA_PARAMETERS,
        "community": "AG",
        "longitude": round(lon, 4),
        "latitude": round(lat, 4),
        "start": start_dt.strftime("%Y%m%d"),
        "end": end_dt.strftime("%Y%m%d"),
        "format": "JSON",
    }
    payload = _http_get_json(NASA_POWER_URL, params)
    raw_records = _parse_nasa_power_response(payload)
    records, dupes_removed = _deduplicate_and_sort(raw_records)
    if not records:
        raise ValueError("NASA POWER returned no valid daily records.")

    result = {
        "data_source": "NASA POWER Daily Point API (Community: AG)",
        "data_type": "HISTORICAL_NASA_POWER",
        "location": {"latitude": round(lat, 4), "longitude": round(lon, 4)},
        "period": {"start_date": start_date, "end_date": end_date},
        "duplicate_dates_removed": dupes_removed,
        "summary": _summarize_records(records),
        "records": records,
    }
    if use_cache:
        _write_cache(cpath, result)
    return {**result, "cache_status": "MISS"}


def fetch_open_meteo_history(
    latitude: float,
    longitude: float,
    start_date: str,
    end_date: str,
    *,
    use_cache: bool = True,
) -> dict:
    """Fetch complementary historical daily weather + ET0 from Open-Meteo Archive."""
    lat, lon = validate_coordinates(latitude, longitude)
    _validate_date_range(start_date, end_date)
    cpath = _cache_path("open_meteo_archive", lat, lon, start_date, end_date)

    if use_cache:
        cached, is_fresh = _read_cache(cpath, HISTORICAL_CACHE_TTL_SECONDS)
        if cached and is_fresh:
            return {**cached, "cache_status": "HIT"}

    params = {
        "latitude": round(lat, 4),
        "longitude": round(lon, 4),
        "start_date": start_date,
        "end_date": end_date,
        "daily": "precipitation_sum,temperature_2m_max,temperature_2m_min,et0_fao_evapotranspiration",
        "timezone": "Asia/Kolkata",
    }
    payload = _http_get_json(OPEN_METEO_ARCHIVE_URL, params)
    raw_records = _parse_open_meteo_response(payload)
    records, dupes_removed = _deduplicate_and_sort(raw_records)
    if not records:
        raise ValueError("Open-Meteo Archive returned no valid daily records.")

    result = {
        "data_source": "Open-Meteo Historical Weather API (ERA5/reanalysis)",
        "data_type": "HISTORICAL_OPEN_METEO",
        "location": {"latitude": round(lat, 4), "longitude": round(lon, 4)},
        "period": {"start_date": start_date, "end_date": end_date},
        "duplicate_dates_removed": dupes_removed,
        "summary": _summarize_records(records),
        "records": records,
    }
    if use_cache:
        _write_cache(cpath, result)
    return {**result, "cache_status": "MISS"}


def fetch_open_meteo_forecast(
    latitude: float,
    longitude: float,
    forecast_days: int = 7,
    *,
    use_cache: bool = True,
) -> dict:
    """Fetch short-range live forecast from Open-Meteo (clearly labeled as forecast)."""
    lat, lon = validate_coordinates(latitude, longitude)
    if not (1 <= forecast_days <= 16):
        raise ValueError("forecast_days must be between 1 and 16.")

    today = datetime.now(timezone.utc).date().isoformat()
    end = (datetime.now(timezone.utc).date() + timedelta(days=forecast_days)).isoformat()
    cpath = _cache_path("open_meteo_forecast", lat, lon, today, end)

    if use_cache:
        cached, is_fresh = _read_cache(cpath, FORECAST_CACHE_TTL_SECONDS)
        if cached and is_fresh:
            return {**cached, "cache_status": "HIT"}

    params = {
        "latitude": round(lat, 4),
        "longitude": round(lon, 4),
        "daily": "precipitation_sum,temperature_2m_max,temperature_2m_min,et0_fao_evapotranspiration",
        "forecast_days": forecast_days,
        "timezone": "Asia/Kolkata",
    }
    payload = _http_get_json(OPEN_METEO_FORECAST_URL, params)
    raw_records = _parse_open_meteo_response(payload)
    records, dupes_removed = _deduplicate_and_sort(raw_records)

    result = {
        "data_source": "Open-Meteo Forecast API",
        "data_type": "LIVE_FORECAST_OPEN_METEO",
        "location": {"latitude": round(lat, 4), "longitude": round(lon, 4)},
        "forecast_days": forecast_days,
        "duplicate_dates_removed": dupes_removed,
        "records": records,
    }
    if use_cache:
        _write_cache(cpath, result)
    return {**result, "cache_status": "MISS"}


def get_historical_weather(
    latitude: float,
    longitude: float,
    start_date: str = "2020-01-01",
    end_date: str = "2025-12-31",
    include_records: bool = False,
    use_cache: bool = True,
) -> dict:
    """
    Primary historical weather entrypoint:
    1. Try NASA POWER (fresh cache or live).
    2. On failure, try stale NASA POWER cache.
    3. On failure, try Open-Meteo Archive as complementary fallback.
    4. On failure, fall back to local bundled IMD OBSERVED_2025 data (if within Telangana).
    """
    lat, lon = validate_coordinates(latitude, longitude)
    _validate_date_range(start_date, end_date)
    fallback_reasons = []

    try:
        data = fetch_nasa_power_history(lat, lon, start_date, end_date, use_cache=use_cache)
        output = dict(data)
        output["fallback_used"] = False
        if not include_records:
            output.pop("records", None)
        return output
    except Exception as exc:
        logger.warning("NASA POWER fetch failed: %s", exc)
        fallback_reasons.append(f"NASA POWER unavailable: {type(exc).__name__}")

    # Bounded stale NASA POWER cache fallback (max 180 days)
    cpath = _cache_path("nasa_power", lat, lon, start_date, end_date)
    stale, within_stale_cap = _read_cache(cpath, max_age_seconds=STALE_CACHE_MAX_AGE_SECONDS)
    if stale and within_stale_cap:
        output = {**stale, "cache_status": "STALE_CACHE_FALLBACK", "fallback_used": True, "fallback_reasons": fallback_reasons}
        if not include_records:
            output.pop("records", None)
        return output

    # Complementary Open-Meteo Archive fallback
    try:
        data = fetch_open_meteo_history(lat, lon, start_date, end_date, use_cache=use_cache)
        output = {**data, "fallback_used": True, "fallback_reasons": fallback_reasons}
        if not include_records:
            output.pop("records", None)
        return output
    except Exception as exc:
        logger.warning("Open-Meteo Archive fallback failed: %s", exc)
        fallback_reasons.append(f"Open-Meteo Archive unavailable: {type(exc).__name__}")

    # Final local offline fallback (bundled IMD 2025 observed rainfall)
    local_rows = get_daily_rainfall(lat, lon)
    records = [
        {
            "date": row["date"],
            "precipitation_mm": _clean_numeric(row["rainfall_mm"], min_val=0.0, max_val=1500.0),
            "temp_max_c": None,
            "temp_min_c": None,
        }
        for row in local_rows
    ]
    records, dupes_removed = _deduplicate_and_sort(records)
    fallback_reasons.append("Using bundled local IMD 2025 observed rainfall.")
    output = {
        "data_source": "IMD 0.25 degree gridded rainfall (local offline fallback)",
        "data_type": "OBSERVED_2025_LOCAL_FALLBACK",
        "location": {"latitude": round(lat, 4), "longitude": round(lon, 4)},
        "period": {
            "start_date": records[0]["date"] if records else None,
            "end_date": records[-1]["date"] if records else None,
        },
        "duplicate_dates_removed": dupes_removed,
        "summary": _summarize_records(records),
        "cache_status": "LOCAL_OFFLINE",
        "fallback_used": True,
        "fallback_reasons": fallback_reasons,
    }
    if include_records:
        output["records"] = records
    return output
