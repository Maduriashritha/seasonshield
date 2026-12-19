# ==========================================
# SEASONSHIELD - VILLAGE AND CROP PROFILES
# ==========================================

# IMPORTANT:
# These village values are simulated demo assumptions.
# They are NOT verified historical measurements.

VILLAGE_PROFILES = {
    "Ramapuram": {
        "monsoon_onset_day": 159,  # June 8
        "onset_std_days": 6,
        "dry_spell_probability": 0.25,
        "heavy_rain_probability": 0.10,
        "soil_type": "Loamy",
        "drainage": "Good",
        "water_reliability": 0.80
    },

    "Kothapalli": {
        "monsoon_onset_day": 166,  # June 15
        "onset_std_days": 10,
        "dry_spell_probability": 0.55,
        "heavy_rain_probability": 0.05,
        "soil_type": "Red Sandy",
        "drainage": "Good",
        "water_reliability": 0.40
    },

    "Nallavagu": {
        "monsoon_onset_day": 161,  # June 10
        "onset_std_days": 7,
        "dry_spell_probability": 0.20,
        "heavy_rain_probability": 0.35,
        "soil_type": "Black Cotton",
        "drainage": "Poor",
        "water_reliability": 0.70
    },

    "Madhavaram": {
        "monsoon_onset_day": 164,
        "onset_std_days": 8,
        "dry_spell_probability": 0.35,
        "heavy_rain_probability": 0.15,
        "soil_type": "Red Loamy",
        "drainage": "Moderate",
        "water_reliability": 0.60
    },

    "Lakshmipuram": {
        "monsoon_onset_day": 157,
        "onset_std_days": 5,
        "dry_spell_probability": 0.15,
        "heavy_rain_probability": 0.25,
        "soil_type": "Clay Loamy",
        "drainage": "Moderate",
        "water_reliability": 0.75
    },

    "Chintalapally": {
        "monsoon_onset_day": 169,
        "onset_std_days": 11,
        "dry_spell_probability": 0.45,
        "heavy_rain_probability": 0.20,
        "soil_type": "Sandy",
        "drainage": "Good",
        "water_reliability": 0.35
    }
}


# Crop values below are illustrative demo assumptions.
# They should be replaced with verified agronomic data
# before making real-world recommendations.

CROP_PROFILES = {
    "Rice": {
        "duration_days": 130,
        "drought_sensitivity": 0.85,
        "waterlogging_sensitivity": 0.70,
        "seed_cost_per_acre": 1200,
        "normal_revenue_per_acre": 55000,
        "irrigation_cost_per_acre": 4500,
        "critical_stages": [20, 45, 75, 100]
    },

    "Cotton": {
        "duration_days": 160,
        "drought_sensitivity": 0.70,
        "waterlogging_sensitivity": 0.80,
        "seed_cost_per_acre": 1800,
        "normal_revenue_per_acre": 65000,
        "irrigation_cost_per_acre": 3500,
        "critical_stages": [30, 60, 90, 120]
    },

    "Maize": {
        "duration_days": 110,
        "drought_sensitivity": 0.80,
        "waterlogging_sensitivity": 0.65,
        "seed_cost_per_acre": 1000,
        "normal_revenue_per_acre": 42000,
        "irrigation_cost_per_acre": 3000,
        "critical_stages": [20, 45, 65, 85]
    },

    "Groundnut": {
        "duration_days": 105,
        "drought_sensitivity": 0.75,
        "waterlogging_sensitivity": 0.90,
        "seed_cost_per_acre": 2500,
        "normal_revenue_per_acre": 38000,
        "irrigation_cost_per_acre": 2500,
        "critical_stages": [25, 50, 75, 90]
    },

    "Red gram": {
        "duration_days": 150,
        "drought_sensitivity": 0.60,
        "waterlogging_sensitivity": 0.85,
        "seed_cost_per_acre": 900,
        "normal_revenue_per_acre": 45000,
        "irrigation_cost_per_acre": 2000,
        "critical_stages": [30, 60, 100, 130]
    }
}


_CROP_LOOKUP = {
    name.lower(): name for name in CROP_PROFILES
}


def normalize_crop_name(crop: str) -> str:
    """Resolve a crop name case-insensitively to its canonical profile key."""
    if not isinstance(crop, str) or not crop.strip():
        raise ValueError(
            "Please provide a valid crop name. "
            f"Available crops: {', '.join(CROP_PROFILES.keys())}"
        )

    canonical = _CROP_LOOKUP.get(crop.strip().lower())
    if canonical is None:
        raise ValueError(
            f"Unsupported crop: {crop}. "
            f"Available crops: {', '.join(CROP_PROFILES.keys())}"
        )

    return canonical