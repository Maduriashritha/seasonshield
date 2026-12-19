"""
SeasonShield P2 ML Inference, SHAP Explainability & Hybrid Intelligence Service.

Designed for strict graceful degradation:
- Works seamlessly in the Python 3.12 ML environment (.venv-ml).
- Never crashes FastAPI startup in the preserved Python 3.14.7 runtime (.venv)
  where ML libraries (joblib, scikit-learn, xgboost, shap) are intentionally absent.
- Preserves explicit provenance labels separating observations, forecasts,
  heuristic simulations, and ML probabilistic predictions.
"""

from functools import lru_cache
import json
import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from models.profiles import CROP_PROFILES, normalize_crop_name
from services.crop_stage_analysis import analyze_crop_stage_risk
from services.dry_spell_analysis import detect_dry_spells
from services.historical_weather import (
    fetch_nasa_power_history,
    fetch_open_meteo_forecast,
    fetch_open_meteo_history,
)
from services.risk_engine import run_risk_analysis
from services.weather_data import _find_nearest_grid_cell, get_weather_data, validate_coordinates

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent
MODEL_DIR = BASE_DIR / "models" / "ml"
ML_DATA_DIR = BASE_DIR / "data" / "ml"
P3_DATA_DIR = BASE_DIR / "data" / "ml_p3"
REPORT_PATH = MODEL_DIR / "training_report.json"

SUPPORTED_TARGETS = ("dry_spell_14d", "excess_rain_14d")

# Per-process thread-safe cache for initialized SHAP TreeExplainer instances keyed by (target, version)
_TREE_EXPLAINER_LOCK = threading.Lock()
_TREE_EXPLAINER_CACHE: dict[tuple[str, str], object] = {}


def _clear_ml_caches():
    _load_model_bundle.cache_clear()
    load_training_report.cache_clear()
    _load_nasa_snapshot.cache_clear()
    _load_et0_snapshot.cache_clear()
    with _TREE_EXPLAINER_LOCK:
        _TREE_EXPLAINER_CACHE.clear()


@lru_cache(maxsize=1)
def _load_nasa_snapshot() -> pd.DataFrame | None:
    snap_path = ML_DATA_DIR / "nasa_power_telangana_12districts_2010_2025.csv"
    if not snap_path.exists():
        return None
    return pd.read_csv(snap_path)


@lru_cache(maxsize=1)
def _load_et0_snapshot() -> pd.DataFrame | None:
    om_p3_path = P3_DATA_DIR / "open_meteo_et0_2010_2025_p3.csv"
    om_path = om_p3_path if om_p3_path.exists() else (ML_DATA_DIR / "open_meteo_telangana_12districts_2016_2025.csv")
    if not om_path.exists():
        return None
    return pd.read_csv(om_path)


def _try_import_ml():
    try:
        import joblib
        import shap
        return joblib, shap, None
    except ImportError as exc:
        return None, None, f"ML runtime library unavailable ({exc.name}). Use .venv-ml (Python 3.12) for ML inference."


