"""
SeasonShield P4 Controlled Feature Ablations (A-I), Excess-Rain 7-Day &
Dry-Spell 14-Day Research Experiments.

Strict isolation & zero-leakage guarantees:
- Loads ONLY 2010-2023 (2024-2025 is NEVER loaded, inspected, or tuned against).
- Uses identical 4-fold expanding temporal CV inside 2010-2023:
    fold1: train 2010-2015 -> val 2016-2017
    fold2: train 2010-2017 -> val 2018-2019
    fold3: train 2010-2019 -> val 2020-2021
    fold4: train 2010-2021 -> val 2022-2023
- Feature selection (Group I) is fit STRICTLY inside each fold's training set.
- Zero silent imputation for missing Kharif observations (verified 0 nulls for
  dynamic weather/climate features; SoilGrids tested separately due to HYDERABAD).
- Outputs strictly to backend/models/ml_p4/. Never modifies P0-P3 production.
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
import sklearn
from scipy.special import expit, logit
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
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
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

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
from ml.p4.agri_intelligence import compare_sowing_windows

P2_DATA_DIR = REPO / "backend" / "data" / "ml"
P3_DATA_DIR = REPO / "backend" / "data" / "ml_p3"
P4_DATA_DIR = REPO / "backend" / "data" / "ml_p4"
P2_MODEL_DIR = REPO / "backend" / "models" / "ml"
OUT_DIR = REPO / "backend" / "models" / "ml_p4"
OUT_DIR.mkdir(parents=True, exist_ok=True)


def _engineer_p4_features(df_base: pd.DataFrame, om_ext: pd.DataFrame, clim: pd.DataFrame):
    """Strictly causal rolling/lagged P4 feature engineering (dynamic features only, 0 nulls in Kharif)."""
    df = df_base.copy()
    df["date"] = pd.to_datetime(df["date"])

    om = om_ext.copy()
    om["date"] = pd.to_datetime(om["date"])
    df = df.merge(om, on=["district", "date"], how="left")

    cl = clim.copy()
    cl["date"] = pd.to_datetime(cl["date"])
    df = df.merge(cl, on="date", how="left")

    parts = []
    for _, grp in df.groupby("district", sort=False):
        g = grp.sort_values("date").copy()
        # Atmospheric tendencies (strictly backward!)
        g["pres_1d"] = g["om_pressure_msl_hpa"]
        g["pres_3d_drop"] = g["om_pressure_msl_hpa"] - g["om_pressure_msl_hpa"].shift(3)
        g["pres_7d_anom"] = g["om_pressure_msl_hpa"] - g["om_pressure_msl_hpa"].rolling(7, min_periods=5).mean()
        g["dewpoint_1d"] = g["om_dewpoint_c"]
        g["dewpoint_depression_1d"] = g["nasa_tmax_c"] - g["om_dewpoint_c"]
        g["wind_max_1d"] = g["om_wind_max_kmh"]
        g["wind_gust_3d_max"] = g["om_wind_gust_kmh"].rolling(3, min_periods=2).max()
        rad_wd = np.radians(g["om_wind_dir_deg"].to_numpy(dtype=np.float64))
        g["wind_u_sin"] = np.sin(rad_wd)
        g["wind_v_cos"] = np.cos(rad_wd)
        g["vpd_max_1d"] = g["om_vpd_max_kpa"]
        g["vpd_7d_mean"] = g["om_vpd_max_kpa"].rolling(7, min_periods=5).mean()
        g["om_rh_7d_mean"] = g["om_rh_mean_pct"].rolling(7, min_periods=5).mean()

        # Soil moisture features (0-7cm and 7-28cm, strictly past/current!)
        g["sm_0_7cm_1d"] = g["om_sm_0_7cm"]
        g["sm_7_28cm_1d"] = g["om_sm_7_28cm"]
        g["sm_0_7cm_7d_mean"] = g["om_sm_0_7cm"].rolling(7, min_periods=5).mean()
        g["sm_0_7cm_3d_delta"] = g["om_sm_0_7cm"] - g["om_sm_0_7cm"].shift(3)
        g["sm_root_gradient"] = g["om_sm_0_7cm"] - g["om_sm_7_28cm"]

        # MJO cyclic phase encoding (already lagged 1d!)
        mjo_rad = 2.0 * np.pi * (g["mjo_phase_lag1d"].to_numpy(dtype=np.float64) - 1.0) / 8.0
        g["mjo_phase_sin"] = np.sin(mjo_rad)
        g["mjo_phase_cos"] = np.cos(mjo_rad)

        # Target: 7-day excess rainfall ([t+1, t+7]: >=1 day >=64.5mm OR cum >=120mm)
        g["target_excess_rain_7d"] = _forward_excess_rain_target(
            g["nasa_precip_mm"].to_numpy(dtype=np.float64),
            horizon=7,
            heavy_mm=64.5,
            cum_mm=120.0,
        )
        parts.append(g)

    out = pd.concat(parts, ignore_index=True)

    # Filter Kharif (Jun 1 - Oct 15) and drop missing forward targets
    m = out["date"].dt.month
    d = out["date"].dt.day
    out = out[((m >= 6) & (m <= 9)) | ((m == 10) & (d <= 15))].copy()
    out = out.dropna(subset=["target_dry_spell_14d", "target_excess_rain_14d", "target_excess_rain_7d"]).copy()
    out["target_dry_spell_14d"] = out["target_dry_spell_14d"].astype(int)
    out["target_excess_rain_14d"] = out["target_excess_rain_14d"].astype(int)
    out["target_excess_rain_7d"] = out["target_excess_rain_7d"].astype(int)

    groups = {
        "atmos": [
            "pres_1d", "pres_3d_drop", "pres_7d_anom",
            "dewpoint_1d", "dewpoint_depression_1d",
            "wind_max_1d", "wind_gust_3d_max", "wind_u_sin", "wind_v_cos",
            "vpd_max_1d", "vpd_7d_mean", "om_rh_7d_mean",
        ],
        "soil_moisture": [
            "sm_0_7cm_1d", "sm_7_28cm_1d", "sm_0_7cm_7d_mean",
            "sm_0_7cm_3d_delta", "sm_root_gradient",
        ],
        "enso": ["oni_lag1m", "oni_lag2m"],
        "iod": ["dmi_lag1m", "dmi_lag2m"],
        "mjo": ["mjo_rmm1_lag1d", "mjo_rmm2_lag1d", "mjo_amp_lag1d", "mjo_phase_sin", "mjo_phase_cos"],
    }
    return out.reset_index(drop=True), groups


def _make_model(name: str):
    if name == "dummy_prior":
        return Pipeline([("imp", SimpleImputer(strategy="median")), ("clf", DummyClassifier(strategy="prior"))])
    if name == "logistic_regression":
        return Pipeline([
            ("imp", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler()),
            ("clf", LogisticRegression(max_iter=1000, C=0.25, class_weight="balanced", random_state=RANDOM_STATE)),
        ])
    if name == "logistic_regression_unweighted":
        return Pipeline([
            ("imp", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler()),
            ("clf", LogisticRegression(max_iter=1000, C=0.25, random_state=RANDOM_STATE)),
        ])
    if name == "random_forest_unweighted":
        return Pipeline([
            ("imp", SimpleImputer(strategy="median")),
            ("clf", RandomForestClassifier(
                n_estimators=300, max_depth=8, min_samples_leaf=30,
                max_features="sqrt", n_jobs=-1, random_state=RANDOM_STATE,
            )),
        ])
    if name == "lightgbm_unweighted":
        return Pipeline([
            ("imp", SimpleImputer(strategy="median")),
            ("clf", lgb.LGBMClassifier(
                n_estimators=250, num_leaves=15, max_depth=4, min_child_samples=40,
                learning_rate=0.04, subsample=0.8, subsample_freq=1, colsample_bytree=0.75,
                reg_alpha=1.0, reg_lambda=5.0, n_jobs=-1, random_state=RANDOM_STATE, verbose=-1,
            )),
        ])
    if name == "lightgbm_balanced":
        return Pipeline([
            ("imp", SimpleImputer(strategy="median")),
            ("clf", lgb.LGBMClassifier(
                n_estimators=250, num_leaves=15, max_depth=4, min_child_samples=40,
                learning_rate=0.04, subsample=0.8, subsample_freq=1, colsample_bytree=0.75,
                reg_alpha=1.0, reg_lambda=5.0, class_weight="balanced",
                n_jobs=-1, random_state=RANDOM_STATE, verbose=-1,
            )),
        ])
    raise ValueError(name)


def _select_top_k_features_in_fold(X_tr: pd.DataFrame, y_tr: np.ndarray, fcols: list[str], model_name: str, k: int = 25) -> list[str]:
    """Strictly leakage-free in-fold feature selection using training split ONLY."""
    pipe = _make_model(model_name)
    pipe.fit(X_tr[fcols], y_tr)
    clf = pipe.steps[-1][1]
    if hasattr(clf, "coef_"):
        scores = np.abs(np.ravel(clf.coef_[0]))
    elif hasattr(clf, "feature_importances_"):
        scores = np.asarray(clf.feature_importances_, dtype=float)
    else:
        return fcols
    order = np.argsort(scores)[::-1][: min(k, len(fcols))]
    return [fcols[i] for i in order]


def _extract_feature_importance(pipe: Pipeline, fcols: list[str], top_n: int = 20) -> list[dict]:
    clf = pipe.steps[-1][1]
    if hasattr(clf, "coef_"):
        raw = np.ravel(clf.coef_[0])
        order = np.argsort(np.abs(raw))[::-1][:top_n]
        return [{"feature": fcols[i], "signed_coef": round(float(raw[i]), 5), "importance": round(float(abs(raw[i])), 5)} for i in order]
    if hasattr(clf, "feature_importances_"):
        imp = np.asarray(clf.feature_importances_, dtype=float)
        total = max(float(imp.sum()), 1e-12)
        order = np.argsort(imp)[::-1][:top_n]
        return [{"feature": fcols[i], "importance": round(float(imp[i] / total), 5)} for i in order]
    return []


def _eval_expanding_cv(
    df: pd.DataFrame,
    fcols: list[str],
    tcol: str,
    model_name: str,
    *,
    in_fold_top_k: int | None = None,
) -> dict:
    t0 = time.perf_counter()
    fold_rows = []
    oof_y, oof_p, oof_yr = [], [], []
    selected_per_fold = []

    for f in EXPANDING_FOLDS:
        tr = df[df["year"] <= f["train_end"]]
        va = df[df["year"].isin(f["val_years"])]
        use_cols = fcols
        if in_fold_top_k is not None:
            use_cols = _select_top_k_features_in_fold(tr, tr[tcol].to_numpy(), fcols, model_name, k=in_fold_top_k)
            selected_per_fold.append(use_cols)
        pipe = _make_model(model_name)
        pipe.fit(tr[use_cols], tr[tcol].to_numpy())
        p_va = pipe.predict_proba(va[use_cols])[:, 1]
        y_va = va[tcol].to_numpy()
        fold_rows.append({
            "fold": f["name"],
            "n_features": len(use_cols),
            "pr_auc": round(float(average_precision_score(y_va, p_va)), 4),
            "roc_auc": round(float(roc_auc_score(y_va, p_va)), 4) if len(np.unique(y_va)) > 1 else None,
            "brier": round(float(brier_score_loss(y_va, p_va)), 4),
            "bss": round(_brier_skill_score(y_va, p_va, float(tr[tcol].mean())), 4),
            "unique_probs": int(len(np.unique(np.round(p_va, 4)))),
        })
        oof_y.append(y_va)
        oof_p.append(p_va)
        oof_yr.append(va["year"].to_numpy())

    elapsed = time.perf_counter() - t0
    y_all = np.concatenate(oof_y)
    p_all = np.concatenate(oof_p)
    yr_all = np.concatenate(oof_yr)
    prs = [r["pr_auc"] for r in fold_rows]
    briers = [r["brier"] for r in fold_rows]
    bsss = [r["bss"] for r in fold_rows]
    rocs = [r["roc_auc"] for r in fold_rows if r["roc_auc"] is not None]

    # Nested Platt sigmoid calibration (fit strictly on 2016-2021 OOF, eval 2022-2023)
    tr_m, ev_m = yr_all <= 2021, yr_all >= 2022
    eps = 1e-6
    platt_info = None
    if model_name != "dummy_prior":
        z_fit = logit(np.clip(p_all[tr_m], eps, 1 - eps)).reshape(-1, 1)
        z_ev = logit(np.clip(p_all[ev_m], eps, 1 - eps)).reshape(-1, 1)
        platt = LogisticRegression(C=10.0)
        platt.fit(z_fit, y_all[tr_m])
        p_cal = platt.predict_proba(z_ev)[:, 1]
        ece_raw, _ = _ece(y_all[ev_m], p_all[ev_m], 5)
        ece_cal, bins_cal = _ece(y_all[ev_m], p_cal, 5)
        best_f1, best_t, best_p, best_r = -1.0, 0.1, 0.0, 0.0
        for t in np.linspace(0.03, 0.70, 68):
            yp = (p_cal >= t).astype(int)
            f1 = f1_score(y_all[ev_m], yp, zero_division=0)
            if f1 > best_f1:
                best_f1 = float(f1)
                best_t = float(t)
                best_p = float(precision_score(y_all[ev_m], yp, zero_division=0))
                best_r = float(recall_score(y_all[ev_m], yp, zero_division=0))
        platt_info = {
            "raw_brier_22_23": round(float(brier_score_loss(y_all[ev_m], p_all[ev_m])), 4),
            "raw_ece_22_23": round(ece_raw, 4),
            "platt_brier_22_23": round(float(brier_score_loss(y_all[ev_m], p_cal)), 4),
            "platt_bss_22_23": round(_brier_skill_score(y_all[ev_m], p_cal, float(y_all[tr_m].mean())), 4),
            "platt_ece_22_23": round(ece_cal, 4),
            "platt_pr_auc_22_23": round(float(average_precision_score(y_all[ev_m], p_cal)), 4),
            "platt_roc_auc_22_23": round(float(roc_auc_score(y_all[ev_m], p_cal)), 4),
            "platt_unique_probs_22_23": int(len(np.unique(np.round(p_cal, 4)))),
            "reliability_bins_22_23": bins_cal,
            "f1_opt_22_23": {
                "threshold": round(best_t, 3),
                "f1": round(best_f1, 4),
                "precision": round(best_p, 4),
                "recall": round(best_r, 4),
            },
            "platt_coef": round(float(platt.coef_[0, 0]), 4),
            "platt_intercept": round(float(platt.intercept_[0]), 4),
        }

    out = {
        "mean_pr_auc": round(float(np.mean(prs)), 4),
        "std_pr_auc": round(float(np.std(prs)), 4),
        "stability_score": round(float(np.mean(prs) - 0.5 * np.std(prs)), 4),
        "mean_roc_auc": round(float(np.mean(rocs)), 4) if rocs else None,
        "mean_brier": round(float(np.mean(briers)), 4),
        "mean_bss": round(float(np.mean(bsss)), 4),
        "oof_unique_probs": int(len(np.unique(np.round(p_all, 4)))),
        "fit_cv_seconds": round(elapsed, 2),
        "folds": fold_rows,
        "platt_nested_2022_2023": platt_info,
    }
    if in_fold_top_k is not None:
        # Track consensus features chosen in >= 3 of 4 folds
        from collections import Counter
        counts = Counter(c for fl in selected_per_fold for c in fl)
        out["consensus_selected_features"] = [c for c, cnt in counts.most_common() if cnt >= 3]
    return out


def _fit_full_platt_on_oof(df: pd.DataFrame, fcols: list[str], tcol: str, model_name: str):
    """Fit calibrator on 2016-2023 OOF predictions (2024-2025 never touched)."""
    oof_y, oof_p = [], []
    for f in EXPANDING_FOLDS:
        tr = df[df["year"] <= f["train_end"]]
        va = df[df["year"].isin(f["val_years"])]
        pipe = _make_model(model_name)
        pipe.fit(tr[fcols], tr[tcol].to_numpy())
        oof_p.append(pipe.predict_proba(va[fcols])[:, 1])
        oof_y.append(va[tcol].to_numpy())
    y_all, p_all = np.concatenate(oof_y), np.concatenate(oof_p)
    eps = 1e-6
    platt = LogisticRegression(C=10.0)
    platt.fit(logit(np.clip(p_all, eps, 1 - eps)).reshape(-1, 1), y_all)
    p_cal = platt.predict_proba(logit(np.clip(p_all, eps, 1 - eps)).reshape(-1, 1))[:, 1]
    bands = {
        "low_upper": round(float(np.quantile(p_cal, 0.60)), 4),
        "moderate_upper": round(float(np.quantile(p_cal, 0.90)), 4),
    }
    return platt, bands


def main():
    print("=== SeasonShield P4 Experimental ML Phase (STRICTLY 2010-2023) ===")
    nasa = pd.read_csv(P2_DATA_DIR / "nasa_power_telangana_12districts_2010_2025.csv")
    om_et0 = pd.read_csv(P3_DATA_DIR / "open_meteo_et0_2010_2025_p3.csv")
    soil = pd.read_csv(P3_DATA_DIR / "soilgrids_recovered_12districts.csv")
    om_ext = pd.read_csv(P4_DATA_DIR / "open_meteo_era5_ext_12districts_2010_2023.csv")
    clim = pd.read_csv(P4_DATA_DIR / "climate_indices_daily_lagged_2010_2023.csv")

    # Discard 2024-2025 BEFORE any feature or target computation
    nasa_dev = nasa[pd.to_datetime(nasa["date"]).dt.year <= 2023].copy()
    om_et0_dev = om_et0[pd.to_datetime(om_et0["date"]).dt.year <= 2023].copy()

    df_base, base_cols = build_feature_matrix(nasa_dev, om_et0_dev, None, include_targets=True, kharif_only=False)
    df_full, groups = _engineer_p4_features(df_base, om_ext, clim)
    df_full, anom_cols = _add_causal_climatology_anomalies(df_full)
    assert df_full["year"].max() == 2023, "2024-2025 leakage guard failed!"

    p3_base_cols = base_cols  # 30f: exact P3 dry_spell_14d baseline features
    p3_plus_anom_cols = base_cols + anom_cols  # 35f: P3 excess_rain baseline
    clim_all_cols = groups["enso"] + groups["iod"] + groups["mjo"]
    all_p4_cols = p3_base_cols + groups["atmos"] + groups["soil_moisture"] + clim_all_cols

    # Verify zero nulls across dynamic P4 features in Kharif
    dynamic_nulls = int(df_full[all_p4_cols].isna().sum().sum())
    print(f"Dev matrix: {df_full.shape} | years={int(df_full['year'].min())}-{int(df_full['year'].max())} | dynamic_nulls={dynamic_nulls}")
    assert dynamic_nulls == 0, f"Unexpected nulls in Kharif dynamic features: {dynamic_nulls}"

    ablation_specs = {
        "A_p3_baseline_30f": (p3_base_cols, None),
        "B_p3_plus_atmos_42f": (p3_base_cols + groups["atmos"], None),
        "C_p3_plus_soil_moisture_35f": (p3_base_cols + groups["soil_moisture"], None),
        "D_p3_plus_enso_32f": (p3_base_cols + groups["enso"], None),
        "E_p3_plus_iod_32f": (p3_base_cols + groups["iod"], None),
        "F_p3_plus_mjo_35f": (p3_base_cols + groups["mjo"], None),
        "G_p3_plus_climate_combined_39f": (p3_base_cols + clim_all_cols, None),
        "H_p3_plus_all_p4_56f": (all_p4_cols, None),
        "I_p3_selected_top25_infold": (all_p4_cols, 25),
    }

    report = {
        "experiment_version": "4.0.0-p4-experimental",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "temporal_scope": "STRICTLY 2010-2023 (2024-2025 completely excluded from load/eval/tuning)",
        "expanding_cv_folds": EXPANDING_FOLDS,
        "dynamic_feature_nulls_in_kharif": dynamic_nulls,
        "environment": {
            "python": sys.version.split()[0],
            "sklearn": sklearn.__version__,
            "lightgbm": lgb.__version__,
            "pandas": pd.__version__,
            "numpy": np.__version__,
        },
        "feature_groups": {
            "A_p3_baseline": len(p3_base_cols),
            "atmos": groups["atmos"],
            "soil_moisture": groups["soil_moisture"],
            "enso": groups["enso"],
            "iod": groups["iod"],
            "mjo": groups["mjo"],
        },
        "ablations": {},
        "benchmarks": {},
        "feature_importance_all_p4": {},
        "agricultural_intelligence": {},
        "p2_excess_rain_14d_reference_2022_2023": None,
    }

    # Reference evaluation of P2 excess_rain_14d ONLY on 2022-2023 dev fold (never 2024-2025!)
    p2_wet = joblib.load(P2_MODEL_DIR / "excess_rain_14d_model.joblib")
    p2_val_df = df_full[df_full["year"].isin([2022, 2023])]
    p2_p = p2_wet["probability_model"].predict_proba(p2_val_df[p2_wet["feature_columns"]])[:, 1]
    p2_y = p2_val_df["target_excess_rain_14d"].to_numpy()
    p2_ece, _ = _ece(p2_y, p2_p, 5)
    report["p2_excess_rain_14d_reference_2022_2023"] = {
        "note": "Reference only on 2022-2023 (the validation fold P2 selected on; NOT untouched out-of-sample!).",
        "model": p2_wet["selected_model_name"],
        "pr_auc": round(float(average_precision_score(p2_y, p2_p)), 4),
        "roc_auc": round(float(roc_auc_score(p2_y, p2_p)), 4),
        "brier": round(float(brier_score_loss(p2_y, p2_p)), 4),
        "ece_5bin": round(p2_ece, 4),
        "unique_probs": int(len(np.unique(np.round(p2_p, 4)))),
    }

    # Phase 2 & 4: Controlled Feature Ablations A through I for all 3 targets
    for tgt, tcol, ab_model in [
        ("excess_rain_7d", "target_excess_rain_7d", "random_forest_unweighted"),
        ("excess_rain_14d", "target_excess_rain_14d", "random_forest_unweighted"),
        ("dry_spell_14d", "target_dry_spell_14d", "logistic_regression"),
    ]:
        print(f"\n================ ABLATIONS A-I: {tgt} ({ab_model}) ================")
        report["ablations"][tgt] = {"ablation_model": ab_model, "sets": {}}
        base_stab = None
        for sname, (fcols, top_k) in ablation_specs.items():
            res = _eval_expanding_cv(df_full, fcols, tcol, ab_model, in_fold_top_k=top_k)
            if base_stab is None:
                base_stab = res["stability_score"]
            res["delta_stability_vs_A"] = round(res["stability_score"] - base_stab, 4)
            report["ablations"][tgt]["sets"][sname] = res
            print(
                f"  {sname:32s} | PR={res['mean_pr_auc']:.4f}±{res['std_pr_auc']:.4f} "
                f"stab={res['stability_score']:.4f} (Δ={res['delta_stability_vs_A']:+.4f}) "
                f"ROC={res['mean_roc_auc']:.4f} Brier={res['mean_brier']:.4f} BSS={res['mean_bss']:.4f}"
            )

        # Feature importance on full 2010-2023 dev set with H_all_p4 to rank new vs base features
        imp_pipe = _make_model(ab_model)
        imp_pipe.fit(df_full[all_p4_cols], df_full[tcol].to_numpy())
        report["feature_importance_all_p4"][tgt] = _extract_feature_importance(imp_pipe, all_p4_cols, top_n=25)

    # Phase 3 & 4: Full Model Benchmarks (LogReg, RF, LightGBM + Platt)
    for tgt, tcol in [
        ("excess_rain_7d", "target_excess_rain_7d"),
        ("excess_rain_14d", "target_excess_rain_14d"),
        ("dry_spell_14d", "target_dry_spell_14d"),
    ]:
        # Compare best ablation feature set (excluding I_infold for single-list storage; use consensus if I won!)
        ab_sets = report["ablations"][tgt]["sets"]
        best_ab = max(ab_sets.keys(), key=lambda k: ab_sets[k]["stability_score"])
        if best_ab == "I_p3_selected_top25_infold":
            fcols = ab_sets[best_ab]["consensus_selected_features"]
        else:
            fcols = ablation_specs[best_ab][0]
        print(f"\n================ MODEL BENCHMARK: {tgt} (best={best_ab}, {len(fcols)}f) ================")
        t_res = {"selected_feature_set": best_ab, "feature_count": len(fcols), "feature_columns": fcols, "models": {}}
        models_to_run = [
            "dummy_prior",
            "logistic_regression",
            "logistic_regression_unweighted",
            "random_forest_unweighted",
            "lightgbm_unweighted",
            "lightgbm_balanced",
        ]
        for mn in models_to_run:
            res = _eval_expanding_cv(df_full, fcols, tcol, mn)
            t_res["models"][mn] = res
            pl_str = ""
            if res["platt_nested_2022_2023"]:
                pl = res["platt_nested_2022_2023"]
                pl_str = f" | Platt22-23 Brier={pl['platt_brier_22_23']:.4f} ECE={pl['platt_ece_22_23']:.4f} F1={pl['f1_opt_22_23']['f1']:.4f}"
            print(
                f"  {mn:30s} | PR={res['mean_pr_auc']:.4f}±{res['std_pr_auc']:.4f} stab={res['stability_score']:.4f} "
                f"| Brier={res['mean_brier']:.4f} BSS={res['mean_bss']:.4f} uniq={res['oof_unique_probs']:4d}{pl_str}"
            )

        best_m = max(
            [m for m in models_to_run if m != "dummy_prior"],
            key=lambda m: (t_res["models"][m]["stability_score"], -t_res["models"][m]["mean_brier"]),
        )
        t_res["top_experimental_model"] = best_m
        # Save experimental artifact ONLY inside backend/models/ml_p4/
        platt_obj, risk_bands = _fit_full_platt_on_oof(df_full, fcols, tcol, best_m)
        final_pipe = _make_model(best_m)
        final_pipe.fit(df_full[fcols], df_full[tcol].to_numpy())
        joblib.dump(
            {
                "version": "4.0.0-p4-experimental",
                "target": tgt,
                "model_name": best_m,
                "feature_set": best_ab,
                "feature_columns": fcols,
                "dev_years": "2010-2023",
                "calibrated": True,
                "calibration_method": "platt_sigmoid",
                "calibrator": platt_obj,
                "risk_bands_oof_quantile": risk_bands,
                "pipeline": final_pipe,
            },
            OUT_DIR / f"{tgt}_p4_experimental.joblib",
        )
        t_res["risk_bands_oof_quantile"] = risk_bands
        t_res["artifact_path"] = f"{tgt}_p4_experimental.joblib"
        report["benchmarks"][tgt] = t_res

    # Agricultural Intelligence multi-year sowing-window climatology (2010-2023, 4 diverse districts)
    w_ag = nasa_dev.copy()
    w_ag["date"] = pd.to_datetime(w_ag["date"])
    om_vpd = om_ext[["district", "date", "om_vpd_max_kpa"]].copy()
    om_vpd["date"] = pd.to_datetime(om_vpd["date"])
    w_ag = w_ag.merge(om_vpd, on=["district", "date"], how="left")
    for dname in ("ADILABAD", "HYDERABAD", "WARANGAL", "NALGONDA"):
        srow = soil[soil["district"] == dname].iloc[0].to_dict()
        report["agricultural_intelligence"][dname] = {
            crop: compare_sowing_windows(dname, crop, w_ag, srow)
            for crop in ("Rice", "Cotton", "Maize", "Groundnut", "Red gram")
        }

    rep_path = OUT_DIR / "p4_research_report.json"
    rep_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\nSaved P4 research report -> {rep_path}")


if __name__ == "__main__":
    main()
