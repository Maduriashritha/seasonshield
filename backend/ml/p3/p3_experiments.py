"""
SeasonShield P3 Non-Destructive ML Investigation & Experiment Suite.

Strict isolation guarantees:
- Reads P2 datasets read-only from backend/data/ml/ and new P3 datasets from backend/data/ml_p3/.
- Writes ALL experiment outputs, candidate models, and reports ONLY to backend/models/ml_p3/.
- NEVER overwrites backend/models/ml/ or backend/data/ml/ or backend/services/ml_service.py.
- Keeps 2024-2025 STRICTLY UNTOUCHED during feature ablation, hyperparameter choices,
  model selection, calibration fitting, and threshold selection. Evaluates 2024-2025
  strictly once at the end for final reporting.

Run inside .venv-ml (Python 3.12):
  .venv-ml\\Scripts\\python.exe backend/ml/p3/p3_experiments.py
"""

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd
import shap
import sklearn
import xgboost as xgb
from scipy.optimize import minimize_scalar
from scipy.special import expit, logit
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "backend"))

from ml.features import CORE_FEATURE_COLS, ET0_FEATURE_COLS, build_feature_matrix

P2_DATA_DIR = REPO / "backend" / "data" / "ml"
P3_DATA_DIR = REPO / "backend" / "data" / "ml_p3"
P2_MODEL_DIR = REPO / "backend" / "models" / "ml"
OUT_DIR = REPO / "backend" / "models" / "ml_p3"
OUT_DIR.mkdir(parents=True, exist_ok=True)

RANDOM_STATE = 42
TEST_YEARS = (2024, 2025)

# Expanding-window temporal CV strictly inside 2010-2023 (2024-2025 NEVER touched!)
EXPANDING_FOLDS = [
    {"name": "fold1_val_2016_2017", "train_end": 2015, "val_years": (2016, 2017)},
    {"name": "fold2_val_2018_2019", "train_end": 2017, "val_years": (2018, 2019)},
    {"name": "fold3_val_2020_2021", "train_end": 2019, "val_years": (2020, 2021)},
    {"name": "fold4_val_2022_2023", "train_end": 2021, "val_years": (2022, 2023)},
]

SOIL_P3_COLS = [
    "soil_clay_0_5cm",
    "soil_sand_0_5cm",
    "soil_silt_0_5cm",
    "soil_phh2o_0_5cm",
    "soil_soc_0_5cm",
    "soil_bdod_0_5cm",
]


def _brier_skill_score(y_true: np.ndarray, y_prob: np.ndarray, ref_prob: float) -> float:
    brier = brier_score_loss(y_true, y_prob)
    brier_ref = brier_score_loss(y_true, np.full_like(y_true, ref_prob, dtype=float))
    if brier_ref <= 0:
        return 0.0
    return float(1.0 - brier / brier_ref)


def _ece(y_true: np.ndarray, y_prob: np.ndarray, n_bins: int = 10) -> tuple[float, list[dict]]:
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    bid = np.clip(np.digitize(y_prob, bins) - 1, 0, n_bins - 1)
    ece = 0.0
    details = []
    for k in range(n_bins):
        mask = bid == k
        if mask.sum() > 0:
            acc = float(y_true[mask].mean())
            conf = float(y_prob[mask].mean())
            ece += (mask.sum() / len(y_true)) * abs(acc - conf)
            details.append({
                "bin": f"{bins[k]:.1f}-{bins[k+1]:.1f}",
                "n": int(mask.sum()),
                "mean_pred": round(conf, 4),
                "obs_rate": round(acc, 4),
            })
    return float(ece), details


def _eval_metrics(y_true: np.ndarray, y_prob: np.ndarray, threshold: float, prior: float) -> dict:
    y_pred = (y_prob >= threshold).astype(int)
    tn, fp, fn, tp = confusion_matrix(y_true, y_pred, labels=[0, 1]).ravel()
    ece, _ = _ece(y_true, y_prob, n_bins=5)
    return {
        "threshold": round(float(threshold), 3),
        "positive_rate": round(float(y_true.mean()), 4),
        "mean_pred_prob": round(float(y_prob.mean()), 4),
        "max_pred_prob": round(float(y_prob.max()), 4),
        "unique_probs_4dp": int(len(np.unique(np.round(y_prob, 4)))),
        "pr_auc": round(float(average_precision_score(y_true, y_prob)), 4),
        "roc_auc": round(float(roc_auc_score(y_true, y_prob)), 4) if len(np.unique(y_true)) > 1 else None,
        "brier": round(float(brier_score_loss(y_true, y_prob)), 4),
        "bss_vs_prior": round(_brier_skill_score(y_true, y_prob, prior), 4),
        "ece_5bin": round(ece, 4),
        "precision": round(float(precision_score(y_true, y_pred, zero_division=0)), 4),
        "recall": round(float(recall_score(y_true, y_pred, zero_division=0)), 4),
        "f1": round(float(f1_score(y_true, y_pred, zero_division=0)), 4),
        "tp": int(tp), "fp": int(fp), "fn": int(fn), "tn": int(tn),
    }


