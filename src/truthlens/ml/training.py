"""Leakage-aware supervised training and validation selection."""
import hashlib
import json
import platform
import time
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import sklearn
from sklearn.metrics import average_precision_score

from truthlens.benchmark.builder import sha256_file
from truthlens.evaluation.evaluator import _jsonl, _verify_phase2, _labels_from_gt
from truthlens.evaluation.metrics import ranking_metrics
from truthlens.evaluation.ranking import rank_predictions
from truthlens.ml.features import make_vectorizer, matrix_for
from truthlens.ml.models import candidates, scores
from truthlens.ml.policy_constraints import apply_constraint


def read_split(root, scenario, split, setting):
    filename = "setting1_text_guidelines.jsonl" if setting == "SETTING_1" else "setting2_text_guidelines_previous_label.jsonl"
    folder = Path(root) / scenario / split
    rows = _jsonl(folder / filename)
    return rows, folder / "evaluation_ground_truth.jsonl"


def labels_from_file(path, scenario, split):
    return _labels_from_gt(_jsonl(path), scenario, split)


def train_experiment(benchmark_dir, model_dir, report_dir, config_path, seed=42, retrain=False):
    benchmark_dir, model_dir, report_dir = map(Path, (benchmark_dir, model_dir, report_dir))
    config = json.loads(Path(config_path).read_text(encoding="utf-8"))
    if not config.get("frozen") or config.get("schema_version") != "1.0" or seed != config["seed"]:
        raise ValueError("experiment config must be frozen and the requested seed must match")
    manifest, validation, integrity = _verify_phase2(benchmark_dir, report_dir / "phase_02_benchmark_audit.json", Path("configs/guidelines"))
    prior_manifest = model_dir / "run_manifest.json"
    if prior_manifest.exists():
        prior = json.loads(prior_manifest.read_text(encoding="utf-8"))
        if not retrain:
            raise ValueError("model run already exists; choose a new --model-dir or pass --retrain before test evaluation")
        if prior.get("test_evaluation") != "NOT_STARTED":
            raise ValueError("cannot retrain a run after held-out test evaluation has started")
    model_dir.mkdir(parents=True, exist_ok=True)
    records, selected_models, summaries = [], {}, []
    started_all = time.perf_counter()
    for setting in config["settings"]:
        for scenario in config["scenarios"]:
            if scenario == "A02" and setting == "SETTING_1":
                shared = selected_models["A01|SETTING_1"]
                selected_models["A02|SETTING_1"] = shared | {"reused_from": "A01|SETTING_1"}
                summaries.append({"scenario": scenario, "setting": setting, "model_id": shared["model_id"], "selected_family": shared["family"],
                                  "selected_parameter": shared["parameter"], "reused_from": "A01|SETTING_1", "validation_ap": next(x["validation_ap"] for x in summaries if x["scenario"] == "A01" and x["setting"] == setting),
                                  "validation_recall_at_20": next(x["validation_recall_at_20"] for x in summaries if x["scenario"] == "A01" and x["setting"] == setting), "train_records": 0, "train_positive": 0,
                                  "train_negative": 0, "validation_positive": 0, "validation_negative": 0, "features": 0, "vocabulary_size": 0, "feature_density": 0.0,
                                  "feature_fit_seconds": 0.0, "selected_fit_seconds": 0.0, "artifact": shared})
                continue
            train_rows, train_gt_path = read_split(benchmark_dir, scenario, "train", setting)
            val_rows, val_gt_path = read_split(benchmark_dir, scenario, "validation", setting)
            ymap = labels_from_file(train_gt_path, scenario, "train")
            train_valid = [(row, ymap[row["record_id"]]) for row in train_rows if ymap.get(row["record_id"]) in (0, 1)]
            train_rows = [x[0] for x in train_valid]
            y_train = np.asarray([x[1] for x in train_valid], dtype=int)
            if len(set(y_train)) < 2:
                raise ValueError(f"single-class training labels for {scenario}/{setting}")
            vectorizer = make_vectorizer(config["features"])
            t0 = time.perf_counter()
            x_train = matrix_for(train_rows, setting, vectorizer, fit=True)
            feature_fit_s = time.perf_counter() - t0
            x_val = matrix_for(val_rows, setting, vectorizer)
            val_ids = [r["record_id"] for r in val_rows]
            # Every candidate inference is completed before validation labels are opened.
            y_val_map = labels_from_file(val_gt_path, scenario, "validation")
            valid_indices = [i for i, rid in enumerate(val_ids) if y_val_map.get(rid) in (0, 1)]
            y_val = np.asarray([y_val_map[val_ids[i]] for i in valid_indices], dtype=int)
            choices = []
            for family in ("M01", "M02", "M03"):
                family_choices = []
                for param, value, estimator in candidates(family, config, seed):
                    t0 = time.perf_counter()
                    estimator.fit(x_train, y_train)
                    fit_s = time.perf_counter() - t0
                    raw_scores = scores(estimator, x_val)
                    ranked = rank_predictions([{"record_id": rid, "ranking_score": score} for rid, score in zip(val_ids, raw_scores, strict=True)])
                    # AP is computed on evaluable validation labels only; tie-aware implementation is primary.
                    metric = ranking_metrics(y_val_map, ranked)["average_precision"]["value"]
                    ap_sklearn = average_precision_score(y_val, [raw_scores[i] for i in valid_indices]) if len(set(y_val)) > 1 else 0.0
                    if metric is None or abs(metric - ap_sklearn) > 1e-9:
                        raise ValueError("average precision implementation cross-check failed")
                    val_ranked = [r for r in ranked if r["record_id"] in y_val_map and y_val_map[r["record_id"]] in (0, 1)]
                    recall20 = sum(y_val_map[r["record_id"]] == 1 for r in val_ranked[:round(len(y_val_map) * config["primary_budget"])]) / max(1, int(sum(y_val == 1)))
                    family_choices.append({"family": family, "param": param, "value": value, "estimator": estimator, "ap": metric, "recall20": recall20, "fit_seconds": fit_s})
                family_best = sorted(family_choices, key=lambda c: (-c["ap"], -c["recall20"], str(c["param"]), c["value"]))[0]
                choices.append(family_best)
                for candidate in family_choices:
                    records.append({k: candidate[k] for k in ("family", "param", "value", "ap", "recall20", "fit_seconds")} | {"scenario": scenario, "setting": setting})
            winner = sorted(choices, key=lambda c: (-c["ap"], -c["recall20"], c["family"]))[0]
            model_id = f"{winner['family']}_{scenario}_{setting}_seed{seed}"
            bundle = {"model": winner["estimator"], "vectorizer": vectorizer, "model_id": model_id, "scenario": scenario, "setting": setting,
                      "family": winner["family"], "seed": seed, "parameter": {winner["param"]: winner["value"]}, "feature_config": config["features"]}
            artifact = model_dir / f"{model_id}.joblib"
            joblib.dump(bundle, artifact, compress=3)
            checksum = sha256_file(artifact)
            selected_models[f"{scenario}|{setting}"] = {"model_id": model_id, "path": artifact.name, "sha256": checksum, "bytes": artifact.stat().st_size, "family": winner["family"], "parameter": bundle["parameter"]}
            summaries.append({"scenario": scenario, "setting": setting, "model_id": model_id, "selected_family": winner["family"], "selected_parameter": bundle["parameter"],
                              "validation_ap": winner["ap"], "validation_recall_at_20": winner["recall20"], "train_records": len(train_rows),
                              "train_positive": int(sum(y_train)), "train_negative": int(len(y_train)-sum(y_train)), "validation_positive": int(sum(y_val)), "validation_negative": int(len(y_val)-sum(y_val)),
                              "features": int(x_train.shape[1]), "vocabulary_size": len(vectorizer.vocabulary_), "feature_density": float(x_train.nnz/(x_train.shape[0]*x_train.shape[1])),
                              "feature_fit_seconds": feature_fit_s, "selected_fit_seconds": winner["fit_seconds"], "artifact": selected_models[f"{scenario}|{setting}"]})
    config_sha = hashlib.sha256(Path(config_path).read_bytes()).hexdigest()
    run = {"schema_version": "1.0", "status": "FROZEN_NOT_EVALUATED", "test_evaluation": "NOT_STARTED", "seed": seed, "config_sha256": config_sha,
           "training_timestamp_utc": datetime.now(timezone.utc).isoformat(),
           "dataset_revision": manifest["configuration"]["dataset_revision"], "benchmark_manifest_sha256": integrity["manifest_sha256"], "models": selected_models}
    (model_dir / "run_manifest.json").write_text(json.dumps(run, indent=2, allow_nan=False), encoding="utf-8")
    result = {"project": "TruthLens", "phase": "04", "dataset_revision": run["dataset_revision"], "benchmark_integrity": integrity,
              "environment": {"python": platform.python_version(), "numpy": np.__version__, "scipy": __import__("scipy").__version__, "scikit_learn": sklearn.__version__, "joblib": joblib.__version__},
              "config_sha256": config_sha, "configurations_evaluated": len(records), "candidates": records, "selected_models": summaries,
              "training_total_seconds": time.perf_counter()-started_all, "test_evaluation": "NOT_STARTED", "test_results": [], "warnings": ["Track A controlled labels only; no Track B semantic validity", "scores are not calibrated probabilities", "A01/A02 are dependent", "A05 excluded due LOW_SUPPORT"]}
    report_dir.mkdir(parents=True, exist_ok=True)
    (report_dir / "phase_04_model_results.json").write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf-8")
    return result


