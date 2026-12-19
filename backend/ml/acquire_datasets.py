"""
Acquire genuine free multi-year weather & soil datasets for SeasonShield P2 ML.

Sources:
1. NASA POWER Daily Point API (Community: AG), 2010-01-01 to 2025-12-31
   for 12 geographically diverse Telangana districts.
2. Open-Meteo Historical Weather API (ERA5 reanalysis + FAO-56 ET0),
   2016-01-01 to 2025-12-31 for the same 12 districts.
3. ISRIC SoilGrids v2 REST API (0-5cm and 5-15cm mean soil texture & pH/SOC).

All original datasets under backend/data/ and backend/data/processed/ remain untouched.
New datasets are written to backend/data/ml/.
"""

import json
import math
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pandas as pd

BASE_DIR = Path(__file__).resolve().parent.parent
ML_DATA_DIR = BASE_DIR / "data" / "ml"
ML_DATA_DIR.mkdir(parents=True, exist_ok=True)

NASA_POWER_URL = "https://power.larc.nasa.gov/api/temporal/daily/point"
OPEN_METEO_ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
SOILGRIDS_URL = "https://rest.isric.org/soilgrids/v2.0/properties/query"

START_YEAR_NASA = "20100101"
END_YEAR_NASA = "20251231"
START_DATE_OM = "2016-01-01"
END_DATE_OM = "2025-12-31"

NASA_SENTINELS = {-999.0, -999, -99.0, -99}

# 12 geographically diverse Telangana districts (headquarters coordinates, WGS84)
TELANGANA_DISTRICTS = [
    {"district": "ADILABAD", "zone": "North Telangana", "latitude": 19.6641, "longitude": 78.5320},
    {"district": "NIZAMABAD", "zone": "North Telangana", "latitude": 18.6725, "longitude": 78.0941},
    {"district": "KARIMNAGAR", "zone": "North Telangana", "latitude": 18.4386, "longitude": 79.1288},
    {"district": "WARANGAL", "zone": "Central Telangana", "latitude": 17.9689, "longitude": 79.5941},
    {"district": "KHAMMAM", "zone": "Central Telangana", "latitude": 17.2473, "longitude": 80.1514},
    {"district": "B. KOTHAGUDEM", "zone": "Central Telangana", "latitude": 17.5544, "longitude": 80.6197},
    {"district": "MEDAK", "zone": "Central Telangana", "latitude": 18.0460, "longitude": 78.2608},
    {"district": "HYDERABAD", "zone": "Central Telangana", "latitude": 17.3850, "longitude": 78.4867},
    {"district": "RANGAREDDY", "zone": "South Telangana", "latitude": 17.3400, "longitude": 78.2500},
    {"district": "NALGONDA", "zone": "South Telangana", "latitude": 17.0575, "longitude": 79.2684},
    {"district": "MAHABUBNAGAR", "zone": "South Telangana", "latitude": 16.7488, "longitude": 78.0035},
    {"district": "JOGULAMBA GADWAL", "zone": "South Telangana", "latitude": 16.2333, "longitude": 77.8000},
]


