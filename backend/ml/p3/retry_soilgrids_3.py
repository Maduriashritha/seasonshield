"""Targeted polite retry (with exact HTTP status logging) for the 3 rural districts that followed Hyderabad's 12-request burst."""

import json
import time
from datetime import datetime, timezone
from pathlib import Path
import httpx
import pandas as pd

REPO = Path(__file__).resolve().parents[3]
OUT_DIR = REPO / "backend" / "data" / "ml_p3"
CSV_PATH = OUT_DIR / "soilgrids_recovered_12districts.csv"
REP_PATH = OUT_DIR / "soilgrids_recovery_report.json"

SOILGRIDS_URL = "https://rest.isric.org/soilgrids/v2.0/properties/query"
SCALES = {"clay": 10.0, "sand": 10.0, "silt": 10.0, "phh2o": 10.0, "soc": 10.0, "bdod": 100.0}

RETRY_TARGETS = [
    ("NALGONDA", "South Telangana", 17.0575, 79.2684, "Chervugattu", "NARKETPALLE", 17.18560, 79.22125, 15.10),
    ("MAHABUBNAGAR", "South Telangana", 16.7488, 78.0035, "Yenmanagandla", "NAWABPET", 16.88534, 78.03235, 15.49),
    ("JOGULAMBA GADWAL", "South Telangana", 16.2333, 77.8000, "Thimmapur", "GADWAL", 16.15847, 77.91352, 14.70),
]

def validate(rec):
    flags = []
    c, sa, si = rec.get("soil_clay_0_5cm"), rec.get("soil_sand_0_5cm"), rec.get("soil_silt_0_5cm")
    if None in (c, sa, si):
        flags.append("missing_texture_0_5cm")
    elif not (95.0 <= c + sa + si <= 105.0):
        flags.append(f"texture_sum:{c+sa+si:.1f}")
    if rec.get("soil_phh2o_0_5cm") is None or not (4.0 <= rec["soil_phh2o_0_5cm"] <= 9.5):
        flags.append("ph_invalid")
    if rec.get("soil_bdod_0_5cm") is None or not (0.7 <= rec["soil_bdod_0_5cm"] <= 2.1):
        flags.append("bdod_invalid")
    if rec.get("soil_soc_0_5cm") is None or rec["soil_soc_0_5cm"] <= 0:
        flags.append("soc_invalid")
    return len(flags) == 0, flags

def main():
    df = pd.read_csv(CSV_PATH)
    rep = json.loads(REP_PATH.read_text(encoding="utf-8"))
    with httpx.Client(headers={"User-Agent": "SeasonShield-P3-Research/1.0"}) as client:
        for i, (dist, zone, hq_lat, hq_lon, vill, mandal, lat, lon, dist_km) in enumerate(RETRY_TARGETS):
            if i > 0:
                time.sleep(13.0)  # polite ISRIC rate limit spacing (<5 req/min)
            params = [
                ("lat", str(lat)), ("lon", str(lon)),
                ("property", "clay"), ("property", "sand"), ("property", "silt"),
                ("property", "phh2o"), ("property", "soc"), ("property", "bdod"),
                ("depth", "0-5cm"), ("depth", "5-15cm"), ("value", "mean"),
            ]
            r = client.get(SOILGRIDS_URL, params=params, timeout=30.0)
            print(f"[{dist}] {vill} ({lat},{lon}) -> HTTP {r.status_code}")
            if r.status_code != 200:
                print("  body:", r.text[:200])
                rep["audit"][dist]["retry_status"] = r.status_code
                continue
            layers = r.json().get("properties", {}).get("layers", [])
            vals = {}
            for layer in layers:
                nm = layer.get("name")
                sc = SCALES.get(nm, 1.0)
                for dep in layer.get("depths", []):
                    lbl = dep.get("label", "").replace("-", "_")
                    v = dep.get("values", {}).get("mean")
                    vals[f"soil_{nm}_{lbl}"] = round(float(v) / sc, 3) if v is not None else None
            print("  vals:", vals)
            if vals.get("soil_clay_0_5cm") is not None:
                ok, flags = validate(vals)
                idx = df.index[df["district"] == dist][0]
                df.loc[idx, "latitude"] = lat
                df.loc[idx, "longitude"] = lon
                df.loc[idx, "sampled_village"] = vill
                df.loc[idx, "sampled_mandal"] = mandal
                df.loc[idx, "vill_cat"] = "RURAL"
                df.loc[idx, "dist_from_hq_km"] = dist_km
                df.loc[idx, "sampling_status"] = "RECOVERED_SHP_RURAL_RETRY" if ok else "QUESTIONABLE"
                df.loc[idx, "validation_flags"] = ";".join(flags)
                for k, v in vals.items():
                    df.loc[idx, k] = v
                rep["audit"][dist]["status"] = "RECOVERED_SHP_RURAL_RETRY" if ok else "QUESTIONABLE"
                rep["audit"][dist]["valid"] = ok
                rep["audit"][dist]["flags"] = flags
                rep["audit"][dist]["retry_village"] = vill
                rep["audit"][dist]["retry_note"] = "Recovered on polite 13s-spaced retry; prior 12 attempts followed Hyderabad burst (likely ISRIC rate limit / throttle)."
            else:
                rep["audit"][dist]["retry_status"] = 200
                rep["audit"][dist]["retry_note"] = "Confirmed HTTP 200 null even after 13s spacing."

    df.to_csv(CSV_PATH, index=False)
    rec_n = int(df["soil_clay_0_5cm"].notna().sum())
    rep["recovered_districts"] = rec_n
    rep["unrecovered_districts"] = 12 - rec_n
    rep["updated_at_utc"] = datetime.now(timezone.utc).isoformat()
    REP_PATH.write_text(json.dumps(rep, indent=2), encoding="utf-8")
    print(f"\nUpdated! Total recovered: {rec_n}/12")

if __name__ == "__main__":
    main()
