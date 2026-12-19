"""
Leakage-free feature engineering and target construction for SeasonShield P2 ML.

Strict causality guarantee:
- Every feature for row (district, date=t) uses ONLY observations on or before t.
- Targets look strictly forward into [t+1, t+14] (14-day forecast horizon).
- No target encoding, no full-dataset scaling, no future rainfall/ET0 leakage.
"""

import numpy as np
import pandas as pd

DRY_DAY_THRESHOLD_MM = 2.5
HEAVY_RAIN_THRESHOLD_MM = 64.5
FORWARD_HORIZON_DAYS = 14
DRY_SPELL_TARGET_DAYS = 7
EXCESS_RAIN_14D_CUM_MM = 200.0

CORE_FEATURE_COLS = [
    # Rainfall lags & rolling memory (strictly past/current)
    "rain_1d",
    "rain_3d_sum",
    "rain_7d_sum",
    "rain_14d_sum",
    "rain_30d_sum",
    "rain_7d_std",
    "rain_14d_max",
    "rain_30d_wet_days",
    "rain_30d_heavy_days",
    "current_consecutive_dry_days",
    "days_since_rain_10mm",
    "rain_7d_minus_30d_avg",
    # Thermal, humidity & solar (NASA POWER)
    "tmax_1d",
    "tmax_7d_mean",
    "tmax_14d_max",
    "tmin_7d_mean",
    "diurnal_range_7d",
    "rh_1d",
    "rh_7d_mean",
    "rh_14d_trend",
    "solar_7d_mean",
    # Cyclical seasonality & geography
    "doy_sin",
    "doy_cos",
    "month",
    "latitude",
    "longitude",
]

ET0_FEATURE_COLS = [
    "et0_7d_sum",
    "water_balance_7d",
    "water_balance_14d",
    "water_balance_30d",
]

SOIL_FEATURE_COLS = [
    "soil_clay_0_5cm",
    "soil_sand_0_5cm",
    "soil_silt_0_5cm",
    "soil_phh2o_0_5cm",
    "soil_soc_0_5cm",
]


def _consecutive_dry_days(rain_arr: np.ndarray, threshold: float = DRY_DAY_THRESHOLD_MM) -> np.ndarray:
    """Count consecutive dry days ending at index t (inclusive). Nulls reset count."""
    out = np.zeros(len(rain_arr), dtype=np.float64)
    streak = 0
    for i, v in enumerate(rain_arr):
        if np.isnan(v):
            streak = 0
            out[i] = np.nan
        elif v < threshold:
            streak += 1
            out[i] = streak
        else:
            streak = 0
            out[i] = 0.0
    return out


def _days_since_threshold(rain_arr: np.ndarray, threshold: float = 10.0, cap: int = 60) -> np.ndarray:
    out = np.full(len(rain_arr), np.nan, dtype=np.float64)
    days = cap
    seen_any = False
    for i, v in enumerate(rain_arr):
        if np.isnan(v):
            continue
        seen_any = True
        if v >= threshold:
            days = 0
        else:
            days = min(days + 1, cap)
        out[i] = days
    if not seen_any:
        return out
    return out


def _forward_dry_spell_target(
    rain_arr: np.ndarray,
    horizon: int = FORWARD_HORIZON_DAYS,
    min_spell: int = DRY_SPELL_TARGET_DAYS,
    threshold: float = DRY_DAY_THRESHOLD_MM,
) -> np.ndarray:
    """1 if [t+1, t+horizon] contains >= min_spell consecutive dry days (< threshold)."""
    n = len(rain_arr)
    target = np.full(n, np.nan, dtype=np.float64)
    for i in range(n - horizon):
        window = rain_arr[i + 1 : i + 1 + horizon]
        if np.isnan(window).any():
            continue
        streak = 0
        found = 0.0
        for v in window:
            if v < threshold:
                streak += 1
                if streak >= min_spell:
                    found = 1.0
                    break
            else:
                streak = 0
        target[i] = found
    return target


def _forward_excess_rain_target(
    rain_arr: np.ndarray,
    horizon: int = FORWARD_HORIZON_DAYS,
    heavy_mm: float = HEAVY_RAIN_THRESHOLD_MM,
    cum_mm: float = EXCESS_RAIN_14D_CUM_MM,
) -> np.ndarray:
    """1 if [t+1, t+horizon] has a heavy-rain day (>=64.5mm) OR cumulative rain >=200mm."""
    n = len(rain_arr)
    target = np.full(n, np.nan, dtype=np.float64)
    for i in range(n - horizon):
        window = rain_arr[i + 1 : i + 1 + horizon]
        if np.isnan(window).any():
            continue
        if (window >= heavy_mm).any() or window.sum() >= cum_mm:
            target[i] = 1.0
        else:
            target[i] = 0.0
    return target