def _find_thresholds(y_oof: np.ndarray, p_oof: np.ndarray) -> dict:
    grid = np.linspace(0.02, 0.90, 89)
    best_f1_t, best_f1 = 0.5, -1.0
    rec50_t, rec50_prec = None, -1.0
    rec70_t, rec70_prec = None, -1.0
    prec30_t, prec30_rec = None, -1.0

    for t in grid:
        yp = (p_oof >= t).astype(int)
        f1 = f1_score(y_oof, yp, zero_division=0)
        rec = recall_score(y_oof, yp, zero_division=0)
        prec = precision_score(y_oof, yp, zero_division=0)
        if f1 > best_f1:
            best_f1, best_f1_t = float(f1), float(t)
        if rec >= 0.50 and prec > rec50_prec:
            rec50_prec, rec50_t = float(prec), float(t)
        if rec >= 0.70 and prec > rec70_prec:
            rec70_prec, rec70_t = float(prec), float(t)
        if prec >= 0.30 and rec > prec30_rec:
            prec30_rec, prec30_t = float(rec), float(t)

    return {
        "f1_optimal": round(best_f1_t, 3),
        "recall_floor_50": round(rec50_t, 3) if rec50_t is not None else round(best_f1_t, 3),
        "recall_floor_70": round(rec70_t, 3) if rec70_t is not None else round(best_f1_t, 3),
        "precision_floor_30": round(prec30_t, 3) if prec30_t is not None else None,
    }


def _add_causal_climatology_anomalies(df: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """
    Add strictly causal past-only climatology anomaly features.
    For row in year Y and month M, baseline mean/std uses ONLY years < Y (never >= Y!).
    For the earliest year (2010), uses NaN (median-imputed inside pipeline).
    """
    out = df.copy().sort_values(["district", "date"]).reset_index(drop=True)
    # Monthly district climatology strictly from prior years
    grp = out.groupby(["district", "month", "year"], as_index=False).agg(
        rain_30d_my=("rain_30d_sum", "mean"),
        tmax_7d_my=("tmax_7d_mean", "mean"),
        rh_7d_my=("rh_7d_mean", "mean"),
    )
    grp = grp.sort_values(["district", "month", "year"])
    for col, out_col in [
        ("rain_30d_my", "clim_rain_30d_prior"),
        ("tmax_7d_my", "clim_tmax_7d_prior"),
        ("rh_7d_my", "clim_rh_7d_prior"),
    ]:
        # Strictly shift(1) before expanding mean so current year NEVER enters its own climatology!
        grp[out_col] = grp.groupby(["district", "month"])[col].transform(
            lambda s: s.shift(1).expanding(min_periods=1).mean()
        )
    out = out.merge(
        grp[["district", "month", "year", "clim_rain_30d_prior", "clim_tmax_7d_prior", "clim_rh_7d_prior"]],
        on=["district", "month", "year"],
        how="left",
    )
    out["rain_30d_anom_vs_prior_clim"] = out["rain_30d_sum"] - out["clim_rain_30d_prior"]
    out["rain_30d_ratio_vs_prior_clim"] = out["rain_30d_sum"] / (out["clim_rain_30d_prior"].abs() + 10.0)
    out["tmax_7d_anom_vs_prior_clim"] = out["tmax_7d_mean"] - out["clim_tmax_7d_prior"]
    out["rh_7d_anom_vs_prior_clim"] = out["rh_7d_mean"] - out["clim_rh_7d_prior"]
    out["rain_7d_share_of_30d"] = out["rain_7d_sum"] / (out["rain_30d_sum"] + 5.0)
    anom_cols = [
        "rain_30d_anom_vs_prior_clim",
        "rain_30d_ratio_vs_prior_clim",
        "tmax_7d_anom_vs_prior_clim",
        "rh_7d_anom_vs_prior_clim",
        "rain_7d_share_of_30d",
    ]
    return out, anom_cols


def _make_sample_weights(years: np.ndarray, half_life: float | None) -> np.ndarray | None:
    if half_life is None:
        return None
    max_y = float(years.max())
    age = np.maximum(max_y - years.astype(float), 0.0)
    w = 0.5 ** (age / half_life)
    return w / np.mean(w)


def _make_models(pos_weight: float, balanced: bool = True) -> dict:
    cw = "balanced" if balanced else None
    cw_rf = "balanced_subsample" if balanced else None
    spw = pos_weight if balanced else 1.0
    return {
        "dummy_prior": Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("clf", DummyClassifier(strategy="prior")),
        ]),
        "logistic_regression": Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler()),
            ("clf", LogisticRegression(max_iter=1000, class_weight=cw, C=0.25, random_state=RANDOM_STATE)),
        ]),
        "random_forest": Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("clf", RandomForestClassifier(
                n_estimators=300,
                max_depth=8,
                min_samples_leaf=30,
                max_features="sqrt",
                class_weight=cw_rf,
                n_jobs=-1,
                random_state=RANDOM_STATE,
            )),
        ]),
        "xgboost": Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("clf", xgb.XGBClassifier(
                n_estimators=250,
                max_depth=4,
                min_child_weight=20,
                learning_rate=0.04,
                subsample=0.8,
                colsample_bytree=0.75,
                reg_alpha=1.0,
                reg_lambda=5.0,
                scale_pos_weight=spw,
                eval_metric="aucpr",
                tree_method="hist",
                n_jobs=-1,
                random_state=RANDOM_STATE,
            )),
        ]),
        "lightgbm": Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("clf", lgb.LGBMClassifier(
                n_estimators=250,
                num_leaves=15,
                max_depth=4,
                min_child_samples=40,
                learning_rate=0.04,
                subsample=0.8,
                subsample_freq=1,
                colsample_bytree=0.75,
                reg_alpha=1.0,
                reg_lambda=5.0,
                class_weight=cw,
                n_jobs=-1,
                random_state=RANDOM_STATE,
                verbose=-1,
            )),
        ]),
        "lightgbm_unweighted": Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("clf", lgb.LGBMClassifier(
                n_estimators=250,
                num_leaves=15,
                max_depth=4,
                min_child_samples=40,
                learning_rate=0.04,
                subsample=0.8,
                subsample_freq=1,
                colsample_bytree=0.75,
                reg_alpha=1.0,
                reg_lambda=5.0,
                n_jobs=-1,
                random_state=RANDOM_STATE,
                verbose=-1,
            )),
        ]),
        "random_forest_unweighted": Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("clf", RandomForestClassifier(
                n_estimators=300,
                max_depth=8,
                min_samples_leaf=30,
                max_features="sqrt",
                n_jobs=-1,
                random_state=RANDOM_STATE,
            )),
        ]),
    }


