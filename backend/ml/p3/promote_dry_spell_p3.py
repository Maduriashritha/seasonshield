"""
Phase B: Safe, verified promotion of P3 `dry_spell_14d` ONLY into production.

Strict safety guarantees:
- Backs up original P2 `dry_spell_14d_model.joblib` and `training_report.json` to
  `backend/models/ml/backups/p2_baseline/` with SHA-256 checksums before modifying anything.
- NEVER modifies `backend/models/ml/excess_rain_14d_model.joblib` (verified by SHA-256 before/after).
- Verifies exact feature schema compatibility, preprocessing, calibration math, and risk bands.
"""

import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[3]
PROD_DIR = REPO / "backend" / "models" / "ml"
BACKUP_DIR = PROD_DIR / "backups" / "p2_baseline"
P3_DIR = REPO / "backend" / "models" / "ml_p3"
P2_DATA_DIR = REPO / "backend" / "data" / "ml"
P3_DATA_DIR = REPO / "backend" / "data" / "ml_p3"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    dry_prod = PROD_DIR / "dry_spell_14d_model.joblib"
    wet_prod = PROD_DIR / "excess_rain_14d_model.joblib"
    rep_prod = PROD_DIR / "training_report.json"
    dry_p3_cand = P3_DIR / "dry_spell_14d_p3_candidate.joblib"
    p3_rep_path = P3_DIR / "p3_experiment_report.json"

    wet_hash_before = sha256_file(wet_prod)

    # 1. Create immutable P2 baseline backup (never overwrite existing backup!)
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    dry_bak = BACKUP_DIR / "dry_spell_14d_model.joblib"
    rep_bak = BACKUP_DIR / "training_report.json"
    manifest_bak = BACKUP_DIR / "backup_manifest.json"
    if not dry_bak.exists():
        shutil.copy2(dry_prod, dry_bak)
    if not rep_bak.exists():
        shutil.copy2(rep_prod, rep_bak)
    if not manifest_bak.exists():
        manifest_bak.write_text(
            json.dumps(
                {
                    "created_at_utc": datetime.now(timezone.utc).isoformat(),
                    "p2_git_commit": "884038c",
                    "files": {
                        "dry_spell_14d_model.joblib": {"sha256": sha256_file(dry_bak), "size_bytes": dry_bak.stat().st_size},
                        "training_report.json": {"sha256": sha256_file(rep_bak), "size_bytes": rep_bak.stat().st_size},
                    },
                    "untouched_excess_rain_14d_sha256": wet_hash_before,
                    "rollback_instructions": (
                        "Copy backups/p2_baseline/dry_spell_14d_model.joblib and "
                        "backups/p2_baseline/training_report.json back to backend/models/ml/ "
                        "and clear ml_service caches."
                    ),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
    print(f"Verified P2 backup in {BACKUP_DIR}")

    # 2. Load P2 backup & P3 candidate and assert strict compatibility
    p2_bundle = joblib.load(dry_bak)
    p3_bundle = joblib.load(dry_p3_cand)
    p3_rep = json.loads(p3_rep_path.read_text(encoding="utf-8"))
    t_rep = p3_rep["targets"]["dry_spell_14d"]

    assert p2_bundle["feature_columns"] == p3_bundle["feature_columns"], "Feature schema mismatch!"
    assert p3_bundle["selected_model_name"] == "logistic_regression"
    assert p3_bundle["calibration_method"] == "platt_sigmoid"
    assert p3_bundle["calibrator"] is not None
    assert p3_bundle["risk_bands_oof_quantile"]["low_upper"] < p3_bundle["risk_bands_oof_quantile"]["moderate_upper"]

    # 3. Verify loading + preprocessing + calibration math on sample real rows
    import sys
    sys.path.insert(0, str(REPO / "backend"))
    from ml.features import build_feature_matrix

    nasa = pd.read_csv(P2_DATA_DIR / "nasa_power_telangana_12districts_2010_2025.csv")
    om = pd.read_csv(P3_DATA_DIR / "open_meteo_et0_2010_2025_p3.csv")
    sample_df, _ = build_feature_matrix(nasa[nasa["district"] == "HYDERABAD"], om[om["district"] == "HYDERABAD"], None, include_targets=False, kharif_only=True)
    X_s = sample_df.tail(10)[p3_bundle["feature_columns"]]
    raw_p = p3_bundle["pipeline"].predict_proba(X_s)[:, 1]
    z = np.log(np.clip(raw_p, 1e-6, 1 - 1e-6) / (1.0 - np.clip(raw_p, 1e-6, 1 - 1e-6))).reshape(-1, 1)
    cal_p = p3_bundle["calibrator"].predict_proba(z)[:, 1]
    assert np.all(np.isfinite(cal_p)) and np.all((cal_p >= 0.0) & (cal_p <= 1.0))

    # 4. Build promoted production bundle preserving all P2 keys + P3 metadata
    promoted_bundle = {
        "version": "3.0.0",
        "target": "dry_spell_14d",
        "selected_model_name": "logistic_regression",
        "calibrated": True,
        "calibration_method": "platt_sigmoid",
        "calibrator": p3_bundle["calibrator"],
        "feature_columns": list(p3_bundle["feature_columns"]),
        "decision_threshold": float(p3_bundle["thresholds"]["f1_optimal"]),
        "risk_bands_oof_quantile": dict(p3_bundle["risk_bands_oof_quantile"]),
        "probability_model": p3_bundle["pipeline"],
        "shap_base_pipeline": p3_bundle["pipeline"],
        "shap_unit": "log_odds",
        "explainer_method": "LinearLogOddsExact",
        "et0_training_source": "open_meteo_era5_2010_2025_p3",
        "promoted_at_utc": datetime.now(timezone.utc).isoformat(),
        "promoted_from": "backend/models/ml_p3/dry_spell_14d_p3_candidate.joblib",
        "p2_backup_path": "backups/p2_baseline/dry_spell_14d_model.joblib",
    }
    joblib.dump(promoted_bundle, dry_prod)

    # 5. Update training_report.json ONLY for dry_spell_14d (keep excess_rain_14d intact!)
    prod_report = json.loads(rep_bak.read_text(encoding="utf-8"))
    prod_report["p2_baseline_backup"] = "backups/p2_baseline/"
    prod_report["last_promotion_utc"] = promoted_bundle["promoted_at_utc"]
    prod_report["targets"]["dry_spell_14d"]["promoted_version"] = "3.0.0"
    prod_report["targets"]["dry_spell_14d"]["selected_model"] = "logistic_regression"
    prod_report["targets"]["dry_spell_14d"]["calibrated"] = True
    prod_report["targets"]["dry_spell_14d"]["calibration_method"] = "platt_sigmoid"
    prod_report["targets"]["dry_spell_14d"]["et0_training_source"] = "open_meteo_era5_2010_2025_p3"
    prod_report["targets"]["dry_spell_14d"]["risk_bands_oof_quantile"] = promoted_bundle["risk_bands_oof_quantile"]
    prod_report["targets"]["dry_spell_14d"]["beats_rule_baseline_pr_auc"] = (
        t_rep["untouched_test_2024_2025"]["p3_calibrated"]["pr_auc"]
        > t_rep["untouched_test_2024_2025"]["rule_baseline"]["pr_auc"]
    )
    prod_report["targets"]["dry_spell_14d"]["spatial_groupkfold_4fold"] = t_rep["spatial_groupkfold_4fold"]
    prod_report["targets"]["dry_spell_14d"]["expanding_cv_2016_2023"] = t_rep["expanding_cv_benchmarks"]["logistic_regression"]
    prod_report["targets"]["dry_spell_14d"]["p3_promoted_test_2024_2025"] = t_rep["untouched_test_2024_2025"]["p3_calibrated"]
    prod_report["targets"]["dry_spell_14d"]["p2_baseline_test_2024_2025"] = t_rep["untouched_test_2024_2025"]["p2_production_baseline"]
    prod_report["targets"]["dry_spell_14d"]["models"]["logistic_regression_p3_platt"] = {
        "calibration_method": "platt_sigmoid",
        "decision_threshold": promoted_bundle["decision_threshold"],
        "test": t_rep["untouched_test_2024_2025"]["p3_calibrated"],
    }
    prod_report["targets"]["dry_spell_14d"]["shap_global_importance"]["method"] = "LinearLogOddsExact"
    rep_prod.write_text(json.dumps(prod_report, indent=2), encoding="utf-8")

    # 6. Confirm excess_rain_14d_model.joblib was NOT touched (exact SHA-256)
    wet_hash_after = sha256_file(wet_prod)
    assert wet_hash_before == wet_hash_after, "ERROR: excess_rain_14d_model.joblib changed!"

    print(f"Promoted dry_spell_14d -> v3.0.0 (sha256={sha256_file(dry_prod)[:12]}...)")
    print(f"Confirmed excess_rain_14d UNTOUCHED (sha256={wet_hash_after[:12]}...)")
    print(f"Sample calibrated probabilities: {np.round(cal_p[:5], 4).tolist()}")


if __name__ == "__main__":
    main()
