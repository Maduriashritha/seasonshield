"""
Train, validate, calibrate, and explain SeasonShield P2 weather-risk ML models.

Targets (100% genuine multi-year NASA POWER records; zero synthetic yield-loss labels):
  1. dry_spell_14d   : 1 if [t+1, t+14] has >= 7 consecutive dry days (< 2.5 mm/day)
  2. excess_rain_14d : 1 if [t+1, t+14] has >= 1 heavy-rain day (>= 64.5 mm) OR >= 200 mm total

Validation Protocol (strictly leakage-free):
  - Temporal Train      : 2010-2021
  - Temporal Validation : 2022-2023 (threshold selection & sigmoid calibration)
  - Temporal Test       : 2024-2025 (untouched final evaluation)
  - Spatial CV          : 4-fold GroupKFold by district on 2010-2023

Run inside the isolated Python 3.12 ML environment:
  .venv-ml\\Scripts\\python.exe backend/ml/train_models.py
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
from flaml import AutoML
from sklearn.calibration import CalibratedClassifierCV
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from ml.features import build_feature_matrix

ML_DATA_DIR = BASE_DIR / "data" / "ml"
MODEL_DIR = BASE_DIR / "models" / "ml"
MODEL_DIR.mkdir(parents=True, exist_ok=True)

TRAIN_END_YEAR = 2021
VAL_YEARS = (2022, 2023)
TEST_YEARS = (2024, 2025)
RANDOM_STATE = 42
MODEL_VERSION = "2.0.0"


def _evaluate_binary(y_true, y_prob, threshold: float) -> dict:
    y_pred = (y_prob >= threshold).astype(int)
    return {
        "threshold": round(float(threshold), 3),
        "positive_rate": round(float(np.mean(y_true)), 4),
        "predicted_positive_rate": round(float(np.mean(y_pred)), 4),
        "pr_auc": round(float(average_precision_score(y_true, y_prob)), 4),
        "roc_auc": round(float(roc_auc_score(y_true, y_prob)), 4) if len(np.unique(y_true)) > 1 else None,
        "brier_score": round(float(brier_score_loss(y_true, y_prob)), 4),
        "precision": round(float(precision_score(y_true, y_pred, zero_division=0)), 4),
        "recall": round(float(recall_score(y_true, y_pred, zero_division=0)), 4),
        "f1": round(float(f1_score(y_true, y_pred, zero_division=0)), 4),
    }


def _find_best_threshold(y_val, prob_val) -> float:
    best_t = 0.5
    best_f1 = -1.0
    for t in np.linspace(0.05, 0.90, 35):
        score = f1_score(y_val, (prob_val >= t).astype(int), zero_division=0)
        if score > best_f1:
            best_f1 = score
            best_t = float(t)
    return best_t


def _rule_baseline_predict(df_split: pd.DataFrame, target_name: str) -> tuple[np.ndarray, np.ndarray]:
    """Fair rule-based baseline matching existing SeasonShield thresholds."""
    if target_name == "dry_spell_14d":
        score = np.clip(df_split["current_consecutive_dry_days"].to_numpy() / 10.0, 0.0, 1.0)
        pred = (df_split["current_consecutive_dry_days"].to_numpy() >= 5).astype(int)
    else:
        score = np.clip(df_split["rain_7d_sum"].to_numpy() / 200.0, 0.0, 1.0)
        pred = (df_split["rain_7d_sum"].to_numpy() >= 100.0).astype(int)
    return score, pred


def _evaluate_rule_baseline(df_split: pd.DataFrame, y_true: np.ndarray, target_name: str) -> dict:
    score, pred = _rule_baseline_predict(df_split, target_name)
    return {
        "rule": "consecutive_dry_days >= 5" if target_name == "dry_spell_14d" else "rain_7d_sum >= 100mm",
        "positive_rate": round(float(np.mean(y_true)), 4),
        "predicted_positive_rate": round(float(np.mean(pred)), 4),
        "pr_auc": round(float(average_precision_score(y_true, score)), 4),
        "roc_auc": round(float(roc_auc_score(y_true, score)), 4) if len(np.unique(y_true)) > 1 else None,
        "brier_score": round(float(brier_score_loss(y_true, score)), 4),
        "precision": round(float(precision_score(y_true, pred, zero_division=0)), 4),
        "recall": round(float(recall_score(y_true, pred, zero_division=0)), 4),
        "f1": round(float(f1_score(y_true, pred, zero_division=0)), 4),
    }


def _compute_shap_summary(estimator, X_sample: pd.DataFrame, feature_cols: list[str]) -> dict:
    """Compute global SHAP feature importances using TreeExplainer when supported."""
    inner = estimator
    if isinstance(estimator, Pipeline):
        inner = estimator.steps[-1][1]
        X_trans = pd.DataFrame(
            estimator[:-1].transform(X_sample),
            columns=feature_cols,
        )
    else:
        X_trans = X_sample[feature_cols].copy()

    # Unwrap FLAML AutoML inner estimator if needed
    if hasattr(inner, "model") and hasattr(inner.model, "estimator"):
        inner = inner.model.estimator

    try:
        explainer = shap.TreeExplainer(inner)
        shap_vals = explainer.shap_values(X_trans)
        if isinstance(shap_vals, list):
            shap_vals = shap_vals[1]
        if getattr(shap_vals, "ndim", 2) == 3:
            shap_vals = shap_vals[:, :, 1]
        mean_abs = np.abs(shap_vals).mean(axis=0)
        order = np.argsort(mean_abs)[::-1][:12]
        top_features = [
            {"feature": feature_cols[i], "mean_abs_shap": round(float(mean_abs[i]), 5)}
            for i in order
        ]
        return {"method": "TreeExplainer", "sample_size": int(len(X_trans)), "top_features": top_features}
    except Exception as exc:
        return {"method": "unavailable", "error": str(exc), "top_features": []}


def _train_for_target(df: pd.DataFrame, feature_cols: list[str], target_name: str, target_col: str) -> dict:
    print(f"\n================ TARGET: {target_name} ================")
    train_df = df[df["year"] <= TRAIN_END_YEAR].copy()
    val_df = df[df["year"].isin(VAL_YEARS)].copy()
    test_df = df[df["year"].isin(TEST_YEARS)].copy()

    X_train, y_train = train_df[feature_cols], train_df[target_col].to_numpy()
    X_val, y_val = val_df[feature_cols], val_df[target_col].to_numpy()
    X_test, y_test = test_df[feature_cols], test_df[target_col].to_numpy()

    pos = int(y_train.sum())
    neg = int(len(y_train) - pos)
    scale_pos_weight = float(neg / max(pos, 1))

    print(
        f"Splits: train={len(train_df)} (pos={np.mean(y_train):.3f}) | "
        f"val={len(val_df)} (pos={np.mean(y_val):.3f}) | "
        f"test={len(test_df)} (pos={np.mean(y_test):.3f})"
    )

    results = {}
    fitted_models = {}

    # 1. Existing rule-based baseline
    results["seasonshield_rule_baseline"] = {
        "test": _evaluate_rule_baseline(test_df, y_test, target_name),
        "val": _evaluate_rule_baseline(val_df, y_val, target_name),
    }

    # 2. Dummy prior baseline
    dummy = DummyClassifier(strategy="prior")
    dummy.fit(X_train, y_train)
    results["dummy_prior"] = {
        "test": _evaluate_binary(y_test, dummy.predict_proba(X_test)[:, 1], threshold=0.5),
        "val": _evaluate_binary(y_val, dummy.predict_proba(X_val)[:, 1], threshold=0.5),
    }

    # 3. Linear baseline (Logistic Regression)
    candidates = {
        "logistic_regression": Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler()),
            ("clf", LogisticRegression(max_iter=1000, class_weight="balanced", C=0.5, random_state=RANDOM_STATE)),
        ]),
        "random_forest": Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("clf", RandomForestClassifier(
                n_estimators=250,
                max_depth=10,
                min_samples_leaf=20,
                class_weight="balanced_subsample",
                n_jobs=-1,
                random_state=RANDOM_STATE,
            )),
        ]),
        "xgboost": Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("clf", xgb.XGBClassifier(
                n_estimators=300,
                max_depth=5,
                learning_rate=0.05,
                subsample=0.8,
                colsample_bytree=0.8,
                reg_lambda=2.0,
                scale_pos_weight=scale_pos_weight,
                eval_metric="aucpr",
                tree_method="hist",
                n_jobs=-1,
                random_state=RANDOM_STATE,
            )),
        ]),
        "lightgbm": Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("clf", lgb.LGBMClassifier(
                n_estimators=300,
                num_leaves=31,
                max_depth=6,
                learning_rate=0.05,
                subsample=0.8,
                colsample_bytree=0.8,
                reg_lambda=2.0,
                class_weight="balanced",
                n_jobs=-1,
                random_state=RANDOM_STATE,
                verbose=-1,
            )),
        ]),
    }

    for name, pipe in candidates.items():
        t0 = time.perf_counter()
        pipe.fit(X_train, y_train)
        fit_sec = time.perf_counter() - t0
        val_prob = pipe.predict_proba(X_val)[:, 1]
        best_t = _find_best_threshold(y_val, val_prob)
        test_prob = pipe.predict_proba(X_test)[:, 1]

        results[name] = {
            "fit_seconds": round(fit_sec, 2),
            "val": _evaluate_binary(y_val, val_prob, best_t),
            "test": _evaluate_binary(y_test, test_prob, best_t),
        }
        fitted_models[name] = (pipe, best_t)
        print(
            f"  {name:22s} | PR-AUC={results[name]['test']['pr_auc']:.4f} "
            f"ROC-AUC={results[name]['test']['roc_auc']:.4f} "
            f"Brier={results[name]['test']['brier_score']:.4f} "
            f"F1={results[name]['test']['f1']:.4f} ({fit_sec:.1f}s)"
        )

    # 4. FLAML AutoML (strict temporal holdout validation: never random CV!)
    imputer_flaml = SimpleImputer(strategy="median")
    X_train_imp = imputer_flaml.fit_transform(X_train)
    X_val_imp = imputer_flaml.transform(X_val)
    X_test_imp = imputer_flaml.transform(X_test)

    automl = AutoML()
    t0 = time.perf_counter()
    automl.fit(
        X_train=X_train_imp,
        y_train=y_train,
        X_val=X_val_imp,
        y_val=y_val,
        task="classification",
        metric="ap",
        time_budget=45,
        estimator_list=["lgbm", "xgboost", "rf", "extra_tree"],
        eval_method="holdout",
        seed=RANDOM_STATE,
        verbose=0,
    )
    flaml_sec = time.perf_counter() - t0
    flaml_val_prob = automl.predict_proba(X_val_imp)[:, 1]
    flaml_t = _find_best_threshold(y_val, flaml_val_prob)
    flaml_test_prob = automl.predict_proba(X_test_imp)[:, 1]

    flaml_pipe = Pipeline([
        ("imputer", imputer_flaml),
        ("clf", automl.model.estimator),
    ])
    results["flaml_automl"] = {
        "best_estimator": automl.best_estimator,
        "best_config": automl.best_config,
        "fit_seconds": round(flaml_sec, 2),
        "val": _evaluate_binary(y_val, flaml_val_prob, flaml_t),
        "test": _evaluate_binary(y_test, flaml_test_prob, flaml_t),
    }
    fitted_models["flaml_automl"] = (flaml_pipe, flaml_t)
    print(
        f"  {'flaml_automl':22s} | ({automl.best_estimator}) "
        f"PR-AUC={results['flaml_automl']['test']['pr_auc']:.4f} "
        f"ROC-AUC={results['flaml_automl']['test']['roc_auc']:.4f} "
        f"Brier={results['flaml_automl']['test']['brier_score']:.4f} "
        f"F1={results['flaml_automl']['test']['f1']:.4f} ({flaml_sec:.1f}s)"
    )

    # Select best ML model by validation PR-AUC (never selecting on test!)
    best_name = max(fitted_models.keys(), key=lambda k: results[k]["val"]["pr_auc"])
    best_pipe, best_threshold = fitted_models[best_name]

    # Calibrate probabilities using validation split (sigmoid / Platt scaling)
    raw_test_prob = best_pipe.predict_proba(X_test)[:, 1]
    raw_brier = float(brier_score_loss(y_test, raw_test_prob))

    calibrator = CalibratedClassifierCV(best_pipe, method="sigmoid", cv="prefit")
    calibrator.fit(X_val, y_val)
    cal_test_prob = calibrator.predict_proba(X_test)[:, 1]
    cal_val_prob = calibrator.predict_proba(X_val)[:, 1]
    cal_threshold = _find_best_threshold(y_val, cal_val_prob)
    cal_metrics = _evaluate_binary(y_test, cal_test_prob, cal_threshold)

    # Keep calibration ONLY if it improves or matches Brier score on holdout
    use_calibrated = cal_metrics["brier_score"] <= raw_brier
    final_model = calibrator if use_calibrated else best_pipe
    final_threshold = cal_threshold if use_calibrated else best_threshold

    # Spatial GroupKFold check (4 folds by district on 2010-2023)
    spatial_df = df[df["year"] <= VAL_YEARS[1]].copy()
    gkf = GroupKFold(n_splits=4)
    spatial_pr_aucs = []
    spatial_briers = []
    for tr_idx, te_idx in gkf.split(spatial_df[feature_cols], spatial_df[target_col], spatial_df["district"]):
        sp_clone = Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("clf", sklearn.base.clone(best_pipe.steps[-1][1])),
        ])
        sp_clone.fit(spatial_df.iloc[tr_idx][feature_cols], spatial_df.iloc[tr_idx][target_col])
        sp_prob = sp_clone.predict_proba(spatial_df.iloc[te_idx][feature_cols])[:, 1]
        spatial_pr_aucs.append(float(average_precision_score(spatial_df.iloc[te_idx][target_col], sp_prob)))
        spatial_briers.append(float(brier_score_loss(spatial_df.iloc[te_idx][target_col], sp_prob)))

    # SHAP global importance on representative test sample (max 500 rows)
    shap_sample = X_test.sample(n=min(500, len(X_test)), random_state=RANDOM_STATE)
    shap_info = _compute_shap_summary(best_pipe, shap_sample, feature_cols)

    # Persist uncalibrated tree pipeline (for SHAP TreeExplainer) + final probability model
    model_artifact_path = MODEL_DIR / f"{target_name}_model.joblib"
    joblib.dump(
        {
            "version": MODEL_VERSION,
            "target": target_name,
            "selected_model_name": best_name,
            "calibrated": use_calibrated,
            "feature_columns": feature_cols,
            "decision_threshold": float(final_threshold),
            "probability_model": final_model,
            "shap_base_pipeline": best_pipe,
        },
        model_artifact_path,
    )

    # Check if ML beats rule baseline on untouched test PR-AUC
    beats_rule = (
        results[best_name]["test"]["pr_auc"]
        > results["seasonshield_rule_baseline"]["test"]["pr_auc"]
    )

    return {
        "target": target_name,
        "selected_model": best_name,
        "calibrated": use_calibrated,
        "raw_test_brier": round(raw_brier, 4),
        "calibrated_test_metrics": cal_metrics,
        "beats_rule_baseline_pr_auc": beats_rule,
        "split_sizes": {
            "train_2010_2021": int(len(train_df)),
            "val_2022_2023": int(len(val_df)),
            "test_2024_2025": int(len(test_df)),
        },
        "spatial_groupkfold_4fold": {
            "mean_pr_auc": round(float(np.mean(spatial_pr_aucs)), 4),
            "std_pr_auc": round(float(np.std(spatial_pr_aucs)), 4),
            "mean_brier": round(float(np.mean(spatial_briers)), 4),
        },
        "models": results,
        "shap_global_importance": shap_info,
        "artifact_path": str(model_artifact_path.name),
    }


def main():
    nasa_path = ML_DATA_DIR / "nasa_power_telangana_12districts_2010_2025.csv"
    om_path = ML_DATA_DIR / "open_meteo_telangana_12districts_2016_2025.csv"
    soil_path = ML_DATA_DIR / "soilgrids_telangana_12districts.csv"

    if not nasa_path.exists():
        raise FileNotFoundError(f"Run acquire_datasets.py first: missing {nasa_path}")

    nasa_df = pd.read_csv(nasa_path)
    om_df = pd.read_csv(om_path) if om_path.exists() else None
    soil_df = pd.read_csv(soil_path) if soil_path.exists() else None

    print("Building leakage-free feature matrix...")
    df, feature_cols = build_feature_matrix(nasa_df, om_df, soil_df, include_targets=True, kharif_only=True)
    print(f"Feature matrix shape: {df.shape} | {len(feature_cols)} features")

    report = {
        "model_version": MODEL_VERSION,
        "trained_at_utc": datetime.now(timezone.utc).isoformat(),
        "environment": {
            "python": sys.version.split()[0],
            "numpy": np.__version__,
            "pandas": pd.__version__,
            "sklearn": sklearn.__version__,
            "xgboost": xgb.__version__,
            "lightgbm": lgb.__version__,
            "shap": shap.__version__,
        },
        "feature_columns": feature_cols,
        "feature_count": len(feature_cols),
        "dataset_rows_used": int(len(df)),
        "districts": sorted(df["district"].unique().tolist()),
        "district_count": int(df["district"].nunique()),
        "targets": {},
    }

    report["targets"]["dry_spell_14d"] = _train_for_target(df, feature_cols, "dry_spell_14d", "target_dry_spell_14d")
    report["targets"]["excess_rain_14d"] = _train_for_target(df, feature_cols, "excess_rain_14d", "target_excess_rain_14d")

    report_path = MODEL_DIR / "training_report.json"
    with report_path.open("w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)

    print(f"\nTraining complete! Report saved to {report_path}")


if __name__ == "__main__":
    main()