def _fit_pipe(pipe: Pipeline, X: pd.DataFrame, y: np.ndarray, sample_weight: np.ndarray | None):
    if sample_weight is not None:
        pipe.fit(X, y, clf__sample_weight=sample_weight)
    else:
        pipe.fit(X, y)
    return pipe


def _expanding_cv_eval(
    df: pd.DataFrame,
    feature_cols: list[str],
    target_col: str,
    model_name: str,
    *,
    balanced: bool = True,
    recency_half_life: float | None = None,
) -> dict:
    fold_metrics = []
    oof_y, oof_p, oof_years, oof_districts = [], [], [], []
    for f in EXPANDING_FOLDS:
        tr = df[df["year"] <= f["train_end"]]
        va = df[df["year"].isin(f["val_years"])]
        X_tr, y_tr = tr[feature_cols], tr[target_col].to_numpy()
        X_va, y_va = va[feature_cols], va[target_col].to_numpy()
        pos = max(int(y_tr.sum()), 1)
        spw = float((len(y_tr) - pos) / pos)
        pipe = _make_models(spw, balanced=balanced)[model_name]
        sw = _make_sample_weights(tr["year"].to_numpy(), recency_half_life)
        _fit_pipe(pipe, X_tr, y_tr, sw)
        p_va = pipe.predict_proba(X_va)[:, 1]
        pr = float(average_precision_score(y_va, p_va))
        roc = float(roc_auc_score(y_va, p_va)) if len(np.unique(y_va)) > 1 else None
        brier = float(brier_score_loss(y_va, p_va))
        bss = _brier_skill_score(y_va, p_va, float(y_tr.mean()))
        fold_metrics.append({
            "fold": f["name"],
            "pr_auc": round(pr, 4),
            "roc_auc": round(roc, 4) if roc is not None else None,
            "brier": round(brier, 4),
            "bss": round(bss, 4),
            "val_pos_rate": round(float(y_va.mean()), 4),
            "train_pos_rate": round(float(y_tr.mean()), 4),
            "mean_pred": round(float(p_va.mean()), 4),
            "unique_probs": int(len(np.unique(np.round(p_va, 4)))),
        })
        oof_y.append(y_va)
        oof_p.append(p_va)
        oof_years.append(va["year"].to_numpy())
        oof_districts.append(va["district"].to_numpy())

    y_all = np.concatenate(oof_y)
    p_all = np.concatenate(oof_p)
    yrs_all = np.concatenate(oof_years)
    dis_all = np.concatenate(oof_districts)
    prs = [m["pr_auc"] for m in fold_metrics]
    briers = [m["brier"] for m in fold_metrics]
    bsss = [m["bss"] for m in fold_metrics]
    stability_score = float(np.mean(prs) - 0.5 * np.std(prs))
    return {
        "mean_pr_auc": round(float(np.mean(prs)), 4),
        "std_pr_auc": round(float(np.std(prs)), 4),
        "stability_score_mean_minus_half_std": round(stability_score, 4),
        "mean_brier": round(float(np.mean(briers)), 4),
        "mean_bss": round(float(np.mean(bsss)), 4),
        "oof_pr_auc": round(float(average_precision_score(y_all, p_all)), 4),
        "oof_roc_auc": round(float(roc_auc_score(y_all, p_all)), 4),
        "oof_brier": round(float(brier_score_loss(y_all, p_all)), 4),
        "oof_unique_probs": int(len(np.unique(np.round(p_all, 4)))),
        "folds": fold_metrics,
        "_oof_y": y_all,
        "_oof_p": p_all,
        "_oof_years": yrs_all,
        "_oof_districts": dis_all,
    }


def _strip_private(d: dict) -> dict:
    return {k: v for k, v in d.items() if not k.startswith("_")}