def evaluate_split(benchmark_dir, model_dir, report_dir, split, config_path):
    model_dir, report_dir = Path(model_dir), Path(report_dir)
    manifest_path = model_dir / "run_manifest.json"
    run = json.loads(manifest_path.read_text(encoding="utf-8"))
    if split == "test":
        if run["test_evaluation"] != "NOT_STARTED":
            raise ValueError("held-out test evaluation already started; refusing repeated access")
    actual_config_sha = hashlib.sha256(Path(config_path).read_bytes()).hexdigest()
    if actual_config_sha != run.get("config_sha256"):
        raise ValueError("evaluation config differs from the frozen training configuration")
    if split == "test":
        run["test_evaluation"] = "STARTED"
        manifest_path.write_text(json.dumps(run, indent=2), encoding="utf-8")
    result_path = report_dir / "phase_04_model_results.json"
    result = json.loads(result_path.read_text(encoding="utf-8"))
    config = json.loads(Path(config_path).read_text(encoding="utf-8"))
    rows_out = []
    try:
        for scenario in config["scenarios"]:
            for setting in config["settings"]:
                info = run["models"][f"{scenario}|{setting}"]
                artifact = model_dir / info["path"]
                if sha256_file(artifact) != info["sha256"]:
                    raise ValueError("model checksum mismatch")
                bundle = joblib.load(artifact)
                candidate_rows, gt_path = read_split(benchmark_dir, scenario, split, setting)
                predict_started = time.perf_counter()
                matrix = matrix_for(candidate_rows, setting, bundle["vectorizer"])
                raw_scores = scores(bundle["model"], matrix)
                prediction_seconds = time.perf_counter() - predict_started
                policy_scores = raw_scores
                if setting == "SETTING_2":
                    policy_scores, constraint_reasons = apply_constraint(raw_scores, candidate_rows)
                else:
                    constraint_reasons = ["NOT_APPLICABLE_SETTING_1"] * len(raw_scores)
                ranked = rank_predictions([{"record_id": row["record_id"], "ranking_score": score} for row, score in zip(candidate_rows, policy_scores, strict=True)])
                pred_dir = model_dir / "predictions" / split / f"{scenario}_{setting}.jsonl"
                pred_dir.parent.mkdir(parents=True, exist_ok=True)
                pred_dir.write_text("".join(json.dumps(row, sort_keys=True)+"\n" for row in ranked), encoding="utf-8")
                # Evaluation labels are opened only after predictions are persisted.
                labels = labels_from_file(gt_path, scenario, split)
                from truthlens.evaluation.metrics import confusion_metrics, ranking_metrics
                from truthlens.evaluation.ranking import minimum_recall_budgets, select_at_budget
                ranking = ranking_metrics(labels, ranked)
                text_ranked = rank_predictions([{"record_id": row["record_id"], "ranking_score": score} for row, score in zip(candidate_rows, raw_scores, strict=True)])
                text_ranking = ranking_metrics(labels, text_ranked)
                text_budgets = {}
                budgets = {}
                for budget in config["review_budgets"]:
                    selected, count = select_at_budget(ranked, budget)
                    cm = confusion_metrics(labels, selected, [r["record_id"] for r in candidate_rows])
                    budgets[str(budget)] = {"selected_count": count, "tp": cm["tp"], "fp": cm["fp"], "fn": cm["fn"], "precision": cm["precision"]["value"], "recall": cm["recall"]["value"], "f1": cm["f1"]["value"], "workload_reduction": cm["review_workload_reduction"]["value"]}
                    text_selected, _ = select_at_budget(text_ranked, budget)
                    text_cm = confusion_metrics(labels, text_selected, [r["record_id"] for r in candidate_rows])
                    text_budgets[str(budget)] = {"selected_count": len(text_selected), "tp": text_cm["tp"], "fp": text_cm["fp"], "fn": text_cm["fn"], "precision": text_cm["precision"]["value"], "recall": text_cm["recall"]["value"], "f1": text_cm["f1"]["value"], "workload_reduction": text_cm["review_workload_reduction"]["value"]}
                rows_out.append({"model_id": info["model_id"], "family": info["family"], "scenario": scenario, "setting": setting, "split": split,
                                 "average_precision": ranking["average_precision"]["value"], "unconstrained_same_setting_average_precision": text_ranking["average_precision"]["value"], "unconstrained_same_setting_budgets": text_budgets, "pr_auc_trapezoidal": ranking["pr_auc_trapezoidal"]["value"],
                                 "affected_count": ranking.get("affected_record_count"), "eligible_count": len(candidate_rows), "budgets": budgets,
                                 "minimum_recall_budgets": minimum_recall_budgets(ranked, labels), "constraint_applied_count": sum(x == "POLICY_MONOTONICITY" for x in constraint_reasons), "prediction_seconds": prediction_seconds,
                                 "records_per_second": len(candidate_rows)/prediction_seconds if prediction_seconds else None})
        if split == "test":
            run["test_evaluation"] = "COMPLETED"
            run["test_results_sha256"] = hashlib.sha256(json.dumps(rows_out, sort_keys=True).encode()).hexdigest()
            manifest_path.write_text(json.dumps(run, indent=2), encoding="utf-8")
            result["test_evaluation"] = "COMPLETED"
            result["test_results"] = rows_out
        else:
            result["validation_results"] = rows_out
        result_path.write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf-8")
        return rows_out
    except Exception:
        if split == "test":
            run["test_evaluation"] = "FAILED_STARTED"
            manifest_path.write_text(json.dumps(run, indent=2), encoding="utf-8")
        raise