def build_feature_matrix(
    nasa_df: pd.DataFrame,
    open_meteo_df: pd.DataFrame | None = None,
    soil_df: pd.DataFrame | None = None,
    *,
    include_targets: bool = True,
    kharif_only: bool = True,
) -> tuple[pd.DataFrame, list[str]]:
    """
    Build a leakage-free daily feature matrix (and optional 14-day forward targets).
    Returns (df, feature_column_names).
    """
    df = nasa_df.copy()
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values(["district", "date"]).reset_index(drop=True)

    feature_cols = list(CORE_FEATURE_COLS)

    has_et0 = False
    if open_meteo_df is not None and not open_meteo_df.empty:
        om = open_meteo_df[["district", "date", "om_et0_mm"]].copy()
        om["date"] = pd.to_datetime(om["date"])
        df = df.merge(om, on=["district", "date"], how="left")
        has_et0 = df["om_et0_mm"].notna().any()
        if has_et0:
            feature_cols.extend(ET0_FEATURE_COLS)

    has_soil = False
    if soil_df is not None and not soil_df.empty:
        available_soil = [
            c for c in SOIL_FEATURE_COLS
            if c in soil_df.columns and soil_df[c].notna().mean() >= 0.80
        ]
        if available_soil:
            df = df.merge(soil_df[["district"] + available_soil], on="district", how="left")
            feature_cols.extend(available_soil)
            has_soil = True

    parts = []
    for _, grp in df.groupby("district", sort=False):
        g = grp.sort_values("date").copy()
        rain = g["nasa_precip_mm"]
        tmax = g["nasa_tmax_c"]
        tmin = g["nasa_tmin_c"]
        rh = g["nasa_rh2m_pct"]
        solar = g["nasa_solar_mj_m2"]

        g["rain_1d"] = rain
        g["rain_3d_sum"] = rain.rolling(3, min_periods=3).sum()
        g["rain_7d_sum"] = rain.rolling(7, min_periods=7).sum()
        g["rain_14d_sum"] = rain.rolling(14, min_periods=14).sum()
        g["rain_30d_sum"] = rain.rolling(30, min_periods=30).sum()
        g["rain_7d_std"] = rain.rolling(7, min_periods=7).std()
        g["rain_14d_max"] = rain.rolling(14, min_periods=14).max()
        g["rain_30d_wet_days"] = (rain >= DRY_DAY_THRESHOLD_MM).astype(float).rolling(30, min_periods=30).sum()
        g["rain_30d_heavy_days"] = (rain >= HEAVY_RAIN_THRESHOLD_MM).astype(float).rolling(30, min_periods=30).sum()
        g["current_consecutive_dry_days"] = _consecutive_dry_days(rain.to_numpy(dtype=np.float64))
        g["days_since_rain_10mm"] = _days_since_threshold(rain.to_numpy(dtype=np.float64), threshold=10.0)
        g["rain_7d_minus_30d_avg"] = (g["rain_7d_sum"] / 7.0) - (g["rain_30d_sum"] / 30.0)

        g["tmax_1d"] = tmax
        g["tmax_7d_mean"] = tmax.rolling(7, min_periods=7).mean()
        g["tmax_14d_max"] = tmax.rolling(14, min_periods=14).max()
        g["tmin_7d_mean"] = tmin.rolling(7, min_periods=7).mean()
        g["diurnal_range_7d"] = g["tmax_7d_mean"] - g["tmin_7d_mean"]
        g["rh_1d"] = rh
        g["rh_7d_mean"] = rh.rolling(7, min_periods=7).mean()
        g["rh_14d_trend"] = g["rh_7d_mean"] - rh.rolling(14, min_periods=14).mean()
        g["solar_7d_mean"] = solar.rolling(7, min_periods=7).mean()

        if has_et0:
            et0 = g["om_et0_mm"]
            g["et0_7d_sum"] = et0.rolling(7, min_periods=7).sum()
            g["water_balance_7d"] = g["rain_7d_sum"] - g["et0_7d_sum"]
            g["water_balance_14d"] = g["rain_14d_sum"] - et0.rolling(14, min_periods=14).sum()
            g["water_balance_30d"] = g["rain_30d_sum"] - et0.rolling(30, min_periods=30).sum()

        doy = g["date"].dt.day_of_year
        g["doy_sin"] = np.sin(2.0 * np.pi * doy / 365.25)
        g["doy_cos"] = np.cos(2.0 * np.pi * doy / 365.25)
        g["month"] = g["date"].dt.month
        g["year"] = g["date"].dt.year

        if include_targets:
            rain_np = rain.to_numpy(dtype=np.float64)
            g["target_dry_spell_14d"] = _forward_dry_spell_target(rain_np)
            g["target_excess_rain_14d"] = _forward_excess_rain_target(rain_np)

        parts.append(g)

    out = pd.concat(parts, ignore_index=True)

    # Filter prediction dates to Kharif core (Jun 1 - Oct 15 so 14-day horizon stays in Kharif)
    if kharif_only:
        m = out["date"].dt.month
        d = out["date"].dt.day
        mask = ((m >= 6) & (m <= 9)) | ((m == 10) & (d <= 15))
        out = out[mask].copy()

    # Require core lag features present (drops first 29 warm-up days per district)
    out = out.dropna(subset=CORE_FEATURE_COLS)

    if include_targets:
        out = out.dropna(subset=["target_dry_spell_14d", "target_excess_rain_14d"])
        out["target_dry_spell_14d"] = out["target_dry_spell_14d"].astype(int)
        out["target_excess_rain_14d"] = out["target_excess_rain_14d"].astype(int)

    out = out.reset_index(drop=True)
    return out, feature_cols