def _fit_temperature_scaling(y_oof: np.ndarray, p_oof: np.ndarray) -> float:
    eps = 1e-6
    z = logit(np.clip(p_oof, eps, 1 - eps))

    def _loss(temp):
        return brier_score_loss(y_oof, expit(z / temp))

    res = minimize_scalar(_loss, bounds=(0.3, 5.0), method="bounded")
    return float(res.x)


def _calibrate_methods_on_oof(y_oof: np.ndarray, p_oof: np.ndarray) -> dict:
    """Compare uncalibrated, Platt sigmoid, isotonic, and temperature scaling using nested split inside OOF (2016-2021 fit, 2022-2023 eval)."""
    n = len(y_oof)
    split = int(n * 0.75)  # folds 1-3 (2016-2021) fit calibrator, fold 4 (2022-2023) evaluates honestly
    y_fit, p_fit = y_oof[:split], p_oof[:split]
    y_ev, p_ev = y_oof[split:], p_oof[split:]
    eps = 1e-6
    prior = float(y_fit.mean())

    out = {}
    # 1. Uncalibrated
    ece_u, bins_u = _ece(y_ev, p_ev, 5)
    out["uncalibrated"] = {
        "brier": round(float(brier_score_loss(y_ev, p_ev)), 4),
        "bss": round(_brier_skill_score(y_ev, p_ev, prior), 4),
        "ece_5bin": round(ece_u, 4),
        "bins": bins_u,
    }
    # 2. Platt scaling (LogisticRegression on logit)
    z_fit = logit(np.clip(p_fit, eps, 1 - eps)).reshape(-1, 1)
    z_ev = logit(np.clip(p_ev, eps, 1 - eps)).reshape(-1, 1)
    platt = LogisticRegression(C=10.0)
    platt.fit(z_fit, y_fit)
    p_platt = platt.predict_proba(z_ev)[:, 1]
    ece_p, bins_p = _ece(y_ev, p_platt, 5)
    out["platt_sigmoid"] = {
        "brier": round(float(brier_score_loss(y_ev, p_platt)), 4),
        "bss": round(_brier_skill_score(y_ev, p_platt, prior), 4),
        "ece_5bin": round(ece_p, 4),
        "bins": bins_p,
        "coef": round(float(platt.coef_[0, 0]), 4),
        "intercept": round(float(platt.intercept_[0]), 4),
    }
    # 3. Isotonic regression
    iso = IsotonicRegression(out_of_bounds="clip")
    iso.fit(p_fit, y_fit)
    p_iso = iso.predict(p_ev)
    ece_i, bins_i = _ece(y_ev, p_iso, 5)
    out["isotonic"] = {
        "brier": round(float(brier_score_loss(y_ev, p_iso)), 4),
        "bss": round(_brier_skill_score(y_ev, p_iso, prior), 4),
        "ece_5bin": round(ece_i, 4),
        "bins": bins_i,
    }
    # 4. Temperature scaling
    temp = _fit_temperature_scaling(y_fit, p_fit)
    p_temp = expit(logit(np.clip(p_ev, eps, 1 - eps)) / temp)
    ece_t, bins_t = _ece(y_ev, p_temp, 5)
    out["temperature_scaling"] = {
        "temperature": round(temp, 4),
        "brier": round(float(brier_score_loss(y_ev, p_temp)), 4),
        "bss": round(_brier_skill_score(y_ev, p_temp, prior), 4),
        "ece_5bin": round(ece_t, 4),
        "bins": bins_t,
    }

    # Fit winner on full 2016-2023 OOF for final artifact (still never touches 2024-2025!)
    best_method = min(out.keys(), key=lambda k: out[k]["brier"])
    full_cal = None
    if best_method == "platt_sigmoid":
        full_cal = LogisticRegression(C=10.0)
        full_cal.fit(logit(np.clip(p_oof, eps, 1 - eps)).reshape(-1, 1), y_oof)
    elif best_method == "isotonic":
        full_cal = IsotonicRegression(out_of_bounds="clip")
        full_cal.fit(p_oof, y_oof)
    elif best_method == "temperature_scaling":
        full_cal = _fit_temperature_scaling(y_oof, p_oof)

    return {"comparison_oof_nested": out, "selected_method": best_method, "_cal_obj": full_cal}


def _apply_calibrator(method: str, cal_obj, p_raw: np.ndarray) -> np.ndarray:
    eps = 1e-6
    if method == "uncalibrated" or cal_obj is None:
        return p_raw
    if method == "platt_sigmoid":
        return cal_obj.predict_proba(logit(np.clip(p_raw, eps, 1 - eps)).reshape(-1, 1))[:, 1]
    if method == "isotonic":
        return np.clip(cal_obj.predict(p_raw), 0.0, 1.0)
    if method == "temperature_scaling":
        return expit(logit(np.clip(p_raw, eps, 1 - eps)) / float(cal_obj))
    return p_raw


