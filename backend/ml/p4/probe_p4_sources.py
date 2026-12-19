"""
Phase 3: Read-only live availability probe for P4 advanced meteorological
and climate-mode data sources. Saves probe results to backend/data/ml_p4/.
"""

import json
from datetime import datetime, timezone
from pathlib import Path
import httpx

REPO = Path(__file__).resolve().parents[3]
OUT_DIR = REPO / "backend" / "data" / "ml_p4"
OUT_DIR.mkdir(parents=True, exist_ok=True)


def main():
    results = {"probed_at_utc": datetime.now(timezone.utc).isoformat()}
    with httpx.Client(headers={"User-Agent": "SeasonShield-P4-Research/1.0"}, timeout=30.0) as client:
        # 1. Open-Meteo ERA5 daily atmospheric + soil moisture variables
        om_params = {
            "latitude": 17.385,
            "longitude": 78.4867,
            "start_date": "2010-07-01",
            "end_date": "2010-07-07",
            "daily": (
                "wind_speed_10m_max,wind_gusts_10m_max,wind_direction_10m_dominant,"
                "pressure_msl_mean,surface_pressure_mean,dew_point_2m_mean,"
                "soil_moisture_0_to_7cm_mean,soil_moisture_7_to_28cm_mean,"
                "vapour_pressure_deficit_max,relative_humidity_2m_mean"
            ),
            "timezone": "Asia/Kolkata",
        }
        try:
            r = client.get("https://archive-api.open-meteo.com/v1/archive", params=om_params)
            if r.status_code == 200:
                daily = r.json().get("daily", {})
                results["open_meteo_era5_extended"] = {
                    "status": 200,
                    "vars": {
                        k: {
                            "non_null": sum(1 for x in v if x is not None),
                            "sample": v[:3],
                            "unit": r.json().get("daily_units", {}).get(k),
                        }
                        for k, v in daily.items() if k != "time"
                    },
                }
            else:
                results["open_meteo_era5_extended"] = {"status": r.status_code, "error": r.text[:300]}
        except Exception as exc:
            results["open_meteo_era5_extended"] = {"error": str(exc)}

        # 2. NASA POWER extended (PS, WS10M, WD10M, T2MDEW, GWETTOP, GWETROOT)
        np_params = {
            "parameters": "PS,WS10M,WD10M,T2MDEW,GWETTOP,GWETROOT",
            "community": "AG",
            "longitude": 78.4867,
            "latitude": 17.385,
            "start": "20100701",
            "end": "20100707",
            "format": "JSON",
        }
        try:
            r = client.get("https://power.larc.nasa.gov/api/temporal/daily/point", params=np_params)
            if r.status_code == 200:
                p = r.json().get("properties", {}).get("parameter", {})
                results["nasa_power_extended"] = {
                    "status": 200,
                    "vars": {
                        k: {
                            "non_null": sum(1 for x in v.values() if x not in (None, -999, -999.0)),
                            "sample": list(v.items())[:3],
                        }
                        for k, v in p.items()
                    },
                }
            else:
                results["nasa_power_extended"] = {"status": r.status_code, "error": r.text[:300]}
        except Exception as exc:
            results["nasa_power_extended"] = {"error": str(exc)}

        # 3. NOAA PSL ENSO (ONI) & IOD (DMI) & MJO RMM availability
        for name, url in [
            ("noaa_oni_enso", "https://psl.noaa.gov/data/correlation/oni.data"),
            ("noaa_dmi_iod", "https://psl.noaa.gov/gcos_wgsp/Timeseries/Data/dmi.had.long.data"),
            ("bom_mjo_rmm", "https://www.bom.gov.au/clim_data/IDCKGEM000/rmm.74toRealtime.txt"),
        ]:
            try:
                r = client.get(url, follow_redirects=True)
                lines = [ln for ln in r.text.splitlines() if ln.strip()]
                results[name] = {
                    "status": r.status_code,
                    "n_lines": len(lines),
                    "head": lines[:4],
                    "tail": lines[-4:],
                }
            except Exception as exc:
                results[name] = {"error": str(exc)}

    out = OUT_DIR / "p4_source_probe_report.json"
    out.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
