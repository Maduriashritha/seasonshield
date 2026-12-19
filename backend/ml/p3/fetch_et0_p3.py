"""
Phase 2: Non-destructive Open-Meteo ERA5 ET0 backfill (2010-2015) and
scientific comparison against NASA POWER Hargreaves-Samani ET0 estimation.

Guarantees:
- Original backend/data/ml/open_meteo_telangana_12districts_2016_2025.csv is NOT modified.
- Verifies exact unit/value consistency against existing 2016-2025 file via Jan 2016 overlap.
- Preserves explicit `et0_source` provenance column separating existing P2 ERA5,
  newly fetched P3 ERA5 (2010-2015), and separate `hargreaves_et0_mm` reference column.
"""

import json
import math
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[3]
P2_DATA_DIR = REPO / "backend" / "data" / "ml"
OUT_DIR = REPO / "backend" / "data" / "ml_p3"
OUT_DIR.mkdir(parents=True, exist_ok=True)

OPEN_METEO_ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"


def hargreaves_samani_et0(tmax_c: np.ndarray, tmin_c: np.ndarray, lat_deg: np.ndarray, doy: np.ndarray) -> np.ndarray:
    """
    FAO-56 Equation 52 Hargreaves-Samani reference ET0 (mm/day):
      ET0 = 0.0023 * (Tmean + 17.8) * sqrt(max(Tmax - Tmin, 0)) * Ra_mm
    where Ra is extraterrestrial radiation converted to equivalent evaporation (mm/day).
    """
    tmean = 0.5 * (tmax_c + tmin_c)
    trange = np.maximum(tmax_c - tmin_c, 0.0)
    lat_rad = np.radians(lat_deg)
    dr = 1.0 + 0.033 * np.cos(2.0 * np.pi * doy / 365.0)
    delta = 0.409 * np.sin(2.0 * np.pi * doy / 365.0 - 1.39)
    ws_arg = np.clip(-np.tan(lat_rad) * np.tan(delta), -1.0, 1.0)
    ws = np.arccos(ws_arg)
    gsc = 0.0820  # MJ m^-2 min^-1
    ra_mj = (24.0 * 60.0 / np.pi) * gsc * dr * (
        ws * np.sin(lat_rad) * np.sin(delta) + np.cos(lat_rad) * np.cos(delta) * np.sin(ws)
    )
    ra_mm = 0.408 * np.maximum(ra_mj, 0.0)
    return 0.0023 * (tmean + 17.8) * np.sqrt(trange) * ra_mm