def _benchmark_shap_caching(pipe: Pipeline, X_sample: pd.DataFrame, feature_cols: list[str]) -> dict:
    inner = pipe.steps[-1][1]
    X_trans = pd.DataFrame(pipe[:-1].transform(X_sample[feature_cols]), columns=feature_cols)
    n_runs = min(50, len(X_trans))

    # Uncached (rebuilding TreeExplainer every request, like P2)
    t0 = time.perf_counter()
    for i in range(n_runs):
        exp = shap.TreeExplainer(inner)
        vals = exp.shap_values(X_trans.iloc[[i]])
    uncached_ms = (time.perf_counter() - t0) * 1000 / n_runs

    # Cached (single TreeExplainer reused)
    t1 = time.perf_counter()
    cached_exp = shap.TreeExplainer(inner)
    init_ms = (time.perf_counter() - t1) * 1000
    t2 = time.perf_counter()
    for i in range(n_runs):
        vals = cached_exp.shap_values(X_trans.iloc[[i]])
    cached_ms = (time.perf_counter() - t2) * 1000 / n_runs

    # Standardize SHAP output unit detection
    ev = cached_exp.expected_value
    if isinstance(ev, (list, np.ndarray)):
        ev_scalar = float(np.ravel(ev)[-1])
    else:
        ev_scalar = float(ev)
    if isinstance(vals, list):
        v = np.ravel(vals[1])
    elif getattr(vals, "ndim", 2) == 3:
        v = np.ravel(vals[0, :, 1])
    else:
        v = np.ravel(vals[0])

    raw_prob = float(pipe.predict_proba(X_sample.iloc[[n_runs - 1]][feature_cols])[0, 1])
    shap_sum = ev_scalar + float(np.sum(v))
    if abs(shap_sum - raw_prob) < 0.02:
        shap_unit = "probability"
        consistency_err = abs(shap_sum - raw_prob)
    else:
        shap_unit = "log_odds"
        consistency_err = abs(float(expit(shap_sum)) - raw_prob)

    return {
        "estimator_type": type(inner).__name__,
        "runs": n_runs,
        "explainer_init_ms": round(init_ms, 2),
        "uncached_mean_ms": round(uncached_ms, 2),
        "cached_mean_ms": round(cached_ms, 2),
        "speedup_factor": round(uncached_ms / max(cached_ms, 1e-6), 2),
        "shap_unit": shap_unit,
        "expected_value_native": round(ev_scalar, 5),
        "prob_reconstruction_err": round(float(consistency_err), 6),
    }


def _evaluate_p2_baseline_on_test(df_p2: pd.DataFrame, p2_cols: list[str], target: str, tcol: str) -> dict:
    b = joblib.load(P2_MODEL_DIR / f"{target}_model.joblib")
    te = df_p2[df_p2["year"].isin(TEST_YEARS)]
    tr = df_p2[df_p2["year"] <= 2021]
    p = b["probability_model"].predict_proba(te[p2_cols])[:, 1]
    metrics = _eval_metrics(te[tcol].to_numpy(), p, float(b["decision_threshold"]), float(tr[tcol].mean()))
    high_thr = max(0.65, float(b["decision_threshold"]) + 0.15)
    metrics["high_band_threshold_p2"] = round(high_thr, 3)
    metrics["high_band_rate_test"] = round(float((p >= high_thr).mean()), 4)
    metrics["selected_model"] = b["selected_model_name"]
    metrics["inner_type"] = type(b["shap_base_pipeline"].steps[-1][1]).__name__
    return metrics


def _rule_baseline(df_split: pd.DataFrame, y_true: np.ndarray, target: str, prior: float) -> dict:
    if target == "dry_spell_14d":
        score = np.clip(df_split["current_consecutive_dry_days"].to_numpy() / 10.0, 0.0, 1.0)
        thr = 0.5
    else:
        score = np.clip(df_split["rain_7d_sum"].to_numpy() / 200.0, 0.0, 1.0)
        thr = 0.5
    return _eval_metrics(y_true, score, thr, prior)


