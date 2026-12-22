"""Validate frozen baseline predictions, metrics, alignment and separation."""
import csv
import json
import math
from pathlib import Path

from truthlens.baselines.config import load_and_validate_config
from truthlens.benchmark.builder import sha256_file
from truthlens.evaluation.evaluator import (_jsonl, _labels_from_gt, _read_setting,
                                           _result_row, _verify_phase2)
from truthlens.evaluation.ranking import select_at_budget

FORBIDDEN_PREDICTION_FIELDS = {"text", "toxicity", "severe_toxicity", "obscene", "threat", "insult",
    "identity_attack", "sexual_explicit", "updated_label", "impact_classification",
    "supporting_annotation_scores", "reference_rule_evaluation", "ground_truth_provenance"}


def _finite_tree(value, location="root"):
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"non-finite number in {location}")
    if isinstance(value, dict):
        for key, child in value.items():
            _finite_tree(child, f"{location}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _finite_tree(child, f"{location}[{index}]")


def validate_baseline_run(benchmark_dir="data/benchmarks", phase2_audit="reports/phase_02_benchmark_audit.json",
                          guideline_dir="configs/guidelines", config_path="configs/baselines.json",
                          report_path="reports/phase_03_baseline_results.json", csv_path="reports/phase_03_baseline_comparison.csv",
                          run_dir=None):
    report_path = Path(report_path)
    errors, checked = [], 0
    candidate_rankings = {}
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
        _finite_tree(report)
        manifest, benchmark_validation, integrity = _verify_phase2(benchmark_dir, phase2_audit, guideline_dir)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        return {"passed": False, "errors": [f"baseline/benchmark validation setup failed: {exc}"], "artifacts_checked": 0}
    config = load_and_validate_config(config_path)
    if report.get("project") != "TruthLens" or report.get("phase") != "03":
        errors.append("baseline report project/phase is invalid")
    if report.get("dataset_revision") != manifest["configuration"]["dataset_revision"]:
        errors.append("report dataset revision differs from benchmark")
    if report.get("benchmark_manifest_identifier") != integrity["manifest_sha256"]:
        errors.append("report benchmark manifest identifier is stale")
    if report.get("baseline_configuration_checksum") != config["sha256"]:
        errors.append("report baseline configuration checksum differs from current config")
    if not benchmark_validation.get("passed"):
        errors.append("Phase 2 benchmark validator did not pass")
    if report.get("leakage_validation", {}).get("candidate_field_allowlist_enforced") is not True:
        errors.append("report does not confirm candidate allowlists")
    if report.get("leakage_validation", {}).get("candidate_generation_completed_before_ground_truth_load") is not True:
        errors.append("candidate generation ordering is not confirmed")
    if report.get("reproducibility", {}).get("canonical_rankings_identical") is not True:
        errors.append("candidate ranking replay was not reproducible")
    if report.get("scenario_support", {}).get("A05", {}).get("status") != "LOW_SUPPORT":
        errors.append("A05 is not marked LOW_SUPPORT")
    if any(row.get("scenario_id") == "A05" and row.get("primary_aggregation_included") for row in report.get("primary_family_aggregates", [])):
        errors.append("A05 contaminated primary family aggregates")
    if not any(row.get("scenario_family") == "A01_A02_DEPENDENT_FAMILY" for row in report.get("primary_family_aggregates", [])):
        errors.append("A01/A02 dependent scenario family is missing")
    if any(row.get("evaluation_category") != "score_blind_candidate" for row in report.get("candidate_metrics", [])):
        errors.append("score-aware reference or operational policy appears in candidate metrics")
    for key, value in report.get("reference_consistency_results", {}).items():
        if value.get("consistency") != "PASS" or value.get("disagreements") != 0:
            errors.append(f"exact rule reference mismatch: {key}")

    configuration = report.get("baseline_configuration", {})
    active_scenarios, active_splits, active_settings = configuration.get("scenarios", []), configuration.get("splits", []), configuration.get("settings", [])
    active_baselines = configuration.get("baseline_ids", [])
    if run_dir is None:
        run_dir = Path("data/baseline_runs") / configuration.get("experiment_id", "")
    run_dir = Path(run_dir)
    try:
        run_manifest = json.loads((run_dir / "run_manifest.json").read_text(encoding="utf-8"))
        if run_manifest.get("experiment_id") != configuration.get("experiment_id"):
            errors.append("run manifest experiment identifier mismatch")
        artifacts = run_manifest.get("artifacts", {})
        for relative, expected in artifacts.items():
            path = run_dir / relative
            if not path.is_file() or sha256_file(path) != expected.get("sha256") or path.stat().st_size != expected.get("bytes"):
                errors.append(f"baseline artifact checksum mismatch: {relative}")
                continue
            checked += 1
            parts = Path(relative).parts
            if relative == "baseline_results.json":
                continue
            if len(parts) >= 6 and parts[0] == "predictions":
                bid, sid, split = parts[1], parts[2], parts[3]
                rows = []
                with path.open(encoding="utf-8") as stream:
                    for line_num, line in enumerate(stream, 1):
                        try:
                            row = json.loads(line)
                        except json.JSONDecodeError:
                            errors.append(f"invalid prediction JSON at {relative}:{line_num}")
                            continue
                        rows.append(row)
                ids = [row.get("record_id") for row in rows]
                if len(ids) != len(set(ids)):
                    errors.append(f"duplicate record identifiers in predictions: {relative}")
                if bid in {"B01", "B02", "B03", "B04"}:
                    if any(set(row) & FORBIDDEN_PREDICTION_FIELDS or "text" in row for row in rows):
                        errors.append(f"forbidden source/ground-truth field in candidate prediction artifact: {relative}")
                    setting = parts[4]
                    if setting not in {"SETTING_1", "SETTING_2"}:
                        errors.append(f"invalid candidate setting in {relative}")
                    elif (sid, split, setting) in {(s, sp, st) for s in active_scenarios for sp in active_splits for st in active_settings}:
                        source_rows = _read_setting(benchmark_dir, sid, split, setting)
                        if set(ids) != {row["record_id"] for row in source_rows}:
                            errors.append(f"candidate predictions do not match permitted input population: {relative}")
                    if any(set(row) != {"record_id", "ranking_score"} for row in rows):
                        errors.append(f"candidate ranking output contains unapproved fields: {relative}")
                    scores = [row.get("ranking_score") for row in rows]
                    if any(type(score) not in (int, float) or not math.isfinite(score) for score in scores):
                        errors.append(f"invalid ranking score in {relative}")
                    if all(type(score) in (int, float) and math.isfinite(score) for score in scores):
                        pairs = [(row["ranking_score"], row.get("record_id")) for row in rows]
                        if pairs != sorted(pairs, key=lambda pair: (-pair[0], pair[1])):
                            errors.append(f"prediction rows are not ranked descending: {relative}")
                    seed_part = parts[-1].removesuffix(".jsonl").removeprefix("seed-")
                    seed = None if seed_part == "none" else int(seed_part)
                    candidate_rankings[(bid, sid, split, setting, seed)] = rows
                elif bid in {"P01", "P02"}:
                    setting = parts[4]
                    source_rows = _read_setting(benchmark_dir, sid, split, setting)
                    if set(ids) != {row["record_id"] for row in source_rows}:
                        errors.append(f"operational policy population differs from permitted input: {relative}")
                    if any(set(row) != {"record_id", "selected"} or type(row["selected"]) is not bool for row in rows):
                        errors.append(f"invalid operational policy artifact: {relative}")
                    if bid == "P01" and rows and not all(row["selected"] for row in rows):
                        errors.append("Review All did not select every eligible record")
                    if bid == "P02" and any(row["selected"] for row in rows):
                        errors.append("Review None selected a record")
                elif bid == "R01":
                    expected_fields = {"record_id", "ranking_score", "previous_label", "updated_label", "impact_classification", "affected", "status"}
                    if any(set(row) != expected_fields for row in rows):
                        errors.append(f"invalid score-aware reference output fields: {relative}")
                    if any("text" in row or "supporting_annotation_scores" in row for row in rows):
                        errors.append(f"raw source content leaked into score-aware reference artifact: {relative}")
                    source_rows = _read_setting(benchmark_dir, sid, split, "SETTING_1")
                    if set(ids) != {row["record_id"] for row in source_rows}:
                        errors.append(f"score-aware reference population differs from benchmark input: {relative}")
            else:
                errors.append(f"unexpected run artifact path: {relative}")
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        errors.append(f"invalid run manifest: {exc}")

    try:
        with Path(csv_path).open(encoding="utf-8", newline="") as stream:
            csv_rows = list(csv.DictReader(stream))
        if len(csv_rows) != len(report.get("comparison_rows", [])):
            errors.append("CSV row count does not match JSON comparison rows")
        with (run_dir / "baseline_results.json").open(encoding="utf-8") as stream:
            stored_results = json.load(stream)
        if stored_results.get("baseline_configuration", {}).get("experiment_id") != configuration.get("experiment_id"):
            errors.append("stored run results belong to a different experiment")
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"missing or invalid comparison report: {exc}")

    # Independently replay validation-split metrics from frozen predictions and labels.
    # The held-out test metrics are not recomputed by the validator.
    validation_metric_checks = 0
    expected_validation = {(row["baseline_id"], row["scenario_id"], row["dataset_split"],
                            row["evaluation_setting"], row["random_seed"], row["review_budget"]): row
                           for row in report.get("comparison_rows", [])
                           if row.get("evaluation_category") == "score_blind_candidate" and row.get("dataset_split") == "validation" and "status" not in row}
    try:
        config_values = report["baseline_configuration"]["review_budgets"]
        labels_cache = {}
        for (bid, sid, split, setting, seed), ranked in candidate_rankings.items():
            if split != "validation":
                continue
            key = (sid, split)
            if key not in labels_cache:
                truth = _jsonl(Path(benchmark_dir) / sid / split / "evaluation_ground_truth.jsonl")
                labels_cache[key] = _labels_from_gt(truth, sid, split)
            labels = labels_cache[key]
            for budget in config_values:
                selected, _ = select_at_budget(ranked, budget)
                computed = _result_row(bid, "score_blind_candidate", setting, sid, split, seed,
                                       budget, labels, selected, ranked)
                identity = (bid, sid, split, setting, seed, budget)
                expected = expected_validation.get(identity)
                if expected is None:
                    errors.append(f"canonical validation metric row missing: {identity}")
                elif json.dumps(computed, sort_keys=True, separators=(",", ":"), allow_nan=False) != json.dumps(expected, sort_keys=True, separators=(",", ":"), allow_nan=False):
                    errors.append(f"canonical validation metrics changed: {identity}")
                validation_metric_checks += 1
        if validation_metric_checks != len(expected_validation):
            errors.append("canonical validation metric replay did not cover every score-blind candidate row")
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        errors.append(f"canonical validation metric replay failed: {exc}")
    return {"passed": not errors, "errors": errors, "artifacts_checked": checked,
            "comparison_rows_checked": len(report.get("comparison_rows", [])),
            "canonical_validation_metric_rows_recomputed": validation_metric_checks,
            "canonical_validation_metrics_identical": not any("canonical validation metric" in error for error in errors),
            "held_out_test_metrics_recomputed_by_validator": False,
            "active_baselines": active_baselines, "active_scenarios": active_scenarios,
            "active_splits": active_splits, "benchmark_manifest_identifier": integrity["manifest_sha256"]}
