from datetime import datetime, timedelta

from models.profiles import CROP_PROFILES, normalize_crop_name
from services.dry_spell_analysis import detect_dry_spells


RISK_WINDOW_DAYS = 3
HISTORICAL_YEAR = 2025


def analyze_crop_stage_risk(
    latitude,
    longitude,
    crop,
    sowing_date
):

    crop = normalize_crop_name(crop)

    profile = CROP_PROFILES[crop]

    requested_date = datetime.strptime(
        sowing_date, "%Y-%m-%d"
    )

    try:
        historical_sowing = datetime(
            HISTORICAL_YEAR,
            requested_date.month,
            requested_date.day
        )
    except ValueError:
        raise ValueError(
            "The requested sowing date has no valid "
            "equivalent in the historical year."
        )

    dry_spell_data = detect_dry_spells(
        latitude, longitude
    )

    dry_spells = []

    for spell in dry_spell_data["dry_spells"]:
        dry_spells.append({
            "start": datetime.strptime(
                spell["start_date"], "%Y-%m-%d"
            ),
            "end": datetime.strptime(
                spell["end_date"], "%Y-%m-%d"
            ),
            "duration": spell["duration_days"]
        })

    observation_start = datetime(HISTORICAL_YEAR, 6, 1)
    observation_end = datetime(HISTORICAL_YEAR, 10, 31)

    stage_results = []

    for stage_day in profile["critical_stages"]:

        # Crop day is measured as Days After Sowing (DAS).
        # Sowing date is Day 0.
        stage_date = historical_sowing + timedelta(
            days=stage_day
        )

        window_start = (
            stage_date - timedelta(days=RISK_WINDOW_DAYS)
        )

        window_end = (
            stage_date + timedelta(days=RISK_WINDOW_DAYS)
        )

        # Do not interpret missing historical coverage as zero risk.
        if (
            window_start < observation_start
            or window_end > observation_end
        ):
            stage_results.append({
                "crop_day": stage_day,
                "historical_stage_date": stage_date.strftime(
                    "%Y-%m-%d"
                ),
                "dry_spell_overlap": None,
                "coverage_status": "OUTSIDE_OBSERVATION_PERIOD",
                "overlapping_events": []
            })
            continue

        overlapping_spells = []

        for spell in dry_spells:

            if (
                spell["start"] <= window_end
                and spell["end"] >= window_start
            ):

                # Calculate the actual overlap between
                # the dry spell and the crop-stage window.
                overlap_start = max(
                    spell["start"],
                    window_start
                )

                overlap_end = min(
                    spell["end"],
                    window_end
                )

                overlap_days = (
                    overlap_end - overlap_start
                ).days + 1

                overlapping_spells.append({
                    "start_date": spell["start"].strftime(
                        "%Y-%m-%d"
                    ),
                    "end_date": spell["end"].strftime(
                        "%Y-%m-%d"
                    ),
                    "duration_days": spell["duration"],
                    "overlap_days": overlap_days
                })

        stage_results.append({
            "crop_day": stage_day,
            "historical_stage_date": stage_date.strftime(
                "%Y-%m-%d"
            ),
            "dry_spell_overlap": (
                len(overlapping_spells) > 0
            ),
            "coverage_status": "AVAILABLE",
            "overlapping_events": overlapping_spells
        })

    exposed_stages = sum(
        result["dry_spell_overlap"] is True
        for result in stage_results
    )

    covered_stages = sum(
        result["coverage_status"] == "AVAILABLE"
        for result in stage_results
    )

    return {
        "crop": crop,
        "requested_sowing_date": sowing_date,
        "historical_analogue_sowing_date": (
            historical_sowing.strftime("%Y-%m-%d")
        ),
        "crop_day_convention": "DAYS_AFTER_SOWING_DAY_0",
        "risk_window_days": RISK_WINDOW_DAYS,
        "data_type": "HISTORICAL_OVERLAP_ANALYSIS",
        "observation_period": {
            "start": "2025-06-01",
            "end": "2025-10-31"
        },
        "critical_stages": stage_results,
        "exposed_critical_stages": exposed_stages,
        "covered_critical_stages": covered_stages,
        "total_critical_stages": len(stage_results),
        "interpretation": (
            "Historical dry spells overlapped with one or more "
            "critical crop-stage windows."
            if exposed_stages > 0
            else "No historical dry-spell overlap was found "
                 "in the covered critical-stage windows."
        )
    }


if __name__ == "__main__":

    import json

    result = analyze_crop_stage_risk(
        latitude=17.7167,
        longitude=78.6500,
        crop="Rice",
        sowing_date="2027-06-15"
    )

    print(json.dumps(result, indent=4))
