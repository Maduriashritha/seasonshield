from functools import lru_cache
from math import atan2, cos, isfinite, radians, sin, sqrt
from pathlib import Path

import numpy as np
import pandas as pd


# ==========================================
# SEASONSHIELD - WEATHER DATA SERVICE
# ==========================================

BASE_DIR = Path(__file__).resolve().parent.parent

RAINFALL_FILE = (
    BASE_DIR
    / "data"
    / "processed"
    / "telangana_gridded_rainfall_2025.csv"
)

MAX_GRID_DISTANCE_KM = 50.0


def validate_coordinates(latitude, longitude):
    """Validate that coordinates are finite geographic lat/lon floats."""
    try:
        lat = float(latitude)
        lon = float(longitude)
    except (TypeError, ValueError):
        raise ValueError("Latitude and longitude must be valid numbers.")

    if not (isfinite(lat) and isfinite(lon)):
        raise ValueError("Latitude and longitude must be finite numbers.")

    if not (-90.0 <= lat <= 90.0):
        raise ValueError("Latitude must be between -90 and 90 degrees.")

    if not (-180.0 <= lon <= 180.0):
        raise ValueError("Longitude must be between -180 and 180 degrees.")

    return lat, lon


def calculate_distance(lat1, lon1, lat2, lon2):
    """Calculate great-circle distance (km) between two geographical points."""
    earth_radius = 6371.0

    lat1, lon1, lat2, lon2 = map(
        radians, [lat1, lon1, lat2, lon2]
    )

    dlat = lat2 - lat1
    dlon = lon2 - lon1

    a = (
        sin(dlat / 2) ** 2
        + cos(lat1) * cos(lat2) * sin(dlon / 2) ** 2
    )
    a = min(1.0, max(0.0, a))

    return earth_radius * 2 * atan2(
        sqrt(a), sqrt(max(0.0, 1.0 - a))
    )


@lru_cache(maxsize=1)
def _load_rainfall_dataset():
    """Load and index the rainfall dataset once in memory."""
    if not RAINFALL_FILE.exists():
        raise FileNotFoundError(
            f"Rainfall dataset not found: {RAINFALL_FILE}"
        )

    df = pd.read_csv(RAINFALL_FILE)
    df["DATE"] = pd.to_datetime(df["DATE"], errors="coerce")
    df["RAINFALL_mm"] = pd.to_numeric(df["RAINFALL_mm"], errors="coerce")
    df = df.dropna(subset=["LATITUDE", "LONGITUDE", "RAINFALL_mm", "DATE"])
    df = df.sort_values(["LATITUDE", "LONGITUDE", "DATE"]).reset_index(drop=True)

    grid_locations = df[["LATITUDE", "LONGITUDE"]].drop_duplicates().reset_index(drop=True)
    grid_lats = grid_locations["LATITUDE"].to_numpy(dtype=np.float64)
    grid_lons = grid_locations["LONGITUDE"].to_numpy(dtype=np.float64)
    grid_lats_rad = np.radians(grid_lats)
    grid_lons_rad = np.radians(grid_lons)

    # Pre-group by (lat, lon) for fast O(1) slice lookups
    series_by_cell = {
        (float(lat), float(lon)): group[["DATE", "RAINFALL_mm"]].reset_index(drop=True)
        for (lat, lon), group in df.groupby(["LATITUDE", "LONGITUDE"], sort=False)
    }

    return grid_lats, grid_lons, grid_lats_rad, grid_lons_rad, series_by_cell


def _find_nearest_grid_cell(latitude, longitude):
    """Find the nearest IMD grid cell within MAX_GRID_DISTANCE_KM."""
    lat, lon = validate_coordinates(latitude, longitude)
    grid_lats, grid_lons, grid_lats_rad, grid_lons_rad, series_by_cell = _load_rainfall_dataset()

    lat_rad = radians(lat)
    lon_rad = radians(lon)
    dlat = grid_lats_rad - lat_rad
    dlon = grid_lons_rad - lon_rad

    a = np.sin(dlat / 2.0) ** 2 + np.cos(lat_rad) * np.cos(grid_lats_rad) * np.sin(dlon / 2.0) ** 2
    a = np.clip(a, 0.0, 1.0)
    distances_km = 6371.0 * 2.0 * np.arctan2(np.sqrt(a), np.sqrt(1.0 - a))

    nearest_idx = int(np.argmin(distances_km))
    distance_km = float(distances_km[nearest_idx])

    if distance_km > MAX_GRID_DISTANCE_KM:
        raise ValueError(
            f"Location ({lat:.4f}, {lon:.4f}) is {distance_km:.1f} km from the nearest "
            f"supported Telangana rainfall grid cell (maximum allowed: {MAX_GRID_DISTANCE_KM:.0f} km)."
        )

    grid_lat = float(grid_lats[nearest_idx])
    grid_lon = float(grid_lons[nearest_idx])
    location_data = series_by_cell[(grid_lat, grid_lon)]

    return grid_lat, grid_lon, distance_km, location_data


def get_weather_data(latitude, longitude):
    grid_lat, grid_lon, distance_km, location_data = _find_nearest_grid_cell(
        latitude, longitude
    )

    rainfall = location_data["RAINFALL_mm"]

    # ----------------------------------
    # RAINFALL STATISTICS (FULL YEAR)
    # ----------------------------------

    total_rainfall = rainfall.sum()
    average_daily_rainfall = rainfall.mean()
    rainy_days = int((rainfall >= 2.5).sum())
    dry_days = int((rainfall < 2.5).sum())
    heavy_rain_days = int((rainfall >= 64.5).sum())

    # ----------------------------------
    # LONGEST CONSECUTIVE DRY SPELL
    # ----------------------------------

    longest_dry_spell = 0
    current_dry_spell = 0

    for value in rainfall:
        if value < 2.5:
            current_dry_spell += 1
            longest_dry_spell = max(longest_dry_spell, current_dry_spell)
        else:
            current_dry_spell = 0

    # ----------------------------------
    # RETURN RESULTS
    # ----------------------------------

    return {
        "data_source": "IMD 0.25 degree gridded rainfall",
        "data_type": "OBSERVED_2025",
        "observation_scope": "FULL_YEAR_2025",
        "grid_location": {
            "latitude": grid_lat,
            "longitude": grid_lon,
            "distance_from_farm_km": round(distance_km, 2)
        },
        "observation_period": {
            "start_date": str(location_data["DATE"].min().date()),
            "end_date": str(location_data["DATE"].max().date()),
            "observation_days": len(location_data)
        },
        "rainfall_statistics": {
            "total_rainfall_mm": round(float(total_rainfall), 2),
            "average_daily_rainfall_mm": round(float(average_daily_rainfall), 2),
            "rainy_days": rainy_days,
            "dry_days": dry_days,
            "heavy_rain_days": heavy_rain_days,
            "longest_dry_spell_days": longest_dry_spell
        }
    }


def get_daily_rainfall(latitude, longitude):
    _, _, _, location_data = _find_nearest_grid_cell(latitude, longitude)

    return [
        {
            "date": date_val.strftime("%Y-%m-%d"),
            "rainfall_mm": float(rain_val)
        }
        for date_val, rain_val in zip(
            location_data["DATE"],
            location_data["RAINFALL_mm"]
        )
    ]


if __name__ == "__main__":
    import json

    result = get_weather_data(
        latitude=17.7167,
        longitude=78.6500
    )

    print(json.dumps(result, indent=4))