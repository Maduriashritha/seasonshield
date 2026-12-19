import pandas as pd

from services.weather_data import get_daily_rainfall

data = get_daily_rainfall(17.7167, 78.6500)

df = pd.DataFrame(data)

df["date"] = pd.to_datetime(df["date"])

df = df[
    (df["date"].dt.month >= 6) &
    (df["date"].dt.month <= 10)
].copy()

df["dry_day"] = df["rainfall_mm"] < 2.5

dry_spells = []

start_date = None
dry_days = []

for _, row in df.iterrows():

    if row["dry_day"]:

        if start_date is None:
            start_date = row["date"]

        dry_days.append(row["rainfall_mm"])

    else:

        if start_date is not None:

            if len(dry_days) >= 5:

                dry_spells.append({
                    "start": start_date.strftime("%Y-%m-%d"),
                    "end": (
                        row["date"] - pd.Timedelta(days=1)
                    ).strftime("%Y-%m-%d"),
                    "duration": len(dry_days),
                    "total_rainfall": round(sum(dry_days), 2)
                })

            start_date = None
            dry_days = []

if start_date is not None and len(dry_days) >= 5:

    dry_spells.append({
        "start": start_date.strftime("%Y-%m-%d"),
        "end": df.iloc[-1]["date"].strftime("%Y-%m-%d"),
        "duration": len(dry_days),
        "total_rainfall": round(sum(dry_days), 2)
    })

print("\nACTUAL DRY SPELL EVENTS — KHARIF 2025")

for spell in dry_spells:
    print(spell)

print("\nTotal dry spells:", len(dry_spells))