@lru_cache(maxsize=1)
def load_training_report() -> dict | None:
    if not REPORT_PATH.exists():
        return None
    try:
        with REPORT_PATH.open("r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception as exc:
        logger.warning("Failed to read ML training report: %s", exc)
        return None


@lru_cache(maxsize=4)
def _load_model_bundle(target: str):
    joblib, shap_mod, err = _try_import_ml()
    if err:
        return None, err
    if target not in SUPPORTED_TARGETS:
        raise ValueError(f"Unsupported ML target: {target}. Choose from: {', '.join(SUPPORTED_TARGETS)}")

    model_path = MODEL_DIR / f"{target}_model.joblib"
    if not model_path.exists():
        return None, f"Trained model artifact not found: {model_path.name}"

    try:
        bundle = joblib.load(model_path)
        return (bundle, shap_mod), None
    except Exception as exc:
        logger.warning("Failed to load model %s: %s", model_path.name, exc)
        return None, f"Failed to load model artifact {model_path.name}: {type(exc).__name__}"


def get_ml_status() -> dict:
    """Return non-sensitive metadata and availability for all P2 ML models."""
    _, _, import_err = _try_import_ml()
    report = load_training_report()
    models = {}
    for target in SUPPORTED_TARGETS:
        path = MODEL_DIR / f"{target}_model.joblib"
        target_report = (report or {}).get("targets", {}).get(target, {})
        models[target] = {
            "artifact_present": path.exists(),
            "runtime_available": import_err is None and path.exists(),
            "promoted_version": target_report.get("promoted_version") or (report or {}).get("model_version"),
            "selected_model": target_report.get("selected_model"),
            "calibrated": target_report.get("calibrated"),
            "calibration_method": target_report.get("calibration_method"),
            "beats_rule_baseline_pr_auc": target_report.get("beats_rule_baseline_pr_auc"),
            "risk_bands_oof_quantile": target_report.get("risk_bands_oof_quantile"),
            "test_metrics": (
                target_report.get("p3_promoted_test_2024_2025")
                or target_report.get("models", {})
                .get(target_report.get("selected_model", ""), {})
                .get("test")
            ),
            "spatial_groupkfold_4fold": target_report.get("spatial_groupkfold_4fold"),
        }

    return {
        "ml_runtime_available": import_err is None,
        "runtime_note": import_err or "ML runtime ready (scikit-learn/xgboost/lightgbm/shap loaded).",
        "model_version": (report or {}).get("model_version"),
        "active_target_versions": {
            t: models[t]["promoted_version"] for t in SUPPORTED_TARGETS
        },
        "trained_at_utc": (report or {}).get("trained_at_utc"),
        "feature_count": (report or {}).get("feature_count"),
        "models": models,
    }


def _nearest_soil_row(lat: float, lon: float) -> pd.DataFrame | None:
    """Active production models use 0 SoilGrids features; kept as None to avoid redundant sparse CSV reads."""
    return None


def _validate_as_of_date(as_of_date: str | None):
    today_utc = datetime.now(timezone.utc).date()
    if as_of_date is None:
        return today_utc - timedelta(days=5), False
    end_dt = datetime.strptime(as_of_date, "%Y-%m-%d").date()
    if end_dt > today_utc:
        raise ValueError(
            f"as_of_date ({as_of_date}) cannot be in the future (latest allowed: {today_utc.isoformat()})."
        )
    return end_dt, True


def _fetch_trailing_weather_features(
    lat: float,
    lon: float,
    as_of_date: str | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame | None, str, str]:
    """
    Retrieve the trailing ~45-day weather window needed to compute causal features
    at `as_of_date` (default: 5 days ago to ensure NASA POWER latency coverage, or
    reference CSV fallback when offline). Never silently substitutes unrelated dates.
    """
    end_dt, explicit_date = _validate_as_of_date(as_of_date)
    start_dt = end_dt - timedelta(days=45)
    s_str, e_str = start_dt.isoformat(), end_dt.isoformat()

    # 1. Try live/cached NASA POWER
    try:
        np_res = fetch_nasa_power_history(lat, lon, s_str, e_str, use_cache=True)
        recs = np_res.get("records", [])
        if len(recs) >= 30:
            nasa_df = pd.DataFrame([
                {
                    "district": "QUERY_POINT",
                    "zone": "Query",
                    "latitude": round(lat, 4),
                    "longitude": round(lon, 4),
                    "date": r["date"],
                    "nasa_precip_mm": r["precipitation_mm"],
                    "nasa_tmax_c": r["temp_max_c"],
                    "nasa_tmin_c": r["temp_min_c"],
                    "nasa_rh2m_pct": r["relative_humidity_pct"],
                    "nasa_solar_mj_m2": r["solar_radiation_mj_m2"],
                }
                for r in recs
            ])
            om_df = None
            try:
                om_res = fetch_open_meteo_history(lat, lon, s_str, e_str, use_cache=True)
                om_df = pd.DataFrame([
                    {"district": "QUERY_POINT", "date": r["date"], "om_et0_mm": r.get("et0_mm")}
                    for r in om_res.get("records", [])
                ])
            except Exception:
                om_df = None
            return nasa_df, om_df, "HISTORICAL_NASA_POWER", str(nasa_df["date"].max())
    except Exception as exc:
        logger.info("Live NASA POWER feature fetch unavailable, falling back to local snapshot: %s", exc)

    # 2. Local multi-year NASA POWER snapshot fallback (cached in memory; nearest district)
    snap = _load_nasa_snapshot()
    if snap is None or snap.empty:
        raise FileNotFoundError("Neither live NASA POWER nor local ML weather snapshot is available.")

    dists_df = snap[["district", "latitude", "longitude"]].drop_duplicates()
    d2 = (dists_df["latitude"] - lat) ** 2 + (dists_df["longitude"] - lon) ** 2
    nearest_district = str(dists_df.loc[d2.idxmin(), "district"])

    sub = snap[snap["district"] == nearest_district].sort_values("date")
    if explicit_date:
        sub = sub[sub["date"] <= as_of_date]
        if len(sub) < 30:
            min_dt = str(snap["date"].min())
            max_dt = str(snap["date"].max())
            raise ValueError(
                f"Insufficient local weather history on or before as_of_date={as_of_date} "
                f"(snapshot coverage: {min_dt} to {max_dt}; at least 30 prior days required)."
            )
    sub = sub.tail(45).copy()
    sub["district"] = "QUERY_POINT"
    sub["latitude"] = round(lat, 4)
    sub["longitude"] = round(lon, 4)

    om_df = None
    om_all = _load_et0_snapshot()
    if om_all is not None and not om_all.empty:
        om_sub = om_all[(om_all["district"] == nearest_district) & (om_all["date"].isin(sub["date"]))].copy()
        if not om_sub.empty:
            om_sub["district"] = "QUERY_POINT"
            om_df = om_sub[["district", "date", "om_et0_mm"]]

    return sub, om_df, f"LOCAL_NASA_SNAPSHOT ({nearest_district})", str(sub["date"].max())


def _apply_bundle_calibration(bundle: dict, raw_prob: float) -> tuple[float, str]:
    """Apply optional OOF-fitted calibrator stored as pure sklearn primitives."""
    method = bundle.get("calibration_method")
    calibrator = bundle.get("calibrator")
    if method == "platt_sigmoid" and calibrator is not None:
        p_clip = float(np.clip(raw_prob, 1e-6, 1.0 - 1e-6))
        z = np.array([[np.log(p_clip / (1.0 - p_clip))]], dtype=float)
        return float(calibrator.predict_proba(z)[0, 1]), "platt_sigmoid"
    return raw_prob, ("calibrator_builtin" if bundle.get("calibrated") else "none")


def _classify_risk_band(prob: float, threshold: float, bundle: dict) -> str:
    """Use OOF-quantile risk bands when provided (P3), else P2 threshold heuristic."""
    bands = bundle.get("risk_bands_oof_quantile")
    if isinstance(bands, dict) and "low_upper" in bands and "moderate_upper" in bands:
        if prob >= float(bands["moderate_upper"]):
            return "HIGH"
        if prob >= float(bands["low_upper"]):
            return "MODERATE"
        return "LOW"
    if prob >= max(0.65, threshold + 0.15):
        return "HIGH"
    if prob >= threshold:
        return "MODERATE"
    return "LOW"


def _sigmoid(x: float) -> float:
    return float(1.0 / (1.0 + np.exp(-np.clip(x, -60.0, 60.0))))


def _explain_single_prediction(
    shap_mod,
    base_pipe,
    X_row: pd.DataFrame,
    feature_cols: list[str],
    raw_prob: float,
    *,
    target: str = "",
    version: str = "",
    top_k: int = 5,
) -> dict:
    """
    Use the mathematically appropriate cached explainer per model type:
    - Linear models (LogisticRegression): exact analytical log-odds attribution
      matching shap.LinearExplainer(..., masker=zeros) with ~0 reconstruction error.
    - Tree models (LightGBM/XGBoost/RF/ExtraTrees): cached shap.TreeExplainer.
    """
    try:
        inner = base_pipe.steps[-1][1]
        X_trans_arr = base_pipe[:-1].transform(X_row[feature_cols])
        est_name = type(inner).__name__

        # Case 1: Linear model (do NOT force TreeExplainer!)
        if est_name == "LogisticRegression":
            coefs = np.ravel(inner.coef_[0])
            base_val = float(np.ravel(inner.intercept_)[0])
            vals = np.ravel(X_trans_arr[0]) * coefs
            recon_prob = _sigmoid(base_val + float(np.sum(vals)))
            recon_err = abs(recon_prob - raw_prob)
            shap_unit = "log_odds"
            method = "LinearLogOddsExact"
        else:
            # Case 2: Tree-based model -> thread-safe cached TreeExplainer
            cache_key = (target, version)
            with _TREE_EXPLAINER_LOCK:
                explainer = _TREE_EXPLAINER_CACHE.get(cache_key)
                if explainer is None:
                    explainer = shap_mod.TreeExplainer(inner)
                    _TREE_EXPLAINER_CACHE[cache_key] = explainer
            X_trans = pd.DataFrame(X_trans_arr, columns=feature_cols)
            shap_vals = explainer.shap_values(X_trans)
            ev = explainer.expected_value
            base_val = float(np.ravel(ev)[-1]) if isinstance(ev, (list, np.ndarray)) else float(ev)
            if isinstance(shap_vals, list):
                vals = np.ravel(shap_vals[1])
            elif getattr(shap_vals, "ndim", 2) == 3:
                vals = np.ravel(shap_vals[0, :, 1])
            else:
                vals = np.ravel(shap_vals[0])
            shap_sum = base_val + float(np.sum(vals))
            if abs(shap_sum - raw_prob) < 0.02:
                shap_unit = "probability"
                recon_err = abs(shap_sum - raw_prob)
            else:
                shap_unit = "log_odds"
                recon_err = abs(_sigmoid(shap_sum) - raw_prob)
            method = "TreeExplainer"

        order = np.argsort(np.abs(vals))[::-1][:top_k]
        drivers = []
        for idx in order:
            feat = feature_cols[idx]
            raw_val = X_row.iloc[0][feat]
            shap_val = float(vals[idx])
            drivers.append({
                "feature": feat,
                "feature_value": round(float(raw_val), 3) if pd.notna(raw_val) else None,
                "shap_contribution": round(shap_val, 4),
                "shap_unit": shap_unit,
                "direction": "increases_risk" if shap_val >= 0 else "decreases_risk",
            })
        return {
            "drivers": drivers,
            "explainer_method": method,
            "shap_unit": shap_unit,
            "shap_base_value": round(base_val, 5),
            "shap_prob_reconstruction_err": round(float(recon_err), 8),
        }
    except Exception as exc:
        logger.warning("SHAP single-row explanation unavailable: %s", exc)
        return {
            "drivers": [],
            "explainer_method": "unavailable",
            "shap_unit": None,
            "shap_base_value": None,
            "shap_prob_reconstruction_err": None,
        }


def _prepare_point_features(lat: float, lon: float, as_of_date: str | None = None):
    nasa_df, om_df, input_source, effective_date = _fetch_trailing_weather_features(lat, lon, as_of_date)
    soil_df = _nearest_soil_row(lat, lon)
    from ml.features import build_feature_matrix

    feat_df, _ = build_feature_matrix(
        nasa_df, om_df, soil_df, include_targets=False, kharif_only=False
    )
    if feat_df.empty:
        raise ValueError("Insufficient valid trailing weather observations to compute ML features.")
    return feat_df.iloc[[-1]].copy(), input_source, effective_date


def predict_weather_risk(
    latitude: float,
    longitude: float,
    target: str = "dry_spell_14d",
    as_of_date: str | None = None,
    *,
    _precomputed_features: tuple | None = None,
) -> dict:
    """Predict 14-day forward weather risk probability + SHAP drivers."""
    lat, lon = validate_coordinates(latitude, longitude)
    # Enforce Telangana coverage guard consistently with all other risk endpoints
    _find_nearest_grid_cell(lat, lon)
    # Reject invalid or future as_of_date even before loading ML runtime
    _validate_as_of_date(as_of_date)

    loaded, err = _load_model_bundle(target)
    if err:
        return {
            "available": False,
            "target": target,
            "data_type": "ML_UNAVAILABLE",
            "reason": err,
        }

    bundle, shap_mod = loaded
    t0 = time.perf_counter()

    if _precomputed_features is not None:
        X_row, input_source, effective_date = _precomputed_features
        X_row = X_row.copy()
    else:
        X_row, input_source, effective_date = _prepare_point_features(lat, lon, as_of_date)
    feature_fetch_ms = round((time.perf_counter() - t0) * 1000, 2)

    feature_cols = bundle["feature_columns"]
    for col in feature_cols:
        if col not in X_row.columns:
            X_row[col] = np.nan

    t_pred = time.perf_counter()
    raw_prob = float(bundle["probability_model"].predict_proba(X_row[feature_cols])[0, 1])
    prob, cal_method = _apply_bundle_calibration(bundle, raw_prob)
    predict_ms = round((time.perf_counter() - t_pred) * 1000, 2)

    threshold = float(bundle["decision_threshold"])
    risk_flag = prob >= threshold

    t_expl = time.perf_counter()
    expl = _explain_single_prediction(
        shap_mod,
        bundle["shap_base_pipeline"],
        X_row,
        feature_cols,
        raw_prob,
        target=target,
        version=str(bundle.get("version", "")),
        top_k=5,
    )
    explain_ms = round((time.perf_counter() - t_expl) * 1000, 2)
    inference_ms = round((time.perf_counter() - t0) * 1000, 2)

    risk_band = _classify_risk_band(prob, threshold, bundle)
    eff_dt = datetime.strptime(effective_date, "%Y-%m-%d").date()
    staleness_days = max(0, (datetime.now(timezone.utc).date() - eff_dt).days)

    return {
        "available": True,
        "data_type": "ML_PROBABILISTIC_PREDICTION",
        "target": target,
        "forecast_horizon_days": 14,
        "effective_as_of_date": effective_date,
        "staleness_days": staleness_days,
        "input_data_source": input_source,
        "location": {"latitude": round(lat, 4), "longitude": round(lon, 4)},
        "model_version": bundle["version"],
        "selected_model_name": bundle["selected_model_name"],
        "calibrated": bundle["calibrated"],
        "calibration_method": cal_method,
        "raw_probability": round(raw_prob, 4),
        "probability": round(prob, 4),
        "decision_threshold": round(threshold, 3),
        "predicted_event": bool(risk_flag),
        "risk_band": risk_band,
        "risk_bands_oof_quantile": bundle.get("risk_bands_oof_quantile"),
        "explainer_method": expl["explainer_method"],
        "shap_unit": expl["shap_unit"],
        "shap_base_value": expl["shap_base_value"],
        "shap_prob_reconstruction_err": expl["shap_prob_reconstruction_err"],
        "shap_top_drivers": expl["drivers"],
        "inference_ms": inference_ms,
        "timing_breakdown_ms": {
            "feature_fetch_ms": feature_fetch_ms,
            "predict_ms": predict_ms,
            "explain_ms": explain_ms,
        },
        "disclaimer": (
            "ML probability estimates a 14-day forward weather event learned from "
            "2010-2025 NASA POWER multi-district data; it is NOT a guaranteed weather "
            "outcome or a supervised crop yield-loss forecast."
        ),
    }


def compute_hybrid_risk(
    latitude: float,
    longitude: float,
    crop: str,
    sowing_date: str,
    acreage: float = 1.0,
    as_of_date: str | None = None,
) -> dict:
    """
    Combine observed historical IMD data, Open-Meteo live forecast,
    existing heuristic simulation, and P2 ML risk predictions with SHAP drivers
    into clearly separated, non-overlapping sections.
    """
    lat, lon = validate_coordinates(latitude, longitude)
    crop = normalize_crop_name(crop)
    profile = CROP_PROFILES[crop]

    observed_weather = get_weather_data(lat, lon)
    observed_dry_spells = detect_dry_spells(lat, lon)
    stage_analysis = analyze_crop_stage_risk(lat, lon, crop, sowing_date)
    heuristic_sim = run_risk_analysis(lat, lon, crop, sowing_date, acreage)

    # Live short-range forecast (best-effort, never blocks response if offline)
    try:
        live_forecast = fetch_open_meteo_forecast(lat, lon, forecast_days=7, use_cache=True)
    except Exception as exc:
        logger.info("Live Open-Meteo forecast unavailable: %s", exc)
        live_forecast = {
            "data_type": "LIVE_FORECAST_UNAVAILABLE",
            "reason": "Open-Meteo forecast temporarily unavailable.",
        }

    # Validate as_of_date & build features once for both ML targets (avoids duplicate fetch/build)
    _validate_as_of_date(as_of_date)
    precomp = None
    _, _, ml_err = _try_import_ml()
    if ml_err is None:
        precomp = _prepare_point_features(lat, lon, as_of_date)

    # ML predictions for both dry-spell and excess-rain hazards
    ml_dry = predict_weather_risk(lat, lon, target="dry_spell_14d", as_of_date=as_of_date, _precomputed_features=precomp)
    ml_wet = predict_weather_risk(lat, lon, target="excess_rain_14d", as_of_date=as_of_date, _precomputed_features=precomp)

    # Transparent hybrid crop-stage stress index (NOT a yield-loss prediction!)
    synthesis = {
        "data_type": "HYBRID_SYNTHESIS_INDEX",
        "crop": crop,
        "drought_sensitivity_assumption": profile["drought_sensitivity"],
        "waterlogging_sensitivity_assumption": profile["waterlogging_sensitivity"],
    }
    if ml_dry.get("available") and ml_wet.get("available"):
        weighted_dry = ml_dry["probability"] * profile["drought_sensitivity"]
        weighted_wet = ml_wet["probability"] * profile["waterlogging_sensitivity"]
        combined_score = min(1.0, max(weighted_dry, weighted_wet) + 0.25 * min(weighted_dry, weighted_wet))
        synthesis.update({
            "dry_stress_index": round(weighted_dry, 4),
            "waterlogging_stress_index": round(weighted_wet, 4),
            "combined_weather_stress_index": round(combined_score, 4),
            "stress_band": "HIGH" if combined_score >= 0.55 else ("MODERATE" if combined_score >= 0.30 else "LOW"),
            "basis": (
                "Combines ML 14-day hazard probabilities with illustrative crop sensitivity "
                "weights from models/profiles.py. Not a validated yield-loss percentage."
            ),
        })
    else:
        synthesis.update({
            "combined_weather_stress_index": None,
            "stress_band": "ML_UNAVAILABLE",
            "basis": "ML predictions unavailable in current runtime; refer to observed and heuristic blocks.",
        })

    return {
        "project": "SeasonShield",
        "analysis_type": "HYBRID_AGRICULTURAL_RISK_INTELLIGENCE",
        "location": {"latitude": round(lat, 4), "longitude": round(lon, 4)},
        "crop": crop,
        "sowing_date": sowing_date,
        "acreage": acreage,
        "observed_historical": {
            "weather_summary": observed_weather,
            "dry_spell_analysis": observed_dry_spells,
            "crop_stage_overlap": stage_analysis,
        },
        "live_forecast": live_forecast,
        "heuristic_simulation": heuristic_sim,
        "ml_predictions": {
            "dry_spell_14d": ml_dry,
            "excess_rain_14d": ml_wet,
        },
        "hybrid_synthesis": synthesis,
    }
