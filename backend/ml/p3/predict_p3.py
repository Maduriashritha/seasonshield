"""
SeasonShield P3 Prototype Inference & Standardized SHAP Helper.

Demonstrates P3 reliability upgrades WITHOUT modifying P2 production code
(backend/services/ml_service.py):
- Cached shap.TreeExplainer (avoids rebuilding explainer per request).
- Explicit standardized `shap_unit` ('log_odds' or 'probability') + `base_value`.
- OOF-quantile calibrated risk bands (`LOW`, `MODERATE`, `HIGH`) so `HIGH` is reachable.
- Calibrator application strictly fitted on 2016-2023 OOF predictions.
"""

from functools import lru_cache
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
from scipy.special import expit, logit

REPO = Path(__file__).resolve().parents[3]
P3_MODEL_DIR = REPO / "backend" / "models" / "ml_p3"


@lru_cache(maxsize=4)
def _load_p3_bundle_and_explainer(target: str):
    import shap

    path = P3_MODEL_DIR / f"{target}_p3_candidate.joblib"
    bundle = joblib.load(path)
    inner = bundle["pipeline"].steps[-1][1]
    explainer = None
    if type(inner).__name__ not in ("LogisticRegression", "DummyClassifier"):
        explainer = shap.TreeExplainer(inner)
    return bundle, explainer


def _apply_calibrator(method: str, cal_obj, p_raw: float) -> float:
    eps = 1e-6
    if method == "uncalibrated" or cal_obj is None:
        return p_raw
    if method == "platt_sigmoid":
        return float(cal_obj.predict_proba(logit(np.clip([p_raw], eps, 1 - eps)).reshape(-1, 1))[0, 1])
    if method == "isotonic":
        return float(np.clip(cal_obj.predict([p_raw])[0], 0.0, 1.0))
    if method == "temperature_scaling":
        return float(expit(logit(np.clip(p_raw, eps, 1 - eps)) / float(cal_obj)))
    return p_raw


def classify_p3_risk_band(prob: float, bands: dict) -> str:
    """Calibrated OOF-quantile risk bands (guarantees reachable LOW/MODERATE/HIGH)."""
    if prob >= bands["moderate_upper"]:
        return "HIGH"
    if prob >= bands["low_upper"]:
        return "MODERATE"
    return "LOW"


def predict_p3_row(target: str, X_row: pd.DataFrame, top_k: int = 5) -> dict:
    bundle, explainer = _load_p3_bundle_and_explainer(target)
    fcols = bundle["feature_columns"]
    pipe = bundle["pipeline"]
    raw_prob = float(pipe.predict_proba(X_row[fcols])[0, 1])
    cal_prob = _apply_calibrator(bundle["calibration_method"], bundle["calibrator"], raw_prob)
    band = classify_p3_risk_band(cal_prob, bundle["risk_bands_oof_quantile"])

    drivers = []
    base_value = None
    if explainer is not None:
        X_trans = pd.DataFrame(pipe[:-1].transform(X_row[fcols]), columns=fcols)
        vals = explainer.shap_values(X_trans)
        ev = explainer.expected_value
        base_value = float(np.ravel(ev)[-1]) if isinstance(ev, (list, np.ndarray)) else float(ev)
        if isinstance(vals, list):
            v = np.ravel(vals[1])
        elif getattr(vals, "ndim", 2) == 3:
            v = np.ravel(vals[0, :, 1])
        else:
            v = np.ravel(vals[0])
        order = np.argsort(np.abs(v))[::-1][:top_k]
        for idx in order:
            feat = fcols[idx]
            rv = X_row.iloc[0][feat]
            sv = float(v[idx])
            drivers.append({
                "feature": feat,
                "feature_value": round(float(rv), 3) if pd.notna(rv) else None,
                "shap_contribution": round(sv, 5),
                "shap_unit": bundle["shap_unit"],
                "direction": "increases_risk" if sv >= 0 else "decreases_risk",
            })

    return {
        "target": target,
        "model_version": bundle["version"],
        "selected_model_name": bundle["selected_model_name"],
        "calibration_method": bundle["calibration_method"],
        "raw_probability": round(raw_prob, 4),
        "calibrated_probability": round(cal_prob, 4),
        "risk_band": band,
        "risk_bands_oof_quantile": bundle["risk_bands_oof_quantile"],
        "shap_unit": bundle["shap_unit"],
        "shap_base_value": round(base_value, 5) if base_value is not None else None,
        "shap_top_drivers": drivers,
    }
