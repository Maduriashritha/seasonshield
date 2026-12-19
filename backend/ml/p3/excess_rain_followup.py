"""
Phase D: Excess Rainfall Follow-Up Study (strictly 2010-2023; 2024-2025 NEVER LOADED/EVALUATED).

Investigates:
- Unweighted Random Forest (14d and 7d horizons)
- LightGBM (balanced & unweighted) with Platt sigmoid calibration
- 7-day excess rainfall target ([t+1, t+7]: >=1 day >=64.5mm OR cum >=120mm)
- Probability resolution, calibration stability (nested OOF inside 2010-2023),
  and precision/recall trade-offs.

Outputs strictly to backend/models/ml_p3/excess_rain_followup_report.json.
Does NOT promote or modify any production model.
"""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd
from scipy.special import logit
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
from sklearn.pipeline import Pipeline

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "backend"))

from ml.features import _forward_excess_rain_target, build_feature_matrix
from ml.p3.p3_experiments import (
    EXPANDING_FOLDS,
    RANDOM_STATE,
    _add_causal_climatology_anomalies,
    _brier_skill_score,
    _ece,
)

P2_DATA_DIR = REPO / "backend" / "data" / "ml"
P3_DATA_DIR = REPO / "backend" / "data" / "ml_p3"
OUT_DIR = REPO / "backend" / "models" / "ml_p3"


def _add_excess_7d_target(df: pd.DataFrame) -> pd.DataFrame:
    parts = []
    for _, grp in df.groupby("district", sort=False):
        g = grp.sort_values("date").copy()
        g["target_excess_rain_7d"] = _forward_excess_rain_target(
            g["nasa_precip_mm"].to_numpy(dtype=np.float64),
            horizon=7,
            heavy_mm=64.5,
            cum_mm=120.0,
        )
        parts.append(g)
    out = pd.concat(parts, ignore_index=True)
    return out


def _platt_nested_oof_eval(y_oof: np.ndarray, p_oof: np.ndarray, years_oof: np.ndarray) -> dict:
    """Fit Platt sigmoid on folds 1-3 (2016-2021), evaluate strictly on fold 4 (2022-2023)."""
    eps = 1e-6
    tr_m = years_oof <= 2021
    ev_m = years_oof >= 2022
    y_fit, p_fit = y_oof[tr_m], p_oof[tr_m]
    y_ev, p_ev = y_oof[ev_m], p_oof[ev_m]
    prior = float(y_fit.mean())

    z_fit = logit(np.clip(p_fit, eps, 1 - eps)).reshape(-1, 1)
    z_ev = logit(np.clip(p_ev, eps, 1 - eps)).reshape(-1, 1)
    platt = LogisticRegression(C=10.0)
    platt.fit(z_fit, y_fit)
    p_cal = platt.predict_proba(z_ev)[:, 1]

    ece_raw, _ = _ece(y_ev, p_ev, 5)
    ece_cal, _ = _ece(y_ev, p_cal, 5)

    # Threshold trade-offs on fold 4 calibrated probabilities
    tradeoffs = {}
    grid = np.linspace(0.02, 0.70, 69)
    best_f1_t, best_f1 = 0.2, -1.0
    rec50_t, rec50_p = None, -1.0
    prec25_t, prec25_r = None, -1.0
    for t in grid:
        yp = (p_cal >= t).astype(int)
        f1 = f1_score(y_ev, yp, zero_division=0)
        rec = recall_score(y_ev, yp, zero_division=0)
        prec = precision_score(y_ev, yp, zero_division=0)
        if f1 > best_f1:
            best_f1, best_f1_t = float(f1), float(t)
        if rec >= 0.50 and prec > rec50_p:
            rec50_p, rec50_t = float(prec), float(t)
        if prec >= 0.25 and rec > prec25_r:
            prec25_r, prec25_t = float(rec), float(t)

    for label, tv in [("f1_optimal", best_f1_t), ("recall_floor_50", rec50_t), ("precision_floor_25", prec25_t)]:
        if tv is None:
            tradeoffs[label] = None
            continue
        yp = (p_cal >= tv).astype(int)
        tradeoffs[label] = {
            "threshold": round(float(tv), 3),
            "precision": round(float(precision_score(y_ev, yp, zero_division=0)), 4),
            "recall": round(float(recall_score(y_ev, yp, zero_division=0)), 4),
            "f1": round(float(f1_score(y_ev, yp, zero_division=0)), 4),
        }

    return {
        "eval_years": "2022-2023 (nested inside dev set)",
        "raw": {
            "brier": round(float(brier_score_loss(y_ev, p_ev)), 4),
            "bss": round(_brier_skill_score(y_ev, p_ev, prior), 4),
            "ece_5bin": round(ece_raw, 4),
            "mean_pred": round(float(p_ev.mean()), 4),
            "max_pred": round(float(p_ev.max()), 4),
            "unique_probs": int(len(np.unique(np.round(p_ev, 4)))),
        },
        "platt_calibrated": {
            "coef": round(float(platt.coef_[0, 0]), 4),
            "intercept": round(float(platt.intercept_[0]), 4),
            "brier": round(float(brier_score_loss(y_ev, p_cal)), 4),
            "bss": round(_brier_skill_score(y_ev, p_cal, prior), 4),
            "ece_5bin": round(ece_cal, 4),
            "mean_pred": round(float(p_cal.mean()), 4),
            "max_pred": round(float(p_cal.max()), 4),
            "unique_probs": int(len(np.unique(np.round(p_cal, 4)))),
            "pr_auc": round(float(average_precision_score(y_ev, p_cal)), 4),
            "roc_auc": round(float(roc_auc_score(y_ev, p_cal)), 4),
        },
        "threshold_tradeoffs_2022_2023": tradeoffs,
    }