def main():
    nasa_df = pd.read_csv(P2_DATA_DIR / "nasa_power_telangana_12districts_2010_2025.csv")
    om_p2 = pd.read_csv(P2_DATA_DIR / "open_meteo_telangana_12districts_2016_2025.csv")

    districts = (
        nasa_df[["district", "latitude", "longitude"]]
        .drop_duplicates()
        .sort_values("district")
        .to_dict(orient="records")
    )

    fetched_rows = []
    errors = []
    with httpx.Client(headers={"User-Agent": "SeasonShield-P3-Research/1.0"}) as client:
        for d in districts:
            params = {
                "latitude": d["latitude"],
                "longitude": d["longitude"],
                "start_date": "2010-01-01",
                "end_date": "2016-01-31",  # Jan 2016 overlap verifies exact consistency with P2
                "daily": "et0_fao_evapotranspiration",
                "timezone": "Asia/Kolkata",
            }
            try:
                r = client.get(OPEN_METEO_ARCHIVE_URL, params=params, timeout=45.0)
                r.raise_for_status()
                daily = r.json().get("daily", {})
                dates = daily.get("time", [])
                et0s = daily.get("et0_fao_evapotranspiration", [])
                for i, dt in enumerate(dates):
                    val = et0s[i] if i < len(et0s) else None
                    fetched_rows.append({
                        "district": d["district"],
                        "date": dt,
                        "om_et0_mm_fetch": round(float(val), 3) if val is not None and math.isfinite(float(val)) else None,
                    })
                print(f"[Open-Meteo 2010-2016.01] {d['district']}: {len(dates)} days OK")
                time.sleep(0.35)
            except Exception as exc:
                print(f"[Open-Meteo 2010-2016.01] {d['district']} FAILED: {exc}")
                errors.append({"district": d["district"], "error": str(exc)})

    fetch_df = pd.DataFrame(fetched_rows)
    if fetch_df.empty:
        raise RuntimeError("No ET0 data fetched from Open-Meteo.")

    # Verify Jan 2016 overlap against existing P2 Open-Meteo file
    ov = fetch_df[fetch_df["date"] >= "2016-01-01"].merge(
        om_p2[["district", "date", "om_et0_mm"]],
        on=["district", "date"],
        how="inner",
    )
    ov_diff = (ov["om_et0_mm_fetch"] - ov["om_et0_mm"]).abs()
    overlap_check = {
        "overlap_rows": int(len(ov)),
        "max_abs_diff_mm": round(float(ov_diff.max()), 5) if not ov.empty else None,
        "mean_abs_diff_mm": round(float(ov_diff.mean()), 5) if not ov.empty else None,
        "exact_match_within_0_01": bool((ov_diff <= 0.01).all()) if not ov.empty else False,
    }
    print("\nJan 2016 Overlap Verification:", json.dumps(overlap_check, indent=2))

    # Build combined 2010-2025 ET0 dataset strictly keeping P2 values for 2016-2025
    early = fetch_df[fetch_df["date"] < "2016-01-01"].rename(columns={"om_et0_mm_fetch": "om_et0_mm"}).copy()
    early["et0_source"] = "open_meteo_era5_p3_fetch"

    late = om_p2[["district", "date", "om_et0_mm"]].copy()
    late["et0_source"] = "open_meteo_era5_p2_existing"

    merged = pd.concat([early, late], ignore_index=True)
    merged = merged.drop_duplicates(subset=["district", "date"], keep="last").sort_values(["district", "date"]).reset_index(drop=True)

    # Compute NASA POWER Hargreaves-Samani ET0 strictly as a separate comparison column
    dt_idx = pd.to_datetime(nasa_df["date"])
    nasa_hs = nasa_df[["district", "date", "latitude", "nasa_tmax_c", "nasa_tmin_c"]].copy()
    nasa_hs["hargreaves_et0_mm"] = np.round(
        hargreaves_samani_et0(
            nasa_hs["nasa_tmax_c"].to_numpy(dtype=np.float64),
            nasa_hs["nasa_tmin_c"].to_numpy(dtype=np.float64),
            nasa_hs["latitude"].to_numpy(dtype=np.float64),
            dt_idx.dt.day_of_year.to_numpy(dtype=np.float64),
        ),
        3,
    )

    out_df = merged.merge(nasa_hs[["district", "date", "hargreaves_et0_mm"]], on=["district", "date"], how="left")
    out_csv = OUT_DIR / "open_meteo_et0_2010_2025_p3.csv"
    out_df.to_csv(out_csv, index=False)

    # Compare Open-Meteo ERA5 ET0 vs NASA Hargreaves-Samani ET0 overall & Kharif
    comp = {}
    dt_m = pd.to_datetime(out_df["date"])
    for lbl, mask in [
        ("all_2010_2025", pd.Series(True, index=out_df.index)),
        ("early_2010_2015", dt_m.dt.year <= 2015),
        ("late_2016_2025", dt_m.dt.year >= 2016),
        ("kharif_jun_oct15_2010_2025", ((dt_m.dt.month >= 6) & (dt_m.dt.month <= 9)) | ((dt_m.dt.month == 10) & (dt_m.dt.day <= 15))),
    ]:
        s = out_df[mask].dropna(subset=["om_et0_mm", "hargreaves_et0_mm"])
        diff = s["hargreaves_et0_mm"] - s["om_et0_mm"]
        rmse = float(np.sqrt(np.mean(diff ** 2)))
        mae = float(np.mean(np.abs(diff)))
        bias = float(np.mean(diff))
        corr = float(s["om_et0_mm"].corr(s["hargreaves_et0_mm"]))
        ss_res = float(np.sum(diff ** 2))
        ss_tot = float(np.sum((s["om_et0_mm"] - s["om_et0_mm"].mean()) ** 2))
        r2 = float(1.0 - ss_res / ss_tot) if ss_tot > 0 else None
        comp[lbl] = {
            "n": int(len(s)),
            "om_mean_mm": round(float(s["om_et0_mm"].mean()), 3),
            "hs_mean_mm": round(float(s["hargreaves_et0_mm"].mean()), 3),
            "bias_hs_minus_om": round(bias, 3),
            "mae_mm": round(mae, 3),
            "rmse_mm": round(rmse, 3),
            "pearson_r": round(corr, 4),
            "r2": round(r2, 4) if r2 is not None else None,
        }

    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "output_file": out_csv.name,
        "rows": int(len(out_df)),
        "districts": int(out_df["district"].nunique()),
        "date_min": str(out_df["date"].min()),
        "date_max": str(out_df["date"].max()),
        "nulls": {k: int(v) for k, v in out_df.isna().sum().items()},
        "source_counts": {k: int(v) for k, v in out_df["et0_source"].value_counts().items()},
        "jan_2016_overlap_check": overlap_check,
        "era5_vs_hargreaves_comparison": comp,
        "errors": errors,
    }
    rep_path = OUT_DIR / "et0_provenance_report.json"
    rep_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("\nSaved ET0 provenance report:", rep_path)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