def _clean_num(val, min_v=None, max_v=None, sentinels=()):
    if val is None:
        return None
    try:
        x = float(val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(x) or x in sentinels:
        return None
    if min_v is not None and x < min_v:
        return None
    if max_v is not None and x > max_v:
        return None
    return round(x, 3)


def fetch_nasa_all() -> tuple[pd.DataFrame, dict]:
    out_csv = ML_DATA_DIR / "nasa_power_telangana_12districts_2010_2025.csv"
    rows = []
    errors = []
    for d in TELANGANA_DISTRICTS:
        params = {
            "parameters": "PRECTOTCORR,T2M_MAX,T2M_MIN,RH2M,ALLSKY_SFC_SW_DWN",
            "community": "AG",
            "longitude": d["longitude"],
            "latitude": d["latitude"],
            "start": START_YEAR_NASA,
            "end": END_YEAR_NASA,
            "format": "JSON",
        }
        try:
            r = httpx.get(NASA_POWER_URL, params=params, timeout=45.0)
            r.raise_for_status()
            p = r.json().get("properties", {}).get("parameter", {})
            precip = p.get("PRECTOTCORR", {})
            tmax = p.get("T2M_MAX", {})
            tmin = p.get("T2M_MIN", {})
            rh = p.get("RH2M", {})
            solar = p.get("ALLSKY_SFC_SW_DWN", {})
            for raw_dt in sorted(precip.keys()):
                iso_dt = f"{raw_dt[:4]}-{raw_dt[4:6]}-{raw_dt[6:8]}"
                rows.append({
                    "district": d["district"],
                    "zone": d["zone"],
                    "latitude": d["latitude"],
                    "longitude": d["longitude"],
                    "date": iso_dt,
                    "nasa_precip_mm": _clean_num(precip.get(raw_dt), 0.0, 1500.0, NASA_SENTINELS),
                    "nasa_tmax_c": _clean_num(tmax.get(raw_dt), -20.0, 60.0, NASA_SENTINELS),
                    "nasa_tmin_c": _clean_num(tmin.get(raw_dt), -30.0, 50.0, NASA_SENTINELS),
                    "nasa_rh2m_pct": _clean_num(rh.get(raw_dt), 0.0, 100.0, NASA_SENTINELS),
                    "nasa_solar_mj_m2": _clean_num(solar.get(raw_dt), 0.0, 50.0, NASA_SENTINELS),
                })
            print(f"[NASA POWER] {d['district']}: {len(precip)} days OK")
            time.sleep(0.25)
        except Exception as exc:
            print(f"[NASA POWER] {d['district']} FAILED: {exc}")
            errors.append({"district": d["district"], "error": str(exc)})

    df = pd.DataFrame(rows)
    dupes = int(df.duplicated(subset=["district", "date"]).sum()) if not df.empty else 0
    if dupes:
        df = df.drop_duplicates(subset=["district", "date"]).reset_index(drop=True)
    df = df.sort_values(["district", "date"]).reset_index(drop=True)
    df.to_csv(out_csv, index=False)

    meta = {
        "file": str(out_csv.name),
        "source": "NASA POWER Daily Point API (Community: AG)",
        "rows": int(len(df)),
        "districts": int(df["district"].nunique()) if not df.empty else 0,
        "date_min": str(df["date"].min()) if not df.empty else None,
        "date_max": str(df["date"].max()) if not df.empty else None,
        "duplicates_removed": dupes,
        "nulls": {k: int(v) for k, v in df.isna().sum().items()} if not df.empty else {},
        "errors": errors,
    }
    return df, meta


def fetch_open_meteo_all() -> tuple[pd.DataFrame, dict]:
    out_csv = ML_DATA_DIR / "open_meteo_telangana_12districts_2016_2025.csv"
    rows = []
    errors = []
    for d in TELANGANA_DISTRICTS:
        params = {
            "latitude": d["latitude"],
            "longitude": d["longitude"],
            "start_date": START_DATE_OM,
            "end_date": END_DATE_OM,
            "daily": "precipitation_sum,temperature_2m_max,temperature_2m_min,et0_fao_evapotranspiration",
            "timezone": "Asia/Kolkata",
        }
        try:
            r = httpx.get(OPEN_METEO_ARCHIVE_URL, params=params, timeout=45.0)
            r.raise_for_status()
            daily = r.json().get("daily", {})
            dates = daily.get("time", [])
            pr = daily.get("precipitation_sum", [])
            tx = daily.get("temperature_2m_max", [])
            tn = daily.get("temperature_2m_min", [])
            et = daily.get("et0_fao_evapotranspiration", [])
            for i, iso_dt in enumerate(dates):
                rows.append({
                    "district": d["district"],
                    "date": iso_dt,
                    "om_precip_mm": _clean_num(pr[i] if i < len(pr) else None, 0.0, 1500.0),
                    "om_tmax_c": _clean_num(tx[i] if i < len(tx) else None, -20.0, 60.0),
                    "om_tmin_c": _clean_num(tn[i] if i < len(tn) else None, -30.0, 50.0),
                    "om_et0_mm": _clean_num(et[i] if i < len(et) else None, 0.0, 30.0),
                })
            print(f"[Open-Meteo] {d['district']}: {len(dates)} days OK")
            time.sleep(0.35)
        except Exception as exc:
            print(f"[Open-Meteo] {d['district']} FAILED: {exc}")
            errors.append({"district": d["district"], "error": str(exc)})

    df = pd.DataFrame(rows)
    dupes = int(df.duplicated(subset=["district", "date"]).sum()) if not df.empty else 0
    if dupes:
        df = df.drop_duplicates(subset=["district", "date"]).reset_index(drop=True)
    df = df.sort_values(["district", "date"]).reset_index(drop=True)
    df.to_csv(out_csv, index=False)

    meta = {
        "file": str(out_csv.name),
        "source": "Open-Meteo Historical Weather API (ERA5/reanalysis)",
        "rows": int(len(df)),
        "districts": int(df["district"].nunique()) if not df.empty else 0,
        "date_min": str(df["date"].min()) if not df.empty else None,
        "date_max": str(df["date"].max()) if not df.empty else None,
        "duplicates_removed": dupes,
        "nulls": {k: int(v) for k, v in df.isna().sum().items()} if not df.empty else {},
        "errors": errors,
    }
    return df, meta


def fetch_soilgrids_all() -> tuple[pd.DataFrame, dict]:
    out_csv = ML_DATA_DIR / "soilgrids_telangana_12districts.csv"
    rows = []
    errors = []
    # ISRIC units conversion: clay/sand/silt g/kg -> % (/10); phh2o pH*10 -> pH (/10);
    # soc dg/kg -> g/kg (/10); bdod cg/cm3 -> g/cm3 (/100)
    scales = {"clay": 10.0, "sand": 10.0, "silt": 10.0, "phh2o": 10.0, "soc": 10.0, "bdod": 100.0}

    for d in TELANGANA_DISTRICTS:
        rec = {
            "district": d["district"],
            "zone": d["zone"],
            "latitude": d["latitude"],
            "longitude": d["longitude"],
        }
        try:
            params = [
                ("lat", str(d["latitude"])),
                ("lon", str(d["longitude"])),
                ("property", "clay"),
                ("property", "sand"),
                ("property", "silt"),
                ("property", "phh2o"),
                ("property", "soc"),
                ("property", "bdod"),
                ("depth", "0-5cm"),
                ("depth", "5-15cm"),
                ("value", "mean"),
            ]
            r = httpx.get(SOILGRIDS_URL, params=params, timeout=30.0)
            r.raise_for_status()
            layers = r.json().get("properties", {}).get("layers", [])
            for layer in layers:
                name = layer.get("name")
                scale = scales.get(name, 1.0)
                for depth_entry in layer.get("depths", []):
                    label = depth_entry.get("label", "").replace("-", "_")
                    mean_val = depth_entry.get("values", {}).get("mean")
                    rec[f"soil_{name}_{label}"] = (
                        round(float(mean_val) / scale, 3) if mean_val is not None else None
                    )
            print(f"[SoilGrids] {d['district']}: OK ({len(layers)} layers)")
            time.sleep(0.5)
        except Exception as exc:
            print(f"[SoilGrids] {d['district']} FAILED: {exc}")
            errors.append({"district": d["district"], "error": str(exc)})
        rows.append(rec)

    df = pd.DataFrame(rows)
    df.to_csv(out_csv, index=False)

    meta = {
        "file": str(out_csv.name),
        "source": "ISRIC SoilGrids v2 REST API (mean, 0-5cm & 5-15cm)",
        "rows": int(len(df)),
        "nulls": {k: int(v) for k, v in df.isna().sum().items()} if not df.empty else {},
        "errors": errors,
    }
    return df, meta


def main():
    print("=== SeasonShield P2 Free Data Acquisition ===")
    _, nasa_meta = fetch_nasa_all()
    _, om_meta = fetch_open_meteo_all()
    _, soil_meta = fetch_soilgrids_all()

    manifest = {
        "acquired_at_utc": datetime.now(timezone.utc).isoformat(),
        "nasa_power": nasa_meta,
        "open_meteo": om_meta,
        "soilgrids": soil_meta,
        "yield_data_status": (
            "No direct keyless REST/CSV endpoint available for post-2014 Telangana "
            "district-level Kharif yield ground truth from ICRISAT DLD or data.gov.in "
            "without portal login / API key. Supervised yield-loss modeling is therefore "
            "explicitly deferred; P2 ML targets verified multi-year weather-risk labels only."
        ),
    }
    manifest_path = ML_DATA_DIR / "acquisition_manifest.json"
    with manifest_path.open("w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)

    print("\nManifest saved to:", manifest_path)
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