def _make_candidates():
    return {
        "random_forest_unweighted": lambda: Pipeline([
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
        "lightgbm_unweighted": lambda: Pipeline([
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
        "lightgbm_balanced": lambda: Pipeline([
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
                class_weight="balanced",
                n_jobs=-1,
                random_state=RANDOM_STATE,
                verbose=-1,
            )),
        ]),
    }


def main():
    print("=== Phase D: Excess Rainfall Follow-Up (2010-2023 ONLY; 2024-2025 excluded!) ===")
    nasa = pd.read_csv(P2_DATA_DIR / "nasa_power_telangana_12districts_2010_2025.csv")
    om_p3 = pd.read_csv(P3_DATA_DIR / "open_meteo_et0_2010_2025_p3.csv")

    # Immediately discard 2024-2025 before ANY feature engineering or target computation
    nasa_dev = nasa[pd.to_datetime(nasa["date"]).dt.year <= 2023].copy()
    om_dev = om_p3[pd.to_datetime(om_p3["date"]).dt.year <= 2023].copy()
    assert pd.to_datetime(nasa_dev["date"]).dt.year.max() == 2023

    # Build 7d target on full district series BEFORE Kharif filtering
    nasa_dev = _add_excess_7d_target(nasa_dev)
    df, base_cols = build_feature_matrix(nasa_dev, om_dev, None, include_targets=True, kharif_only=True)
    # build_feature_matrix already preserves target_excess_rain_7d from nasa_dev
    if "target_excess_rain_7d" not in df.columns:
        t7 = nasa_dev[["district", "date", "target_excess_rain_7d"]].copy()
        t7["date"] = pd.to_datetime(t7["date"])
        df = df.merge(t7, on=["district", "date"], how="left")
    df, anom_cols = _add_causal_climatology_anomalies(df)
    fcols = base_cols + anom_cols

    # Drop any trailing NaNs in 7d target
    df = df.dropna(subset=["target_excess_rain_7d"]).copy()
    df["target_excess_rain_7d"] = df["target_excess_rain_7d"].astype(int)

    # Confirm 2024-2025 strictly absent
    assert df["year"].max() == 2023

    prev_by_year = (
        df.groupby("year")[["target_excess_rain_14d", "target_excess_rain_7d"]]
        .mean()
        .round(4)
        .to_dict(orient="index")
    )

    results = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "data_scope": "STRICTLY 2010-2023 (2024-2025 completely excluded from load/eval)",
        "expanding_cv_folds": EXPANDING_FOLDS,
        "feature_count": len(fcols),
        "prevalence_by_year_2010_2023": {str(k): v for k, v in prev_by_year.items()},
        "horizons": {},
    }

    builders = _make_candidates()
    for hz_label, tcol in [
        ("excess_rain_14d", "target_excess_rain_14d"),
        ("excess_rain_7d", "target_excess_rain_7d"),
    ]:
        print(f"\n--- Horizon: {hz_label} (overall dev pos_rate={df[tcol].mean():.4f}) ---")
        hz_res = {}
        for mname, builder in builders.items():
            fold_rows = []
            oof_y, oof_p, oof_yr = [], [], []
            for f in EXPANDING_FOLDS:
                tr = df[df["year"] <= f["train_end"]]
                va = df[df["year"].isin(f["val_years"])]
                pipe = builder()
                pipe.fit(tr[fcols], tr[tcol].to_numpy())
                p_va = pipe.predict_proba(va[fcols])[:, 1]
                y_va = va[tcol].to_numpy()
                fold_rows.append({
                    "fold": f["name"],
                    "pr_auc": round(float(average_precision_score(y_va, p_va)), 4),
                    "roc_auc": round(float(roc_auc_score(y_va, p_va)), 4),
                    "brier": round(float(brier_score_loss(y_va, p_va)), 4),
                    "bss": round(_brier_skill_score(y_va, p_va, float(tr[tcol].mean())), 4),
                    "unique_probs": int(len(np.unique(np.round(p_va, 4)))),
                })
                oof_y.append(y_va)
                oof_p.append(p_va)
                oof_yr.append(va["year"].to_numpy())

            y_all = np.concatenate(oof_y)
            p_all = np.concatenate(oof_p)
            yr_all = np.concatenate(oof_yr)
            prs = [r["pr_auc"] for r in fold_rows]
            briers = [r["brier"] for r in fold_rows]
            bsss = [r["bss"] for r in fold_rows]
            stab = float(np.mean(prs) - 0.5 * np.std(prs))
            platt_audit = _platt_nested_oof_eval(y_all, p_all, yr_all)

            hz_res[mname] = {
                "mean_pr_auc": round(float(np.mean(prs)), 4),
                "std_pr_auc": round(float(np.std(prs)), 4),
                "stability_score": round(stab, 4),
                "mean_brier": round(float(np.mean(briers)), 4),
                "mean_bss": round(float(np.mean(bsss)), 4),
                "oof_unique_probs": int(len(np.unique(np.round(p_all, 4)))),
                "folds": fold_rows,
                "platt_calibration_audit": platt_audit,
            }
            print(
                f"  {mname:26s} | mean_PR={np.mean(prs):.4f}±{np.std(prs):.4f} stab={stab:.4f} "
                f"| Brier={np.mean(briers):.4f} BSS={np.mean(bsss):.4f} uniq={hz_res[mname]['oof_unique_probs']:4d} "
                f"| Platt_22_23 Brier={platt_audit['platt_calibrated']['brier']:.4f} ECE={platt_audit['platt_calibrated']['ece_5bin']:.4f}"
            )
        results["horizons"][hz_label] = hz_res

    out_path = OUT_DIR / "excess_rain_followup_report.json"
    out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\nSaved follow-up report -> {out_path}")


if __name__ == "__main__":
    main()
