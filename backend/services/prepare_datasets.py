import pandas as pd
from pathlib import Path

# Folder locations
BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
OUTPUT_DIR = DATA_DIR / "processed"

OUTPUT_DIR.mkdir(exist_ok=True)

print("\n========== SEASONSHIELD DATA PROCESSING ==========\n")


# 1. DISTRICT-WISE RAINFALL
print("Processing district rainfall...")

district = pd.read_csv(
    DATA_DIR / "rainfall_districtwise_daily_imd.csv"
)

district["State"] = district["State"].astype(str).str.strip()

telangana_rain = district[
    district["State"].str.upper() == "TELANGANA"
].copy()

telangana_rain["Date"] = pd.to_datetime(
    telangana_rain["Date"], errors="coerce"
)

telangana_rain["Daily Actual"] = pd.to_numeric(
    telangana_rain["Daily Actual"], errors="coerce"
)

telangana_rain = telangana_rain.dropna(
    subset=["Date", "Daily Actual"]
)

telangana_rain.to_csv(
    OUTPUT_DIR / "telangana_district_rainfall.csv",
    index=False
)

print("Telangana rainfall records:", len(telangana_rain))
print("Districts:", telangana_rain["District"].nunique())


# 2. STATE-WISE RAINFALL
print("\nProcessing state rainfall...")

state = pd.read_csv(
    DATA_DIR / "rainfall_statewise_daily_imd.csv"
)

state["State"] = state["State"].astype(str).str.strip()

telangana_state = state[
    state["State"].str.upper().str.contains("TELANGANA")
].copy()

telangana_state.to_csv(
    OUTPUT_DIR / "telangana_state_rainfall.csv",
    index=False
)

print("State rainfall records:", len(telangana_state))


# 3. CROP VARIETIES
print("\nProcessing crop varieties...")

crops = pd.read_csv(
    DATA_DIR / "telangana_crop_varieties_cultivation.csv"
)

crops.to_csv(
    OUTPUT_DIR / "crop_varieties_clean.csv",
    index=False
)

print("Crop variety records:", len(crops))


# 4. MARKET PRICES
print("\nProcessing market prices...")

market = pd.read_csv(
    DATA_DIR / "9ef84268-d588-465a-a308-a864a43d0070.csv"
)

market["State"] = market["State"].astype(str).str.strip()

telangana_market = market[
    market["State"].str.upper() == "TELANGANA"
].copy()

telangana_market.to_csv(
    OUTPUT_DIR / "telangana_market_prices.csv",
    index=False
)

print("Telangana market records:", len(telangana_market))


# 5. WATER SCADA
print("\nProcessing water data...")

water = pd.read_csv(
    DATA_DIR / "water_level_and_dicharge_scada_hourly_telangana_2026.csv"
)

water = water[
    water["State"].astype(str).str.upper() == "TELANGANA"
].copy()

water.to_csv(
    OUTPUT_DIR / "telangana_water_data.csv",
    index=False
)

print("Water records:", len(water))


# 6. MANUAL RAINFALL
print("\nProcessing manual rainfall...")

manual = pd.read_csv(
    DATA_DIR / "rainfall_manual_daily_telangana-sw_ap_1991_2020.csv"
)

manual["Data Acquisition Time"] = pd.to_datetime(
    manual["Data Acquisition Time"],
    dayfirst=True,
    errors="coerce"
)

manual.to_csv(
    OUTPUT_DIR / "manual_rainfall_clean.csv",
    index=False
)

print("Manual rainfall records:", len(manual))


# 7. GRIDDed RAINFALL
print("\nProcessing gridded rainfall...")

grid = pd.read_csv(
    DATA_DIR / "RF25_ind2025_rfp25.csv"
)

telangana_grid = grid[
    (grid["LATITUDE"].between(15.5, 20.0)) &
    (grid["LONGITUDE"].between(77.0, 81.75))
].copy()

telangana_grid.to_csv(
    OUTPUT_DIR / "telangana_gridded_rainfall_2025.csv",
    index=False
)

print("Gridded rainfall records:", len(telangana_grid))


print("\n========== PROCESSING COMPLETE ==========")
print("Processed files saved in:", OUTPUT_DIR)