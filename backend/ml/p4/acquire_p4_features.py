"""
Phase 3: Acquire genuine, free, keyless advanced meteorological and climate-mode
datasets strictly for 2010-01-01 to 2023-12-31 (2024-2025 excluded from P4!).

Sources:
1. Open-Meteo Historical Weather API (ERA5): pressure, dew point, wind speed/gusts/dir,
   ERA5-Land soil moisture (0-7cm, 7-28cm), VPD, and RH.
2. NOAA PSL Oceanic Nino Index (ONI, ERSST v6) - monthly, merged strictly lagged!
3. NOAA PSL Dipole Mode Index (DMI, IOD) - monthly, merged strictly lagged!
4. Australian Bureau of Meteorology (BoM) daily MJO RMM1/RMM2/phase/amplitude.

Outputs strictly to backend/data/ml_p4/. Never modifies P0-P3 datasets.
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
OUT_DIR.mkdir(parents=True, exist_ok=True)

START_DATE = "2010-01-01"
END_DATE = "2023-12-31"

OPEN_METEO_VARS = (
    "pressure_msl_mean,dew_point_2m_mean,wind_speed_10m_max,"
    "wind_gusts_10m_max,wind_direction_10m_dominant,"
    "soil_moisture_0_to_7cm_mean,soil_moisture_7_to_28cm_mean,"
    "vapour_pressure_deficit_max,relative_humidity_2m_mean"
)


def _clean_float(val, sentinel_abs=900.0):
    if val is None:
        return None
    try:
        x = float(val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(x) or abs(x) >= sentinel_abs:
        return None
    return round(x, 4)


def parse_psl_monthly(text: str, col_name: str, sentinel: float = -90.0) -> pd.DataFrame:
    rows = []
    for raw in text.splitlines():
        parts = raw.strip().split()
        if len(parts) != 13:
            continue
        try:
            year = int(parts[0])
        except ValueError:
            continue
        if not (2009 <= year <= 2023):
            continue
        for m_idx in range(1, 13):
            try:
                v = float(parts[m_idx])
            except ValueError:
                v = None
            if v is None or not math.isfinite(v) or v <= sentinel:
                v = None
            rows.append({"year": year, "month": m_idx, col_name: round(v, 4) if v is not None else None})
    return pd.DataFrame(rows).sort_values(["year", "month"]).reset_index(drop=True)


def parse_bom_mjo(text: str) -> pd.DataFrame:
    rows = []
    for raw in text.splitlines():
        parts = raw.strip().split()
        if len(parts) < 7:
            continue
        try:
            yr, mo, dy = int(parts[0]), int(parts[1]), int(parts[2])
        except ValueError:
            continue
        if not (2010 <= yr <= 2023):
            continue
        rmm1 = _clean_float(parts[3], sentinel_abs=900.0)
        rmm2 = _clean_float(parts[4], sentinel_abs=900.0)
        try:
            phase = int(float(parts[5]))
            if phase < 1 or phase > 8:
                phase = None
        except ValueError:
            phase = None
        amp = _clean_float(parts[6], sentinel_abs=900.0)
        rows.append({
            "date": f"{yr:04d}-{mo:02d}-{dy:02d}",
            "mjo_rmm1": rmm1,
            "mjo_rmm2": rmm2,
            "mjo_phase": phase,
            "mjo_amp": amp,
        })
    return pd.DataFrame(rows).drop_duplicates(subset=["date"]).sort_values("date").reset_index(drop=True)


def main():
    nasa_df = pd.read_csv(P2_DATA_DIR / "nasa_power_telangana_12districts_2010_2025.csv")
    districts = (
        nasa_df[["district", "latitude", "longitude"]]
        .drop_duplicates()
        .sort_values("district")
        .to_dict(orient="records")
    )

    om_rows = []
    errors = []
    with httpx.Client(headers={"User-Agent": "SeasonShield-P4-Research/1.0"}, timeout=60.0) as client:
        # 1. Open-Meteo ERA5 extended (12 districts, 2010-2023)
        for d in districts:
            params = {
                "latitude": d["latitude"],
                "longitude": d["longitude"],
                "start_date": START_DATE,
                "end_date": END_DATE,
                "daily": OPEN_METEO_VARS,
                "timezone": "Asia/Kolkata",
            }
            try:
                r = client.get("https://archive-api.open-meteo.com/v1/archive", params=params)
                r.raise_for_status()
                daily = r.json().get("daily", {})
                dates = daily.get("time", [])
                for i, dt in enumerate(dates):
                    om_rows.append({
                        "district": d["district"],
                        "date": dt,
                        "om_pressure_msl_hpa": _clean_float(daily["pressure_msl_mean"][i], 2000.0),
                        "om_dewpoint_c": _clean_float(daily["dew_point_2m_mean"][i], 100.0),
                        "om_wind_max_kmh": _clean_float(daily["wind_speed_10m_max"][i], 300.0),
                        "om_wind_gust_kmh": _clean_float(daily["wind_gusts_10m_max"][i], 400.0),
                        "om_wind_dir_deg": _clean_float(daily["wind_direction_10m_dominant"][i], 400.0),
                        "om_sm_0_7cm": _clean_float(daily["soil_moisture_0_to_7cm_mean"][i], 2.0),
                        "om_sm_7_28cm": _clean_float(daily["soil_moisture_7_to_28cm_mean"][i], 2.0),
                        "om_vpd_max_kpa": _clean_float(daily["vapour_pressure_deficit_max"][i], 20.0),
                        "om_rh_mean_pct": _clean_float(daily["relative_humidity_2m_mean"][i], 105.0),
                    })
                print(f"[Open-Meteo ERA5 ext] {d['district']}: {len(dates)} days OK")
                time.sleep(0.35)
            except Exception as exc:
                print(f"[Open-Meteo ERA5 ext] {d['district']} FAILED: {exc}")
                errors.append({"source": "open_meteo_ext", "district": d["district"], "error": str(exc)})

        # 2. NOAA ONI (ENSO)
        r_oni = client.get("https://psl.noaa.gov/data/correlation/oni.data", follow_redirects=True)
        r_oni.raise_for_status()
        oni_df = parse_psl_monthly(r_oni.text, "oni_enso", sentinel=-90.0)
        # Strictly causal lags: month t gets month t-1 and t-2 values (published with lag!)
        oni_df["oni_lag1m"] = oni_df["oni_enso"].shift(1)
        oni_df["oni_lag2m"] = oni_df["oni_enso"].shift(2)
        print(f"[NOAA ONI] {len(oni_df)} monthly rows (2009-2023)")

        # 3. NOAA DMI (IOD)
        r_dmi = client.get("https://psl.noaa.gov/gcos_wgsp/Timeseries/Data/dmi.had.long.data", follow_redirects=True)
        r_dmi.raise_for_status()
        dmi_df = parse_psl_monthly(r_dmi.text, "dmi_iod", sentinel=-90.0)
        dmi_df["dmi_lag1m"] = dmi_df["dmi_iod"].shift(1)
        dmi_df["dmi_lag2m"] = dmi_df["dmi_iod"].shift(2)
        print(f"[NOAA DMI] {len(dmi_df)} monthly rows (2009-2023)")

        # 4. BoM MJO daily RMM
        r_mjo = client.get("https://www.bom.gov.au/clim_data/IDCKGEM000/rmm.74toRealtime.txt", follow_redirects=True)
        r_mjo.raise_for_status()
        mjo_df = parse_bom_mjo(r_mjo.text)
        # Strictly lag MJO by 1 day (yesterday's completed RMM value known on day t)
        for c in ("mjo_rmm1", "mjo_rmm2", "mjo_phase", "mjo_amp"):
            mjo_df[f"{c}_lag1d"] = mjo_df[c].shift(1)
        print(f"[BoM MJO] {len(mjo_df)} daily rows (2010-2023)")

    om_df = pd.DataFrame(om_rows).drop_duplicates(subset=["district", "date"]).sort_values(["district", "date"]).reset_index(drop=True)
    om_csv = OUT_DIR / "open_meteo_era5_ext_12districts_2010_2023.csv"
    om_df.to_csv(om_csv, index=False)

    # Build unified daily climate-mode table (2010-2023, lagged columns ONLY for modeling!)
    clim = mjo_df[["date", "mjo_rmm1_lag1d", "mjo_rmm2_lag1d", "mjo_phase_lag1d", "mjo_amp_lag1d"]].copy()
    dt = pd.to_datetime(clim["date"])
    clim["year"] = dt.dt.year
    clim["month"] = dt.dt.month
    clim = clim.merge(oni_df[["year", "month", "oni_lag1m", "oni_lag2m"]], on=["year", "month"], how="left")
    clim = clim.merge(dmi_df[["year", "month", "dmi_lag1m", "dmi_lag2m"]], on=["year", "month"], how="left")
    clim = clim.drop(columns=["year", "month"]).sort_values("date").reset_index(drop=True)
    clim_csv = OUT_DIR / "climate_indices_daily_lagged_2010_2023.csv"
    clim.to_csv(clim_csv, index=False)

    manifest = {
        "acquired_at_utc": datetime.now(timezone.utc).isoformat(),
        "temporal_scope": f"{START_DATE} to {END_DATE} (2024-2025 intentionally excluded!)",
        "open_meteo_era5_ext": {
            "file": om_csv.name,
            "source": "Open-Meteo Historical Weather API (ERA5/ERA5-Land reanalysis)",
            "rows": int(len(om_df)),
            "districts": int(om_df["district"].nunique()),
            "date_min": str(om_df["date"].min()),
            "date_max": str(om_df["date"].max()),
            "nulls": {k: int(v) for k, v in om_df.isna().sum().items()},
        },
        "climate_indices": {
            "file": clim_csv.name,
            "sources": {
                "oni_enso": "NOAA PSL ERSSTv6 Oceanic Nino Index (lagged 1m & 2m to avoid publication/month-end leakage)",
                "dmi_iod": "NOAA PSL HadISST Dipole Mode Index (lagged 1m & 2m)",
                "mjo_rmm": "Australian BoM daily RMM1/RMM2/phase/amplitude (lagged 1d)",
            },
            "rows": int(len(clim)),
            "date_min": str(clim["date"].min()),
            "date_max": str(clim["date"].max()),
            "nulls": {k: int(v) for k, v in clim.isna().sum().items()},
            "known_method_caveat": (
                "BoM MJO RMM header notes: 1974-2013 removes both ENSO SST1 and 120d mean; "
                "2014-present removes 120d mean only (minor discontinuity at 2014-01-01)."
            ),
        },
        "errors": errors,
    }
    man_path = OUT_DIR / "p4_acquisition_manifest.json"
    man_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"\nSaved P4 manifest -> {man_path}")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
