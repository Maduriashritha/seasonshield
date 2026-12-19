import logging

from models.profiles import normalize_crop_name
from services.crop_stage_analysis import analyze_crop_stage_risk
from services.gemini_service import explain_farming_risks_batch

logger = logging.getLogger(__name__)

HIGH_OVERLAP_THRESHOLD = 5


def generate_alerts(latitude, longitude, crop, sowing_date):

    crop = normalize_crop_name(crop)

    analysis = analyze_crop_stage_risk(
        latitude,
        longitude,
        crop,
        sowing_date
    )

    alerts = []

    for stage in analysis["critical_stages"]:

        if stage["dry_spell_overlap"] is not True:
            continue

        for event in stage["overlapping_events"]:

            overlap_days = event["overlap_days"]

            # Severity is based on actual overlap,
            # not the total duration of the dry spell.
            if overlap_days >= HIGH_OVERLAP_THRESHOLD:
                severity = "HIGH"
            else:
                severity = "MODERATE"

            message = (
                f"A historical dry spell overlapped with "
                f"crop day {stage['crop_day']} for "
                f"{overlap_days} day(s). "
                f"The complete dry spell lasted "
                f"{event['duration_days']} days."
            )

            alert = {
                "severity": severity,
                "risk_type": "DRY_SPELL",
                "crop": crop,
                "critical_crop_day": stage["crop_day"],
                "historical_event": event,
                "message": message,
                "severity_basis": (
                    "Actual overlap days with the crop-stage "
                    "risk window. Prototype thresholds; "
                    "not independently agronomically validated."
                ),
                "data_type": "OBSERVED_HISTORICAL_EVENT"
            }

            alerts.append(alert)

    # Batch all alert explanations into a single cached/retried Gemini call
    if alerts:
        explanations = explain_farming_risks_batch(alerts)
        for alert, explanation in zip(alerts, explanations):
            alert["ai_explanation"] = explanation

    return {
        "crop": crop,
        "sowing_date": sowing_date,
        "alert_count": len(alerts),
        "historical_event_count": len(alerts),
        "exposed_critical_stages": analysis[
            "exposed_critical_stages"
        ],
        "covered_critical_stages": analysis[
            "covered_critical_stages"
        ],
        "total_critical_stages": analysis[
            "total_critical_stages"
        ],
        "crop_day_convention": analysis[
            "crop_day_convention"
        ],
        "observation_period": analysis[
            "observation_period"
        ],
        "critical_stages": analysis["critical_stages"],
        "alerts": alerts
    }


if __name__ == "__main__":

    import json

    result = generate_alerts(
        latitude=17.7167,
        longitude=78.6500,
        crop="Rice",
        sowing_date="2027-06-15"
    )

    print(json.dumps(result, indent=4))
