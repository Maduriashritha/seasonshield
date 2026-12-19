from functools import lru_cache
import json
from pathlib import Path

import pandas as pd

from models.profiles import CROP_PROFILES, normalize_crop_name

BASE_DIR = Path(__file__).resolve().parent.parent
VARIETIES_CSV = BASE_DIR / "data" / "processed" / "crop_varieties_clean.csv"
VERIFIED_ENRICHMENT_JSON = BASE_DIR / "data" / "enriched" / "crop_varieties_verified.json"
DISTRICT_RAINFALL_CSV = BASE_DIR / "data" / "processed" / "telangana_district_rainfall.csv"


def _map_to_canonical_crop(raw_crop: str) -> str:
    cleaned = str(raw_crop).strip()
    if cleaned.lower().startswith("red gram"):
        return "Red gram"
    return cleaned


@lru_cache(maxsize=1)
def _load_crop_varieties():
    if not VARIETIES_CSV.exists():
        raise FileNotFoundError(f"Crop varieties dataset not found: {VARIETIES_CSV}")

    df = pd.read_csv(VARIETIES_CSV)

    enrichment_map = {}
    if VERIFIED_ENRICHMENT_JSON.exists():
        with VERIFIED_ENRICHMENT_JSON.open("r", encoding="utf-8") as fh:
            for item in json.load(fh):
                key = (item["crop"].strip().lower(), item["variety"].strip().lower())
                enrichment_map[key] = item

    records = []
    for _, row in df.iterrows():
        raw_crop = str(row.get("crop", "")).strip()
        variety_name = str(row.get("variety", "")).strip()
        key = (raw_crop.lower(), variety_name.lower())
        enriched = enrichment_map.get(key, {})

        records.append({
            "crop": _map_to_canonical_crop(raw_crop),
            "dataset_crop_label": raw_crop,
            "variety": variety_name,
            "season": str(row.get("season", "")).strip(),
            "duration_days_min": enriched.get("duration_days_min"),
            "duration_days_max": enriched.get("duration_days_max"),
            "duration_note": enriched.get(
                "duration_note",
                "Duration not verified in current enrichment file."
            ),
            "duration_source_url": enriched.get("duration_source_url"),
            "duration_confidence": enriched.get("duration_confidence", "unverified"),
            "sowing_window": str(row.get("sowing_window", "")).strip(),
            "cultivation_practice": str(row.get("cultivation_practice", "")).strip(),
            "water_or_weather_note": str(row.get("water_or_weather_note", "")).strip(),
            "source_type": str(row.get("source_type", "")).strip(),
            "source_url": str(row.get("source_url", "")).strip(),
            "confidence": str(row.get("confidence", "")).strip(),
        })

    return tuple(records)


def get_crop_varieties(crop: str = None):
    """Return verified PJTSAU/ICRISAT crop variety metadata (optionally filtered by crop)."""
    all_records = _load_crop_varieties()

    if crop is not None:
        canonical = normalize_crop_name(crop)
        filtered = [r for r in all_records if r["crop"] == canonical]
        crop_filter = canonical
    else:
        filtered = list(all_records)
        crop_filter = None

    return {
        "data_source": "PJTSAU official pages & advisories (original CSV preserved) + verified duration enrichment",
        "crop_filter": crop_filter,
        "available_crops": list(CROP_PROFILES.keys()),
        "variety_count": len(filtered),
        "varieties": filtered,
        "notes": [
            "Original crop_varieties_clean.csv has duration_days unpopulated; durations are joined separately from enriched/crop_varieties_verified.json.",
            "Cotton hybrid duration is intentionally left null because maturity varies by notified hybrid.",
            "Always confirm seed availability and sowing dates against the current-season PJTSAU/KVK district bulletin."
        ]
    }


@lru_cache(maxsize=1)
def _load_verified_districts():
    if not DISTRICT_RAINFALL_CSV.exists():
        raise FileNotFoundError(f"District rainfall dataset not found: {DISTRICT_RAINFALL_CSV}")

    df = pd.read_csv(DISTRICT_RAINFALL_CSV, usecols=["State", "District"])
    tg = df[df["State"].astype(str).str.strip().str.upper() == "TELANGANA"]
    districts = sorted(tg["District"].astype(str).str.strip().unique().tolist())
    return tuple(districts)


def get_verified_districts():
    """Return the 33 verified Telangana districts from the IMD district dataset."""
    districts = list(_load_verified_districts())
    return {
        "data_source": "IMD District-wise Daily Rainfall (telangana_district_rainfall.csv)",
        "data_type": "VERIFIED_TELANGANA_DISTRICTS",
        "state": "Telangana",
        "district_count": len(districts),
        "districts": districts,
        "note": (
            "Replaces placeholder village strings (e.g., 'Village 4') with verified "
            "Telangana district names present in the bundled IMD dataset."
        )
    }
