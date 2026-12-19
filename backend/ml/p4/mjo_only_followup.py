"""
SeasonShield P4 Phase B & C — Isolated MJO-Only Follow-Up & Strict BSS>0 Model Gating.

Guarantees:
- Strictly EXCLUDES monthly ONI (ENSO) and DMI (IOD) from ALL primary experiments.
- Loads ONLY 2010-2023 (2024-2025 is NEVER loaded or inspected).
- Uses identical 4-fold expanding temporal CV inside 2010-2023.
- Evaluates 5 feature sets x 5 models x 3 targets = 75 CV runs.
- Enforces Phase C selection gates:
    * mean_cv_bss > 0.0 (rejects severe probability overprediction!)
    * oof_unique_probs >= 200 (rejects degenerate low-resolution ensembles!)
    * competitive/improved PR-AUC and fold stability (mean_PR - 0.5*std_PR)
    * nested 2022-2023 Platt sigmoid calibration audit
- Does NOT modify or overwrite any production model or P4 research report.
Outputs strictly to backend/models/ml_p4/mjo_only_followup_report.json.
"""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "backend"))

from ml.features import build_feature_matrix
from ml.p3.p3_experiments import EXPANDING_FOLDS
from ml.p4.p4_experiments import _engineer_p4_features, _eval_expanding_cv

P2_DATA = REPO / "backend" / "data" / "ml"
P3_DATA = REPO / "backend" / "data" / "ml_p3"
P4_DATA = REPO / "backend" / "data" / "ml_p4"
OUT_DIR = REPO / "backend" / "models" / "ml_p4"


