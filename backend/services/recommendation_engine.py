import logging
import math

from models.profiles import CROP_PROFILES, normalize_crop_name
from services.alert_engine import generate_alerts
from services.crop_varieties import get_crop_varieties

logger = logging.getLogger(__name__)


VALID_WATER_SOURCES = [
    "borewell",
    "canal",
    "well",
    "rainwater harvesting",
    "farm pond",
    "other"
]


def generate_recommendations(
    latitude,
    longitude,
    crop,
    sowing_date,
    acreage=1,
    water_source="Borewell",
    alerts_result=None
):
    # 1. Validate and normalize crop
    crop = normalize_crop_name(crop)

    # 2. Validate acreage
    try:
        acreage = float(acreage)
    except (TypeError, ValueError):
        raise ValueError("Acreage must be a valid number.")

    if not math.isfinite(acreage):
        raise ValueError("Acreage must be a finite number.")

    if acreage <= 0:
        raise ValueError("Acreage must be greater than zero.")

    if acreage > 10000:
        raise ValueError("Acreage exceeds the supported limit of 10,000 acres.")

    # 3. Validate water source
    if not isinstance(water_source, str) or not water_source.strip():
        raise ValueError("Please provide a valid water source.")

    water_source = water_source.strip()
    water_source_key = water_source.lower()

    if water_source_key not in VALID_WATER_SOURCES:
        raise ValueError(
            "Unsupported water source. Choose from: "
            + ", ".join(VALID_WATER_SOURCES)
        )

    profile = CROP_PROFILES[crop]

    # 4. Reuse alerts if already generated
    if alerts_result is None:
        alerts_result = generate_alerts(
            latitude,
            longitude,
            crop,
            sowing_date
        )

    dry_spell_alerts = [
        alert for alert in alerts_result.get("alerts", [])
        if alert.get("risk_type") == "DRY_SPELL"
    ]

    recommendations = []

    if dry_spell_alerts:

        # Illustrative planning estimate, not an actual expense forecast
        illustrative_cost = round(
            profile["irrigation_cost_per_acre"] * acreage,
            2
        )

        highest_priority = (
            "HIGH"
            if any(
                alert.get("severity") == "HIGH"
                for alert in dry_spell_alerts
            )
            else "MODERATE"
        )

        affected_stages = sorted(set(
            alert["critical_crop_day"]
            for alert in dry_spell_alerts
            if "critical_crop_day" in alert
        ))

        historical_events = [
            alert["historical_event"]
            for alert in dry_spell_alerts
            if "historical_event" in alert
        ]

        if water_source_key in ["borewell", "canal", "well"]:
            action = (
                "Review irrigation availability around the crop stages "
                "that historically overlapped with dry spells. If a "
                "similar dry spell occurs in the future, consider "
                "supplemental irrigation based on soil moisture and "
                "available water."
            )
            cost = illustrative_cost
            cost_basis = (
                "Illustrative crop-profile assumption multiplied by "
                "acreage. Not a verified irrigation expense."
            )

        else:
            action = (
                "Review water storage and alternative water availability "
                "before historically vulnerable crop stages. If a "
                "similar dry spell occurs in the future, consider "
                "supplemental irrigation if feasible."
            )
            cost = None
            cost_basis = "Cost not estimated."

        recommendations.append({
            "risk": "HISTORICAL_DRY_SPELL_PATTERN",
            "priority": highest_priority,
            "action": action,
            "affected_crop_stages": affected_stages,
            "historical_events": historical_events,
            "illustrative_planning_cost_inr": cost,
            "cost_basis": cost_basis,
            "potential_benefit": (
                "Preparedness may help reduce water stress if similar "
                "dry conditions occur in the future."
            ),
            "downside": (
                "Actual water availability, pumping expenses and "
                "irrigation requirements may differ."
            ),
            "data_type": "HISTORICAL_PATTERN_BASED_RECOMMENDATION"
        })

    try:
        variety_info = get_crop_varieties(crop)
        recommended_varieties = [
            {
                "variety": v["variety"],
                "duration_days_min": v["duration_days_min"],
                "duration_days_max": v["duration_days_max"],
                "duration_confidence": v["duration_confidence"],
                "sowing_window": v["sowing_window"],
                "source_url": v["source_url"],
            }
            for v in variety_info["varieties"]
        ]
    except Exception as exc:
        logger.warning("Failed to load crop varieties for %r: %s", crop, exc)
        recommended_varieties = []

    return {
        "crop": crop,
        "sowing_date": sowing_date,
        "acreage": acreage,
        "water_source": water_source,
        "recommendation_count": len(recommendations),
        "recommendations": recommendations,
        "recommended_varieties": recommended_varieties,
        "limitations": [
            "Recommendations are based on historical rainfall patterns.",
            "Historical events do not predict future weather.",
            "Costs are illustrative planning assumptions, not verified expenses.",
            "Benefits are not guaranteed or experimentally validated.",
            "No live weather forecast is used."
        ]
    }


if __name__ == "__main__":
    import json

    result = generate_recommendations(
        latitude=17.7167,
        longitude=78.6500,
        crop="Rice",
        sowing_date="2027-06-16",
        acreage=2,
        water_source="Borewell"
    )

    print(json.dumps(result, indent=4))