def main():
    print("=== SeasonShield P3 Non-Destructive ML Investigation ===")
    nasa = pd.read_csv(P2_DATA_DIR / "nasa_power_telangana_12districts_2010_2025.csv")
    om_p2 = pd.read_csv(P2_DATA_DIR / "open_meteo_telangana_12districts_2016_2025.csv")
    soil_p2 = pd.read_csv(P2_DATA_DIR / "soilgrids_telangana_12districts.csv")

    om_p3_path = P3_DATA_DIR / "open_meteo_et0_2010_2025_p3.csv"
    soil_p3_path = P3_DATA_DIR / "soilgrids_recovered_12districts.csv"
    om_p3 = pd.read_csv(om_p3_path) if om_p3_path.exists() else None
    soil_p3 = pd.read_csv(soil_p3_path) if soil_p3_path.exists() else None

    soil_usable = False
    valid_soil_cols = []
    if soil_p3 is not None:
        valid_n = int(soil_p3["soil_clay_0_5cm"].notna().sum())
        soil_usable = valid_n >= 10
        print(f"SoilGrids P3 recovered: {valid_n}/12 districts (usable >=10: {soil_usable})")
        if soil_usable:
            valid_soil_cols = [c for c in SOIL_P3_COLS if c in soil_p3.columns and soil_p3[c].notna().sum() >= 10]

    # Build feature matrices (strictly causal!)
    df_no_et0, cols_no_et0 = build_feature_matrix(nasa, None, None, include_targets=True, kharif_only=True)
    df_p2_et0, cols_p2_et0 = build_feature_matrix(nasa, om_p2, soil_p2, include_targets=True, kharif_only=True)
    df_p3_base, cols_p3_et0 = build_feature_matrix(nasa, om_p3, None, include_targets=True, kharif_only=True)
    df_p3_anom, anom_cols = _add_causal_climatology_anomalies(df_p3_base)
    cols_p3_anom = cols_p3_et0 + anom_cols

    df_p3_soil = df_p3_anom.copy()
    cols_p3_soil = list(cols_p3_anom)
    if soil_usable:
        df_p3_soil = df_p3_soil.merge(soil_p3[["district"] + valid_soil_cols], on="district", how="left")
        cols_p3_soil.extend(valid_soil_cols)

    # Check ET0 null counts in P3 vs P2
    print(f"ET0 nulls (train 2010-2021): P2={int(df_p2_et0[df_p2_et0['year']<=2021]['et0_7d_sum'].isna().sum())} | P3={int(df_p3_base[df_p3_base['year']<=2021]['et0_7d_sum'].isna().sum())}")

    # ==========================================================
    # ABLATION 1: ET0 + Anomaly + SoilGrids on Expanding CV ONLY
    # ==========================================================
    print("\n--- ABLATION: Feature Sets (LightGBM, Expanding Temporal CV 2016-2023) ---")
    feature_ablations = {}
    configs = [
        ("no_et0_26f", df_no_et0, cols_no_et0),
        ("p2_et0_2016_2025_imputed_30f", df_p2_et0, cols_p2_et0),
        ("p3_et0_2010_2025_complete_30f", df_p3_base, cols_p3_et0),
        ("p3_et0_plus_causal_anom_35f", df_p3_anom, cols_p3_anom),
    ]
    if soil_usable:
        configs.append((f"p3_et0_anom_plus_soil_{len(cols_p3_soil)}f", df_p3_soil, cols_p3_soil))

    for tgt, tcol in [("dry_spell_14d", "target_dry_spell_14d"), ("excess_rain_14d", "target_excess_rain_14d")]:
        feature_ablations[tgt] = {}
        print(f"  Target: {tgt}")
        for cname, dset, fcols in configs:
            res = _expanding_cv_eval(dset, fcols, tcol, "lightgbm", balanced=True)
            feature_ablations[tgt][cname] = _strip_private(res)
            print(
                f"    {cname:34s} | mean_PR={res['mean_pr_auc']:.4f} ± {res['std_pr_auc']:.4f} "
                f"| stab={res['stability_score_mean_minus_half_std']:.4f} | mean_Brier={res['mean_brier']:.4f} | BSS={res['mean_bss']:.4f}"
            )

    # Pick best feature set per target strictly on expanding-CV stability score
    best_feat_choice = {}
    feat_map = {name: (dset, fcols) for name, dset, fcols in configs}
    for tgt in ("dry_spell_14d", "excess_rain_14d"):
        best_cname = max(
            feature_ablations[tgt].keys(),
            key=lambda k: feature_ablations[tgt][k]["stability_score_mean_minus_half_std"],
        )
        best_feat_choice[tgt] = best_cname
        print(f"  -> Selected feature set for {tgt} (by CV stability): {best_cname}")

    # ==========================================================
    # ABLATION 2: Recency Weighting vs Unweighted on Expanding CV
    # ==========================================================
    print("\n--- ABLATION: Recency Weighting (Expanding CV 2016-2023) ---")
    recency_ablations = {}
    for tgt, tcol in [("dry_spell_14d", "target_dry_spell_14d"), ("excess_rain_14d", "target_excess_rain_14d")]:
        dset, fcols = feat_map[best_feat_choice[tgt]]
        recency_ablations[tgt] = {}
        for hl_label, hl_val in [("unweighted", None), ("half_life_6y", 6.0), ("half_life_4y", 4.0)]:
            res = _expanding_cv_eval(dset, fcols, tcol, "lightgbm", balanced=True, recency_half_life=hl_val)
            recency_ablations[tgt][hl_label] = _strip_private(res)
            print(
                f"  {tgt:16s} | {hl_label:12s} | mean_PR={res['mean_pr_auc']:.4f} ± {res['std_pr_auc']:.4f} "
                f"| stab={res['stability_score_mean_minus_half_std']:.4f} | mean_Brier={res['mean_brier']:.4f}"
            )

    # ==========================================================
    # PHASE 4 & 5: Full Model Benchmark, Selection, Calibration, SHAP
    # ==========================================================
    candidate_models = [
        "dummy_prior",
        "logistic_regression",
        "random_forest",
        "random_forest_unweighted",
        "xgboost",
        "lightgbm",
        "lightgbm_unweighted",
    ]

    final_report = {
        "experiment_version": "3.0.0-p3-research",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "environment": {
            "python": sys.version.split()[0],
            "numpy": np.__version__,
            "pandas": pd.__version__,
            "sklearn": sklearn.__version__,
            "xgboost": xgb.__version__,
            "lightgbm": lgb.__version__,
            "shap": shap.__version__,
        },
        "expanding_cv_folds": EXPANDING_FOLDS,
        "untouched_test_years": list(TEST_YEARS),
        "soilgrids_p3_usable": soil_usable,
        "soilgrids_p3_cols": valid_soil_cols,
        "feature_ablations": feature_ablations,
        "selected_feature_sets": best_feat_choice,
        "recency_ablations": recency_ablations,
        "targets": {},
    }

    for tgt, tcol in [("dry_spell_14d", "target_dry_spell_14d"), ("excess_rain_14d", "target_excess_rain_14d")]:
        print(f"\n================ P3 FULL BENCHMARK: {tgt} ================")
        dset, fcols = feat_map[best_feat_choice[tgt]]
        best_hl_lbl = max(
            recency_ablations[tgt].keys(),
            key=lambda k: recency_ablations[tgt][k]["stability_score_mean_minus_half_std"],
        )
        hl_map = {"unweighted": None, "half_life_6y": 6.0, "half_life_4y": 4.0}
        best_hl = hl_map[best_hl_lbl]
        print(f"Using features={best_feat_choice[tgt]} ({len(fcols)}f), recency={best_hl_lbl}")

        model_cv = {}
        oof_store = {}
        for mname in candidate_models:
            cv_res = _expanding_cv_eval(dset, fcols, tcol, mname, recency_half_life=best_hl)
            model_cv[mname] = _strip_private(cv_res)
            oof_store[mname] = cv_res
            print(
                f"  {mname:26s} | mean_PR={cv_res['mean_pr_auc']:.4f} ± {cv_res['std_pr_auc']:.4f} "
                f"| stab={cv_res['stability_score_mean_minus_half_std']:.4f} | Brier={cv_res['mean_brier']:.4f} "
                f"| BSS={cv_res['mean_bss']:.4f} | uniq={cv_res['oof_unique_probs']:4d}"
            )

        # Select strictly on expanding-CV stability score (reject dummy_prior and degenerate <200 unique probs)
        eligible = [
            m for m in candidate_models
            if m != "dummy_prior" and model_cv[m]["oof_unique_probs"] >= 200
        ]
        selected_name = max(
            eligible,
            key=lambda m: (
                model_cv[m]["stability_score_mean_minus_half_std"],
                -model_cv[m]["mean_brier"],
            ),
        )
        print(f"  >>> SELECTED (strictly on expanding CV 2016-2023): {selected_name}")

        # Calibration comparison strictly on 2016-2023 OOF
        sel_oof = oof_store[selected_name]
        cal_audit = _calibrate_methods_on_oof(sel_oof["_oof_y"], sel_oof["_oof_p"])
        cal_method = cal_audit["selected_method"]
        cal_obj = cal_audit["_cal_obj"]
        p_oof_cal = _apply_calibrator(cal_method, cal_obj, sel_oof["_oof_p"])
        print(f"  >>> CALIBRATION (nested OOF 2016-2023): selected={cal_method}")

        # Threshold strategies strictly on OOF calibrated probabilities
        thresholds = _find_thresholds(sel_oof["_oof_y"], p_oof_cal)
        oof_risk_bands = {
            "low_upper": round(float(np.quantile(p_oof_cal, 0.60)), 4),
            "moderate_upper": round(float(np.quantile(p_oof_cal, 0.90)), 4),
        }

        # Refit selected model on full 2010-2023 development set
        dev_df = dset[dset["year"] <= 2023]
        te_df = dset[dset["year"].isin(TEST_YEARS)]
        X_dev, y_dev = dev_df[fcols], dev_df[tcol].to_numpy()
        X_te, y_te = te_df[fcols], te_df[tcol].to_numpy()
        dev_prior = float(y_dev.mean())
        spw = float((len(y_dev) - max(int(y_dev.sum()), 1)) / max(int(y_dev.sum()), 1))
        final_pipe = _make_models(spw)[selected_name]
        sw_dev = _make_sample_weights(dev_df["year"].to_numpy(), best_hl)
        _fit_pipe(final_pipe, X_dev, y_dev, sw_dev)

        # Spatial 4-fold GroupKFold check inside 2010-2023
        gkf = GroupKFold(n_splits=4)
        sp_prs, sp_briers = [], []
        for tr_i, va_i in gkf.split(X_dev, y_dev, dev_df["district"]):
            sp_pipe = _make_models(spw)[selected_name]
            _fit_pipe(sp_pipe, X_dev.iloc[tr_i], y_dev[tr_i], None)
            sp_p = sp_pipe.predict_proba(X_dev.iloc[va_i])[:, 1]
            sp_prs.append(float(average_precision_score(y_dev[va_i], sp_p)))
            sp_briers.append(float(brier_score_loss(y_dev[va_i], sp_p)))

        # FINAL UNTOUCHED TEST EVALUATION (2024-2025) - single read-only report!
        p_te_raw = final_pipe.predict_proba(X_te)[:, 1]
        p_te_cal = _apply_calibrator(cal_method, cal_obj, p_te_raw)
        test_raw = _eval_metrics(y_te, p_te_raw, thresholds["f1_optimal"], dev_prior)
        test_cal = _eval_metrics(y_te, p_te_cal, thresholds["f1_optimal"], dev_prior)
        test_cal["risk_band_distribution_test"] = {
            "LOW": round(float((p_te_cal < oof_risk_bands["low_upper"]).mean()), 4),
            "MODERATE": round(float(((p_te_cal >= oof_risk_bands["low_upper"]) & (p_te_cal < oof_risk_bands["moderate_upper"])).mean()), 4),
            "HIGH": round(float((p_te_cal >= oof_risk_bands["moderate_upper"]).mean()), 4),
        }

        # Threshold trade-offs on test (reporting only!)
        thr_tradeoffs = {
            lbl: _eval_metrics(y_te, p_te_cal, tval, dev_prior)
            for lbl, tval in thresholds.items() if tval is not None
        }

        # Year-by-year and District-by-district test breakdowns
        yr_breakdown = {}
        for y in TEST_YEARS:
            ym = te_df["year"].to_numpy() == y
            yr_breakdown[str(y)] = _eval_metrics(y_te[ym], p_te_cal[ym], thresholds["f1_optimal"], dev_prior)

        dist_breakdown = {}
        for dname in sorted(te_df["district"].unique()):
            dm = te_df["district"].to_numpy() == dname
            if y_te[dm].sum() > 0:
                dist_breakdown[dname] = _eval_metrics(y_te[dm], p_te_cal[dm], thresholds["f1_optimal"], dev_prior)
            else:
                dist_breakdown[dname] = {"positive_rate": 0.0, "mean_pred_prob": round(float(p_te_cal[dm].mean()), 4), "note": "no_positive_events"}

        # SHAP caching & unit benchmark (skip for linear models)
        shap_bench = None
        if selected_name != "logistic_regression":
            shap_bench = _benchmark_shap_caching(final_pipe, X_te.sample(n=min(60, len(X_te)), random_state=RANDOM_STATE), fcols)

        # P2 baseline comparison on exact same untouched 2024-2025 rows
        p2_test = _evaluate_p2_baseline_on_test(df_p2_et0, cols_p2_et0, tgt, tcol)
        rule_test = _rule_baseline(te_df, y_te, tgt, dev_prior)

        # Save P3 candidate artifact (strictly inside backend/models/ml_p3/)
        art_path = OUT_DIR / f"{tgt}_p3_candidate.joblib"
        joblib.dump(
            {
                "version": "3.0.0-p3-candidate",
                "target": tgt,
                "selected_model_name": selected_name,
                "feature_set_name": best_feat_choice[tgt],
                "feature_columns": fcols,
                "recency_weighting": best_hl_lbl,
                "calibration_method": cal_method,
                "calibrator": cal_obj,
                "thresholds": thresholds,
                "risk_bands_oof_quantile": oof_risk_bands,
                "shap_unit": shap_bench["shap_unit"] if shap_bench else "linear_coef",
                "pipeline": final_pipe,
            },
            art_path,
        )

        print(
            f"  [UNTOUCHED 2024-2025] P2({p2_test['selected_model']}): PR={p2_test['pr_auc']:.4f} ROC={p2_test['roc_auc']:.4f} Brier={p2_test['brier']:.4f} HIGH_rate={p2_test['high_band_rate_test']:.3f}\n"
            f"  [UNTOUCHED 2024-2025] P3({selected_name}, cal={cal_method}): PR={test_cal['pr_auc']:.4f} ROC={test_cal['roc_auc']:.4f} Brier={test_cal['brier']:.4f} BSS={test_cal['bss_vs_prior']:.4f} HIGH_rate={test_cal['risk_band_distribution_test']['HIGH']:.3f}\n"
            f"  [UNTOUCHED 2024-2025] Rule baseline: PR={rule_test['pr_auc']:.4f} ROC={rule_test['roc_auc']:.4f} Brier={rule_test['brier']:.4f}"
        )

        final_report["targets"][tgt] = {
            "selected_feature_set": best_feat_choice[tgt],
            "feature_count": len(fcols),
            "feature_columns": fcols,
            "selected_recency": best_hl_lbl,
            "selected_model": selected_name,
            "eligible_models_gte_200_probs": eligible,
            "expanding_cv_benchmarks": model_cv,
            "spatial_groupkfold_4fold": {
                "mean_pr_auc": round(float(np.mean(sp_prs)), 4),
                "std_pr_auc": round(float(np.std(sp_prs)), 4),
                "mean_brier": round(float(np.mean(sp_briers)), 4),
            },
            "calibration_audit": {k: v for k, v in cal_audit.items() if not k.startswith("_")},
            "thresholds_from_oof": thresholds,
            "risk_bands_oof_quantile": oof_risk_bands,
            "untouched_test_2024_2025": {
                "p2_production_baseline": p2_test,
                "rule_baseline": rule_test,
                "p3_raw": test_raw,
                "p3_calibrated": test_cal,
                "threshold_tradeoffs": thr_tradeoffs,
                "by_year": yr_breakdown,
                "by_district": dist_breakdown,
            },
            "shap_benchmark": shap_bench,
            "artifact_path": art_path.name,
        }

    rep_path = OUT_DIR / "p3_experiment_report.json"
    rep_path.write_text(json.dumps(final_report, indent=2), encoding="utf-8")
    print(f"\nSaved complete P3 report -> {rep_path}")


if __name__ == "__main__":
    main()