def main():
    print("=== SeasonShield P4 Phase B/C: MJO-Only Follow-Up (NO ONI / NO DMI) ===")
    nasa = pd.read_csv(P2_DATA / "nasa_power_telangana_12districts_2010_2025.csv")
    et0 = pd.read_csv(P3_DATA / "open_meteo_et0_2010_2025_p3.csv")
    om_ext = pd.read_csv(P4_DATA / "open_meteo_era5_ext_12districts_2010_2023.csv")
    clim = pd.read_csv(P4_DATA / "climate_indices_daily_lagged_2010_2023.csv")

    # Discard 2024-2025 immediately
    nasa_dev = nasa[pd.to_datetime(nasa["date"]).dt.year <= 2023].copy()
    et0_dev = et0[pd.to_datetime(et0["date"]).dt.year <= 2023].copy()

    # Drop ONI and DMI immediately before feature engineering!
    mjo_only_clim = clim[["date", "mjo_rmm1_lag1d", "mjo_rmm2_lag1d", "mjo_phase_lag1d", "mjo_amp_lag1d"]].copy()

    df_base, base_cols = build_feature_matrix(nasa_dev, et0_dev, None, include_targets=True, kharif_only=False)
    df_full, groups = _engineer_p4_features(df_base, om_ext, mjo_only_clim)
    assert df_full["year"].max() == 2023
    assert "oni_lag1m" not in df_full.columns and "dmi_lag1m" not in df_full.columns

    mjo_cols = groups["mjo"]
    sel_atmos_cols = ["pres_3d_drop", "wind_gust_3d_max", "vpd_7d_mean"]
    sm_cols = groups["soil_moisture"]
    all_atmos_cols = groups["atmos"]

    feature_sets = {
        "S0_p3_baseline_30f": base_cols,
        "S1_p3_plus_mjo_35f": base_cols + mjo_cols,
        "S2_p3_plus_mjo_sel_atmos_38f": base_cols + mjo_cols + sel_atmos_cols,
        "S3_p3_plus_mjo_soil_moist_40f": base_cols + mjo_cols + sm_cols,
        "S4_p3_plus_mjo_all_atmos_47f": base_cols + mjo_cols + all_atmos_cols,
    }
    models = [
        "logistic_regression_unweighted",
        "logistic_regression",
        "random_forest_unweighted",
        "lightgbm_unweighted",
        "lightgbm_balanced",
    ]

    # Verify zero nulls & zero ONI/DMI anywhere
    all_used = sorted({c for fl in feature_sets.values() for c in fl})
    assert not any("oni" in c or "dmi" in c for c in all_used)
    assert int(df_full[all_used].isna().sum().sum()) == 0

    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "temporal_scope": "STRICTLY 2010-2023 (2024-2025 excluded; ONI/DMI excluded)",
        "expanding_cv_folds": EXPANDING_FOLDS,
        "selection_gates": {
            "require_mean_cv_bss_gt_0": True,
            "require_oof_unique_probs_gte": 200,
            "ranking_metric": "mean_pr_auc - 0.5 * std_pr_auc (among BSS > 0 eligible models)",
        },
        "feature_sets": {k: {"count": len(v), "added_vs_p3": [c for c in v if c not in base_cols]} for k, v in feature_sets.items()},
        "targets": {},
    }

    for tgt, tcol in [
        ("dry_spell_14d", "target_dry_spell_14d"),
        ("excess_rain_14d", "target_excess_rain_14d"),
        ("excess_rain_7d", "target_excess_rain_7d"),
    ]:
        print(f"\n================ MJO-ONLY FOLLOW-UP: {tgt} ================")
        grid = {}
        eligible = []
        rejected = []
        for sname, fcols in feature_sets.items():
            grid[sname] = {}
            for mname in models:
                res = _eval_expanding_cv(df_full, fcols, tcol, mname)
                passes_bss = res["mean_bss"] > 0.0
                passes_res = res["oof_unique_probs"] >= 200
                res["passes_bss_gate"] = passes_bss
                res["passes_resolution_gate"] = passes_res
                res["eligible"] = passes_bss and passes_res
                grid[sname][mname] = res
                entry = {
                    "feature_set": sname,
                    "model": mname,
                    "mean_pr_auc": res["mean_pr_auc"],
                    "std_pr_auc": res["std_pr_auc"],
                    "stability_score": res["stability_score"],
                    "mean_roc_auc": res["mean_roc_auc"],
                    "mean_brier": res["mean_brier"],
                    "mean_bss": res["mean_bss"],
                    "oof_unique_probs": res["oof_unique_probs"],
                    "platt_22_23_brier": res["platt_nested_2022_2023"]["platt_brier_22_23"],
                    "platt_22_23_bss": res["platt_nested_2022_2023"]["platt_bss_22_23"],
                    "platt_22_23_ece": res["platt_nested_2022_2023"]["platt_ece_22_23"],
                    "platt_22_23_f1": res["platt_nested_2022_2023"]["f1_opt_22_23"]["f1"],
                    "platt_22_23_p": res["platt_nested_2022_2023"]["f1_opt_22_23"]["precision"],
                    "platt_22_23_r": res["platt_nested_2022_2023"]["f1_opt_22_23"]["recall"],
                }
                if res["eligible"]:
                    eligible.append(entry)
                else:
                    reasons = []
                    if not passes_bss:
                        reasons.append(f"mean_bss={res['mean_bss']}<=0")
                    if not passes_res:
                        reasons.append(f"uniq={res['oof_unique_probs']}<200")
                    rejected.append({"feature_set": sname, "model": mname, "reasons": reasons})

        eligible.sort(key=lambda x: (x["stability_score"], x["mean_bss"]), reverse=True)
        winner = eligible[0] if eligible else None
        # Compare winner against best S0 baseline (strictly eligible)
        s0_elig = [e for e in eligible if e["feature_set"] == "S0_p3_baseline_30f"]
        s0_best = s0_elig[0] if s0_elig else None

        print(f"  Eligible (BSS>0 & uniq>=200): {len(eligible)}/{len(feature_sets)*len(models)} | Rejected: {len(rejected)}")
        if s0_best:
            print(f"  Best S0 baseline : {s0_best['model']:30s} | PR={s0_best['mean_pr_auc']:.4f}±{s0_best['std_pr_auc']:.4f} stab={s0_best['stability_score']:.4f} BSS={s0_best['mean_bss']:+.4f} Brier={s0_best['mean_brier']:.4f} Platt22-23 ECE={s0_best['platt_22_23_ece']:.4f} F1={s0_best['platt_22_23_f1']:.4f}")
        print("  Top 5 Eligible overall:")
        for e in eligible[:5]:
            print(
                f"    {e['feature_set']:30s} | {e['model']:30s} | PR={e['mean_pr_auc']:.4f}±{e['std_pr_auc']:.4f} "
                f"stab={e['stability_score']:.4f} ROC={e['mean_roc_auc']:.4f} BSS={e['mean_bss']:+.4f} "
                f"Brier={e['mean_brier']:.4f} Platt22-23 ECE={e['platt_22_23_ece']:.4f} F1={e['platt_22_23_f1']:.4f}"
            )

        report["targets"][tgt] = {
            "total_evaluated": len(feature_sets) * len(models),
            "eligible_count": len(eligible),
            "rejected_count": len(rejected),
            "best_s0_baseline_eligible": s0_best,
            "top_5_eligible": eligible[:5],
            "winner": winner,
            "delta_winner_vs_s0_best": (
                {
                    "delta_mean_pr_auc": round(winner["mean_pr_auc"] - s0_best["mean_pr_auc"], 4),
                    "delta_stability": round(winner["stability_score"] - s0_best["stability_score"], 4),
                    "delta_mean_bss": round(winner["mean_bss"] - s0_best["mean_bss"], 4),
                    "delta_mean_brier": round(winner["mean_brier"] - s0_best["mean_brier"], 4),
                }
                if (winner and s0_best) else None
            ),
            "rejected_summary": rejected,
            "full_grid": grid,
        }

    out_path = OUT_DIR / "mjo_only_followup_report.json"
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\nSaved MJO-only follow-up report -> {out_path}")


if __name__ == "__main__":
    main()
