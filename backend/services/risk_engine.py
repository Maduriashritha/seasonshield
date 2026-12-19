import math
import random
from datetime import datetime

from models.profiles import CROP_PROFILES, normalize_crop_name
from services.weather_data import get_daily_rainfall


SIMULATION_RUNS = 500
DRY_DAY_THRESHOLD = 2.5
HEAVY_RAIN_THRESHOLD = 64.5
MAX_ACREAGE = 10000


def calculate_longest_dry_spell(rainfall_values):
    longest = 0
    current = 0

    for rainfall in rainfall_values:
        if rainfall < DRY_DAY_THRESHOLD:
            current += 1
            longest = max(longest, current)
        else:
            current = 0

    return longest


def run_risk_analysis(latitude, longitude, crop, sowing_date, acreage):

    crop = normalize_crop_name(crop)

    try:
        acreage = float(acreage)
    except (TypeError, ValueError):
        raise ValueError("Acreage must be a valid number.")

    if not math.isfinite(acreage):
        raise ValueError("Acreage must be a finite number.")

    if acreage <= 0:
        raise ValueError("Acreage must be greater than zero.")

    if acreage > MAX_ACREAGE:
        raise ValueError(f"Acreage exceeds the supported limit of {MAX_ACREAGE:,} acres.")

    # Validate sowing date format
    datetime.strptime(sowing_date, "%Y-%m-%d")

    daily_data = get_daily_rainfall(latitude, longitude)

    crop_profile = CROP_PROFILES[crop]
    crop_duration = crop_profile["duration_days"]

    observations = [
        {
            "date": datetime.strptime(item["date"], "%Y-%m-%d"),
            "rainfall": item["rainfall_mm"]
        }
        for item in daily_data
    ]

    # Prefer core Kharif (June–October) when crop duration fits inside it.
    kharif_observations = [
        item for item in observations
        if 6 <= item["date"].month <= 10
    ]

    if len(kharif_observations) >= crop_duration:
        season_observations = kharif_observations
        historical_period_used = "June–October 2025"
    else:
        # Longer-duration Kharif crops (e.g., Cotton: 160 days) extend into Nov–Dec.
        extended_observations = [
            item for item in observations
            if item["date"].month >= 6
        ]
        if len(extended_observations) >= crop_duration:
            season_observations = extended_observations
            historical_period_used = "June–December 2025 (extended for crop duration)"
        else:
            raise ValueError(
                f"Insufficient rainfall observations ({len(extended_observations)} days) "
                f"for {crop} duration ({crop_duration} days)."
            )

    available_window_count = len(season_observations) - crop_duration + 1

    # Thread-safe local RNG (avoids mutating global random state)
    rng = random.Random(42)

    dry_spell_events = 0
    heavy_rain_events = 0
    drought_events = 0
    simulated_losses = []

    for _ in range(SIMULATION_RUNS):

        start_index = rng.randint(
            0, available_window_count - 1
        )

        simulated_rainfall = [
            item["rainfall"]
            for item in season_observations[
                start_index:start_index + crop_duration
            ]
        ]

        longest_dry = calculate_longest_dry_spell(
            simulated_rainfall
        )

        heavy_days = sum(
            rainfall >= HEAVY_RAIN_THRESHOLD
            for rainfall in simulated_rainfall
        )

        if longest_dry >= 10:
            dry_spell_events += 1

        if heavy_days >= 2:
            heavy_rain_events += 1

        if longest_dry >= 15:
            drought_events += 1

        drought_sensitivity = crop_profile["drought_sensitivity"]
        waterlogging_sensitivity = crop_profile["waterlogging_sensitivity"]

        loss_percentage = min(
            60,
            longest_dry * 0.35 * drought_sensitivity
            + heavy_days * 2 * waterlogging_sensitivity
        )

        simulated_losses.append(loss_percentage)

    average_loss = sum(simulated_losses) / SIMULATION_RUNS

    normal_revenue = (
        crop_profile["normal_revenue_per_acre"] * acreage
    )

    expected_loss = normal_revenue * average_loss / 100

    return {
        "location": {
            "latitude": latitude,
            "longitude": longitude
        },
        "crop": crop,
        "sowing_date": sowing_date,
        "acreage": acreage,
        "data_source": "IMD 0.25 degree gridded rainfall",
        "data_type": "SINGLE_YEAR_HEURISTIC_SIMULATION",
        "simulation_runs": SIMULATION_RUNS,
        "available_window_count": available_window_count,
        "historical_period_used": historical_period_used,
        "risks": {
            "dry_spell_probability": round(
                dry_spell_events / SIMULATION_RUNS, 3
            ),
            "heavy_rain_probability": round(
                heavy_rain_events / SIMULATION_RUNS, 3
            ),
            "severe_drought_probability": round(
                drought_events / SIMULATION_RUNS, 3
            )
        },
        "financial_analysis": {
            "normal_expected_revenue": round(normal_revenue, 2),
            "expected_yield_loss_percentage": round(average_loss, 2),
            "expected_financial_loss": round(expected_loss, 2),
            "expected_revenue_after_loss": round(
                normal_revenue - expected_loss, 2
            )
        },
        "limitations": [
            "Uses only observed 2025 rainfall from a single year.",
            f"Draws {SIMULATION_RUNS} samples from {available_window_count} heavily overlapping calendar windows; results are NOT independent multi-year probabilities.",
            "sowing_date is validated but does not yet anchor a multi-year seasonal ensemble.",
            "Rainfall grid is approximately 25 km resolution.",
            "Crop sensitivity and revenue are illustrative assumptions.",
            "Results are heuristic simulations, not validated future probabilities."
        ]
    }


if __name__ == "__main__":

    import json

    result = run_risk_analysis(
        latitude=17.7167,
        longitude=78.6500,
        crop="Rice",
        sowing_date="2027-06-15",
        acreage=2
    )

    print(json.dumps(result, indent=4))