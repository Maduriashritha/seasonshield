"""
Resumable fetcher for remaining districts in open_meteo_era5_ext_12districts_2010_2023.csv
with polite rate-limit handling (skips already-fetched districts; backs off on HTTP 429).
"""

import json
import math
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pandas as pd

REPO = Path(__file__).resolve().parents[3]
P2_DATA_DIR = REPO / "backend" / "data" / "ml"
OUT_DIR = REPO / "backend" / "data" / "ml_p4"
OM_CSV = OUT_DIR / "open_meteo_era5_ext_12districts_2010_2023.csv"
MAN_PATH = OUT_DIR / "p4_acquisition_manifest.json"

START_DATE = "2010-01-01"
END_DATE = "2023-12-31"
OPEN_METEO_VARS = (
    "pressure_msl_mean,dew_point_2m_mean,wind_speed_10m_max,"
    "wind_gusts_10m_max,wind_direction_10m_dominant,"
    "soil_moisture_0_to_7cm_mean,soil_moisture_7_to_28cm_mean,"
    "vapour_pressure_deficit_max,relative_humidity_2m_mean"
)

def _cf(val, sabs=900.0):
    if val is None: return None
    try: x = float(val)
    except (TypeError, ValueError): return None
    if not math.isfinite(x) or abs(x) >= sabs: return None
    return round(x, 4)

def main():
    nasa_df = pd.read_csv(P2_DATA_DIR / "nasa_power_telangana_12districts_2010_2025.csv")
    districts = nasa_df[["district", "latitude", "longitude"]].drop_duplicates().sort_values("district").to_dict("records")

    existing_df = pd.read_csv(OM_CSV) if OM_CSV.exists() else pd.DataFrame()
    done = set(existing_df["district"].unique()) if not existing_df.empty else set()
    print(f"Already fetched ({len(done)}/12): {sorted(done)}")

    missing = [d for d in districts if d["district"] not in done]
    new_rows = []
    errors = []

    with httpx.Client(headers={"User-Agent": "SeasonShield-P4-Research/1.0"}, timeout=60.0) as client:
        for d in missing:
            params = {
                "latitude": d["latitude"],
                "longitude": d["longitude"],
                "start_date": START_DATE,
                "end_date": END_DATE,
                "daily": OPEN_METEO_VARS,
                "timezone": "Asia/Kolkata",
            }
            ok = False
            for attempt in range(4):
                try:
                    r = client.get("https://archive-api.open-meteo.com/v1/archive", params=params)
                    if r.status_code == 429:
                        wait = 30 * (attempt + 1)
                        print(f"  [{d['district']}] HTTP 429, sleeping {wait}s (attempt {attempt+1}/4)...")
                        time.sleep(wait)
                        continue
                    r.raise_for_status()
                    daily = r.json().get("daily", {})
                    dates = daily.get("time", [])
                    for i, dt in enumerate(dates):
                        new_rows.append({
                            "district": d["district"],
                            "date": dt,
                            "om_pressure_msl_hpa": _cf(daily["pressure_msl_mean"][i], 2000.0),
                            "om_dewpoint_c": _cf(daily["dew_point_2m_mean"][i], 100.0),
                            "om_wind_max_kmh": _cf(daily["wind_speed_10m_max"][i], 300.0),
                            "om_wind_gust_kmh": _cf(daily["wind_gusts_10m_max"][i], 400.0),
                            "om_wind_dir_deg": _cf(daily["wind_direction_10m_dominant"][i], 400.0),
                            "om_sm_0_7cm": _cf(daily["soil_moisture_0_to_7cm_mean"][i], 2.0),
                            "om_sm_7_28cm": _cf(daily["soil_moisture_7_to_28cm_mean"][i], 2.0),
                            "om_vpd_max_kpa": _cf(daily["vapour_pressure_deficit_max"][i], 20.0),
                            "om_rh_mean_pct": _cf(daily["relative_humidity_2m_mean"][i], 105.0),
                        })
                    print(f"[{d['district']}] OK ({len(dates)} days)")
                    ok = True
                    # Save incrementally after every district!
                    comb = pd.concat([existing_df, pd.DataFrame(new_rows)], ignore_index=True)
                    comb = comb.drop_duplicates(subset=["district", "date"]).sort_values(["district", "date"]).reset_index(drop=True)
                    comb.to_csv(OM_CSV, index=False)
                    time.sleep(10.0)
                    break
                except Exception as exc:
                    print(f"  [{d['district']}] error attempt {attempt+1}: {exc}")
                    time.sleep(15.0)
            if not ok:
                errors.append({"district": d["district"], "error": "failed after 4 retries"})

    final_df = pd.read_csv(OM_CSV)
    man = json.loads(MAN_PATH.read_text(encoding="utf-8"))
    man["open_meteo_era5_ext"] = {
        "file": OM_CSV.name,
        "source": "Open-Meteo Historical Weather API (ERA5/ERA5-Land reanalysis)",
        "rows": int(len(final_df)),
        "districts": int(final_df["district"].nunique()),
        "date_min": str(final_df["date"].min()),
        "date_max": str(final_df["date"].max()),
        "nulls": {k: int(v) for k, v in final_df.isna().sum().items()},
    }
    man["errors"] = errors
    man["updated_at_utc"] = datetime.now(timezone.utc).isoformat()
    MAN_PATH.write_text(json.dumps(man, indent=2), encoding="utf-8")
    print(f"\nCOMPLETE: {final_df['district'].nunique()}/12 districts, {len(final_df)} rows, errors={len(errors)}")

if __name__ == "__main__":
    main()
