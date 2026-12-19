import pandas as pd

from services.weather_data import get_daily_rainfall


DRY_DAY_THRESHOLD = 2.5
MINIMUM_DRY_SPELL_DAYS = 5


def detect_dry_spells(latitude, longitude):

    data = get_daily_rainfall(latitude, longitude)

    df = pd.DataFrame(data)

    if df.empty:
        raise ValueError("No rainfall observations available.")

    df["date"] = pd.to_datetime(df["date"])
    df["rainfall_mm"] = pd.to_numeric(
        df["rainfall_mm"], errors="coerce"
    )

    df = df.dropna(
        subset=["date", "rainfall_mm"]
    )

    df = df[
        (df["date"].dt.month >= 6) &
        (df["date"].dt.month <= 10)
    ].copy()

    df = df.sort_values("date").reset_index(drop=True)

    dry_spells = []

    start_date = None
    dry_days = []
    previous_date = None

    def save_dry_spell(end_date):

        if (
            start_date is not None
            and len(dry_days) >= MINIMUM_DRY_SPELL_DAYS
        ):
            dry_spells.append({
                "start_date": start_date.strftime("%Y-%m-%d"),
                "end_date": end_date.strftime("%Y-%m-%d"),
                "duration_days": len(dry_days),
                "total_rainfall_mm": round(
                    sum(dry_days), 2
                )
            })

    for _, row in df.iterrows():

        current_date = row["date"]
        rainfall = row["rainfall_mm"]

        # Break the sequence if a calendar date is missing.
        if (
            previous_date is not None
            and (current_date - previous_date).days != 1
        ):
            save_dry_spell(previous_date)
            start_date = None
            dry_days = []

        if rainfall < DRY_DAY_THRESHOLD:

            if start_date is None:
                start_date = current_date

            dry_days.append(rainfall)

        else:

            save_dry_spell(previous_date)

            start_date = None
            dry_days = []

        previous_date = current_date

    # Save a dry spell that continues until the final observation.
    if previous_date is not None:
        save_dry_spell(previous_date)

    return {
        "data_type": "OBSERVED_2025",
        "location": {
            "latitude": latitude,
            "longitude": longitude
        },
        "dry_spell_count": len(dry_spells),
        "dry_spells": dry_spells
    }


if __name__ == "__main__":

    import json

    result = detect_dry_spells(
        17.3988408,
        78.5366218
    )

    print(json.dumps(result, indent=4))