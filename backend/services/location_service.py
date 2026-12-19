import logging
import threading
import time

from geopy.exc import GeocoderServiceError, GeocoderTimedOut
from geopy.geocoders import Nominatim

logger = logging.getLogger(__name__)

geolocator = Nominatim(user_agent="SeasonShield_Agriculture_App")

_MAX_CACHE_ENTRIES = 256
_CACHE_LOCK = threading.Lock()
_THROTTLE_LOCK = threading.Lock()
_last_request_monotonic = 0.0
_NOMINATIM_MIN_INTERVAL_SEC = 1.0


class _PositiveGeocodeCache:
    """Thread-safe positive-only cache preserving .cache_clear() compatibility."""

    def __init__(self, maxsize: int = _MAX_CACHE_ENTRIES):
        self._maxsize = maxsize
        self._store: dict[str, tuple[str, float, float]] = {}

    def cache_clear(self) -> None:
        with _CACHE_LOCK:
            self._store.clear()

    def __call__(self, normalized_place: str):
        global _last_request_monotonic
        with _CACHE_LOCK:
            if normalized_place in self._store:
                return self._store[normalized_place]

        # Respect OSM Nominatim 1 req/sec policy
        with _THROTTLE_LOCK:
            now = time.monotonic()
            wait = _NOMINATIM_MIN_INTERVAL_SEC - (now - _last_request_monotonic)
            if wait > 0 and _last_request_monotonic > 0:
                time.sleep(wait)
            _last_request_monotonic = time.monotonic()

        location = geolocator.geocode(
            normalized_place,
            country_codes="in",
            exactly_one=True,
            timeout=10,
        )

        # Do NOT cache None misses permanently
        if location is None:
            return None

        entry = (
            location.address,
            float(location.latitude),
            float(location.longitude),
        )
        with _CACHE_LOCK:
            if len(self._store) >= self._maxsize:
                self._store.pop(next(iter(self._store)))
            self._store[normalized_place] = entry
        return entry


_geocode_cached = _PositiveGeocodeCache()


def get_coordinates(place_name):
    if not isinstance(place_name, str) or not place_name.strip():
        return {
            "success": False,
            "error_type": "INVALID",
            "message": "Please enter a valid place name.",
        }

    cleaned = " ".join(place_name.strip().split())
    if len(cleaned) < 2:
        return {
            "success": False,
            "error_type": "INVALID",
            "message": "Place name must be at least 2 characters long.",
        }

    try:
        result = _geocode_cached(cleaned.lower())

        if result is None:
            return {
                "success": False,
                "error_type": "NOT_FOUND",
                "message": "Location not found. Please enter a valid place.",
            }

        address, latitude, longitude = result
        return {
            "success": True,
            "place": address,
            "latitude": latitude,
            "longitude": longitude,
        }

    except (GeocoderTimedOut, GeocoderServiceError, OSError) as e:
        logger.warning("Geocoding service error for %r: %s", cleaned, e)
        return {
            "success": False,
            "error_type": "UNAVAILABLE",
            "message": "Location service is temporarily unavailable.",
        }