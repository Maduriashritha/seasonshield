import pandas as pd
from pathlib import Path

DATA_FILE = Path("data/processed/telangana_gridded_rainfall_2025.csv")

print("\n========== SEASONSHIELD DATASET INSPECTION ==========\n")

if not DATA_FILE.exists():
    print("ERROR: Dataset not found:", DATA_FILE)
    raise SystemExit(1)

df = pd.read_csv(DATA_FILE)

print("1. FILE INFORMATION")
print("File:", DATA_FILE)
print("Total records:", len(df))
print("Columns:", list(df.columns))

print("\n2. DATE COVERAGE")
df["DATE"] = pd.to_datetime(df["DATE"], errors="coerce")
print("Start date:", df["DATE"].min())
print("End date:", df["DATE"].max())
print("Unique dates:", df["DATE"].nunique())

print("\n3. MISSING VALUES")
print(df.isnull().sum())

print("\n4. DUPLICATE RECORDS")
print("Complete duplicate rows:", df.duplicated().sum())
print(
    "Duplicate grid-date records:",
    df.duplicated(subset=["DATE", "LATITUDE", "LONGITUDE"]).sum()
)

print("\n5. GEOGRAPHICAL COVERAGE")
print("Unique grid cells:", df[["LATITUDE", "LONGITUDE"]].drop_duplicates().shape[0])
print("Latitude range:", df["LATITUDE"].min(), "to", df["LATITUDE"].max())
print("Longitude range:", df["LONGITUDE"].min(), "to", df["LONGITUDE"].max())

print("\n6. RAINFALL STATISTICS")
print(df["RAINFALL_mm"].describe())

print("\n7. INVALID RAINFALL VALUES")
print("Negative values:", (df["RAINFALL_mm"] < 0).sum())
print("Infinite values:", (~df["RAINFALL_mm"].map(lambda x: pd.notna(x) and abs(x) != float("inf"))).sum())

print("\n========== INSPECTION COMPLETE ==========\n")
