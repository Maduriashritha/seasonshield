"""
Phase 1 & 2 read-only live API probes for SeasonShield P3.
Does NOT modify any existing P0/P1/P2 dataset or artifact.
Saves probe findings to backend/data/ml_p3/api_probe_report.json.
"""

import json
import math
from pathlib import Path
import httpx

REPO = Path(__file__).resolve().parents[3]
OUT_DIR = REPO / "backend" / "data" / "ml_p3"
OUT_DIR.mkdir(parents=True, exist_ok=True)

SOILGRIDS_URL = "https://rest.isric.org/soilgrids/v2.0/properties/query"
OPEN_METEO_ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"

DISTRICTS = [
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


def probe_soilgrids(client: httpx.Client) -> dict:
    # Probe HQ coords for 3 representative missing districts + RANGAREDDY (known non-null)
    targets = ["ADILABAD", "HYDERABAD", "KHAMMAM", "RANGAREDDY"]
    hq_results = {}
    for d in DISTRICTS:
        if d["district"] not in targets:
            continue
        params = [
            ("lat", str(d["latitude"])),
            ("lon", str(d["longitude"])),
            ("property", "clay"),
            ("property", "sand"),
            ("property", "silt"),
            ("depth", "0-5cm"),
            ("value", "mean"),
        ]
        r = client.get(SOILGRIDS_URL, params=params, timeout=30.0)
        body = r.json() if r.status_code == 200 else {"text": r.text[:300]}
        vals = {}
        if r.status_code == 200:
            for layer in body.get("properties", {}).get("layers", []):
                vals[layer.get("name")] = layer["depths"][0]["values"].get("mean")
        hq_results[d["district"]] = {
            "status_code": r.status_code,
            "lat": d["latitude"],
            "lon": d["longitude"],
            "geometry_coords": body.get("geometry", {}).get("coordinates") if isinstance(body, dict) else None,
            "raw_values_0_5cm": vals,
            "is_all_null": all(v is None for v in vals.values()) if vals else True,
        }

    # Test offset ~10 km east/north for ADILABAD and KHAMMAM to confirm urban masking hypothesis
    offset_tests = {}
    for dname, lat, lon in [
        ("ADILABAD_offset_10km_S", 19.574, 78.532),
        ("KHAMMAM_offset_10km_W", 17.247, 80.057),
        ("HYDERABAD_rural_25km_SE", 17.200, 78.650),
    ]:
        params = [
            ("lat", str(lat)),
            ("lon", str(lon)),
            ("property", "clay"),
            ("property", "sand"),
            ("property", "silt"),
            ("depth", "0-5cm"),
            ("value", "mean"),
        ]
        r = client.get(SOILGRIDS_URL, params=params, timeout=30.0)
        vals = {}
        if r.status_code == 200:
            for layer in r.json().get("properties", {}).get("layers", []):
                vals[layer.get("name")] = layer["depths"][0]["values"].get("mean")
        offset_tests[dname] = {
            "status_code": r.status_code,
            "lat": lat,
            "lon": lon,
            "raw_values_0_5cm": vals,
            "has_data": any(v is not None for v in vals.values()),
        }

    return {"hq_probes": hq_results, "offset_probes": offset_tests}


def probe_open_meteo(client: httpx.Client) -> dict:
    # Probe 2010-01-01 to 2010-01-10 and overlap month 2016-06-01 to 2016-06-07 for ADILABAD
    out = {}
    for label, s, e in [
        ("early_2010", "2010-01-01", "2010-01-10"),
        ("drought_2015_jul", "2015-07-01", "2015-07-07"),
        ("overlap_2016_jun", "2016-06-01", "2016-06-07"),
    ]:
        params = {
            "latitude": 19.6641,
            "longitude": 78.5320,
            "start_date": s,
            "end_date": e,
            "daily": "precipitation_sum,temperature_2m_max,temperature_2m_min,et0_fao_evapotranspiration",
            "timezone": "Asia/Kolkata",
        }
        r = client.get(OPEN_METEO_ARCHIVE_URL, params=params, timeout=30.0)
        if r.status_code == 200:
            daily = r.json().get("daily", {})
            et0 = daily.get("et0_fao_evapotranspiration", [])
            out[label] = {
                "status_code": 200,
                "n_days": len(daily.get("time", [])),
                "et0_non_null": sum(1 for v in et0 if v is not None),
                "et0_sample": et0[:5],
                "daily_units": r.json().get("daily_units", {}),
            }
        else:
            out[label] = {"status_code": r.status_code, "error": r.text[:200]}
    return out


def main():
    with httpx.Client(headers={"User-Agent": "SeasonShield-P3-Research/1.0"}) as client:
        print("=== Probing ISRIC SoilGrids v2 ===")
        sg = probe_soilgrids(client)
        print(json.dumps(sg, indent=2))
        print("\n=== Probing Open-Meteo Archive 2010-2015 ET0 ===")
        om = probe_open_meteo(client)
        print(json.dumps(om, indent=2))

    report = {"soilgrids_probe": sg, "open_meteo_probe": om}
    out_path = OUT_DIR / "api_probe_report.json"
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\nSaved probe report to {out_path}")


if __name__ == "__main__":
    main()
