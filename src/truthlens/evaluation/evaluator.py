"""Run frozen baselines with prediction/ground-truth separation and audit output."""
from collections import defaultdict
import csv
import hashlib
import json
from pathlib import Path
import statistics
import sys
import time

from truthlens.baselines.candidates import score_candidate
from truthlens.baselines.config import (candidate_view, load_and_validate_config,
                                        load_and_validate_lexical_config, select_review_budgets)
from truthlens.baselines.reference import recompute_reference
from truthlens.benchmark.builder import sha256_file
from truthlens.benchmark.validation import validate_benchmark
from truthlens.evaluation.metrics import confusion_metrics, ranking_metrics, recall_wilson_interval
from truthlens.evaluation.ranking import minimum_recall_budgets, rank_predictions, select_at_budget
from truthlens.guidelines.registry import canonical_sha256, load_registry

SPLITS = ("train", "validation", "test")
EXPECTED_SCENARIOS = {"A01", "A02", "A03", "A04", "A05"}
PRIMARY_SCENARIOS = {"A01", "A02", "A03", "A04"}


def _jsonl(path):
    rows = []
    with Path(path).open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            if not line.strip():
                raise ValueError(f"blank JSONL line {line_number}: {path}")
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid JSONL line {line_number}: {path}") from exc
            if not isinstance(row, dict):
                raise ValueError(f"non-object JSONL row {line_number}: {path}")
            rows.append(row)
    return rows


def _jsonl_bytes(rows):
    return b"".join((json.dumps(row, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8") for row in rows)


def _write_jsonl(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = _jsonl_bytes(rows)
    path.write_bytes(payload)
    return {"sha256": hashlib.sha256(payload).hexdigest(), "bytes": len(payload), "rows": len(rows)}


def _read_setting(root, scenario, split, setting):
    name = "setting1_text_guidelines.jsonl" if setting == "SETTING_1" else "setting2_text_guidelines_previous_label.jsonl"
    return _jsonl(Path(root) / scenario / split / name)


def _verify_phase2(benchmark_dir, phase2_audit_path, guideline_dir):
    root = Path(benchmark_dir)
    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    audit = json.loads(Path(phase2_audit_path).read_text(encoding="utf-8"))
    validation = validate_benchmark(root, guideline_dir)
    if not validation["passed"]:
        raise ValueError(f"benchmark validation failed: {validation['errors'][:5]}")
    if set(manifest.get("configuration", {}).get("scenario_ids", [])) != EXPECTED_SCENARIOS:
        raise ValueError("benchmark scenario identifiers differ from the expected Phase 2 set")
    if manifest["configuration"].get("dataset_revision") != "f2970eb3a55777454c94069077cc8d9b5866312d":
        raise ValueError("unexpected dataset revision in benchmark manifest")
    if {key: item["rows"] for key, item in manifest["source_samples"].items()} != {"train": 5000, "validation": 1000, "test": 1000}:
        raise ValueError("source sample counts differ from verified Phase 1 sample counts")
    if manifest.get("duplicate_groups", {}).get("excluded_record_count") != 13:
        raise ValueError("duplicate exclusion count differs from the Phase 2 verified count")
    expected_splits = {"train": (4987, {"A01": 330, "A02": 330, "A03": 273, "A04": 207, "A05": 14}),
                       "validation": (1000, {"A01": 62, "A02": 62, "A03": 44, "A04": 39, "A05": 1}),
                       "test": (1000, {"A01": 74, "A02": 74, "A03": 62, "A04": 49, "A05": 1})}
    for split, (eligible, affected) in expected_splits.items():
        for sid in EXPECTED_SCENARIOS:
            stats = manifest["scenario_statistics"][sid]["splits"][split]
            if stats["eligible_records"] != eligible or stats["affected_record_count"] != affected[sid]:
                raise ValueError(f"benchmark counts do not match Phase 2 verified observations: {sid}/{split}")
    for sid in EXPECTED_SCENARIOS:
        if manifest["scenario_suitability"][sid]["status"] != ("LOW_SUPPORT" if sid == "A05" else "SUPPORTED"):
            raise ValueError(f"unexpected support classification for {sid}")
    # The benchmark manifest checksums 47 payload files; the Phase 2 audit additionally
    # checksums manifest.json itself, which cannot self-checksum without recursion.
    benchmark_outputs = manifest.get("outputs", {})
    audit_outputs = audit.get("output_file_checksums", {})
    if set(audit_outputs) != set(benchmark_outputs) | {"manifest.json"}:
        raise ValueError("Phase 2 audit and benchmark manifest output lists do not reconcile")
    checksum_errors = []
    for relative, details in benchmark_outputs.items():
        path = root / relative
        if not path.is_file() or sha256_file(path) != details["sha256"] or path.stat().st_size != details["bytes"]:
            checksum_errors.append(relative)
        if audit_outputs.get(relative, {}).get("sha256") != details["sha256"]:
            checksum_errors.append(f"audit:{relative}")
    if audit_outputs["manifest.json"].get("sha256") != sha256_file(manifest_path):
        checksum_errors.append("manifest.json")
    if checksum_errors:
        raise ValueError(f"Phase 2 audit checksum mismatch: {checksum_errors[:5]}")
    return manifest, validation, {"benchmark_payload_files": len(benchmark_outputs),
        "phase2_audit_checksummed_files": len(audit_outputs), "manifest_sha256": sha256_file(manifest_path),
        "phase2_audit_sha256": sha256_file(phase2_audit_path),
        "phase2_file_count_reconciliation": "47 payload outputs are checked by the benchmark validator; the Phase 2 audit adds manifest.json as an external 48th checksum. No integrity discrepancy; audit hash matches current manifest."}


def _canonical_predictions(rows):
    return hashlib.sha256(_jsonl_bytes(rows)).hexdigest()


def _scenario_split_records(benchmark_dir, scenarios, splits, settings):
    loaded = {}
    for sid in scenarios:
        for split in splits:
            one = _read_setting(benchmark_dir, sid, split, "SETTING_1")
            two = _read_setting(benchmark_dir, sid, split, "SETTING_2")
            if len(one) != len(two) or [r.get("record_id") for r in one] != [r.get("record_id") for r in two]:
                raise ValueError(f"setting input alignment failed: {sid}/{split}")
            for setting, rows in (("SETTING_1", one), ("SETTING_2", two)):
                for row in rows:
                    candidate_view(row, setting)
                    if row["scenario_id"] != sid or row["source_split"] != split:
                        raise ValueError(f"candidate input scenario/split mismatch: {sid}/{split}/{setting}")
            loaded[(sid, split, "SETTING_1")] = one
            loaded[(sid, split, "SETTING_2")] = two
    return loaded


def _generate_candidate_predictions(loaded, baseline_ids, settings, seeds, lexical_config, only_scenarios):
    predictions, applicability, timing = {}, {}, defaultdict(float)
    for (sid, split, setting), rows in loaded.items():
        if sid not in only_scenarios or setting not in settings:
            continue
        for bid in baseline_ids:
            if bid not in {"B01", "B02", "B03", "B04"}:
                continue
            if bid == "B02" and setting != "SETTING_2":
                continue
            if bid in {"B01", "B03", "B04"} and setting not in {"SETTING_1", "SETTING_2"}:
                continue
            if bid == "B04" and sid == "A04":
                applicability[(bid, sid, split, setting, None)] = "NOT_APPLICABLE: no identity-targeting lexicon established; identity mentions alone are not attack evidence"
                continue
            seed_values = seeds if bid == "B01" else [None]
            for seed in seed_values:
                started = time.perf_counter()
                scored, reasons = [], set()
                for row in rows:
                    score, reason = score_candidate(bid, row, setting, {}, lexical_config, seed)
                    if score is None:
                        reasons.add(reason)
                    else:
                        scored.append({"record_id": row["record_id"], "ranking_score": score})
                timing[bid] += time.perf_counter() - started
                key = (bid, sid, split, setting, seed)
                if reasons:
                    applicability[key] = sorted(reasons)[0]
                    continue
                predictions[key] = rank_predictions(scored)
    return predictions, applicability, dict(timing)


def _save_predictions(run_dir, predictions):
    checksums = {}
    for (bid, sid, split, setting, seed), rows in sorted(predictions.items(), key=lambda item: tuple(str(v) for v in item[0])):
        seed_name = "none" if seed is None else str(seed)
        relative = Path("predictions") / bid / sid / split / setting / f"seed-{seed_name}.jsonl"
        checksums[str(relative)] = _write_jsonl(Path(run_dir) / relative, rows)
    return checksums


def _save_policies(run_dir, loaded, baseline_ids, settings, scenarios, splits):
    checksums, policy_ids = {}, {}
    for policy in ("P01", "P02"):
        if policy not in baseline_ids:
            continue
        for sid in scenarios:
            for split in splits:
                for setting in settings:
                    rows = loaded.get((sid, split, setting))
                    if rows is None:
                        continue
                    ordered_ids = sorted(row["record_id"] for row in rows)
                    selected = set(ordered_ids) if policy == "P01" else set()
                    output = [{"record_id": rid, "selected": rid in selected} for rid in ordered_ids]
                    relative = Path("predictions") / policy / sid / split / setting / "selection.jsonl"
                    checksums[str(relative)] = _write_jsonl(Path(run_dir) / relative, output)
                    policy_ids[(policy, sid, split, setting)] = selected
    return checksums, policy_ids


GROUND_TRUTH_FIELDS = {"record_id", "source_dataset_id", "source_dataset_revision", "source_split", "scenario_id",
    "previous_guideline_id", "previous_guideline_version", "updated_guideline_id", "updated_guideline_version",
    "previous_label", "updated_label", "impact_classification", "record_validity_status", "reason_codes",
    "ground_truth_provenance", "supporting_annotation_scores", "reference_rule_evaluation"}


def _labels_from_gt(rows, scenario_id=None, split=None):
    labels = {}
    for row in rows:
        if set(row) != GROUND_TRUTH_FIELDS:
            raise ValueError("evaluation ground truth schema has missing or additional fields")
        rid = row.get("record_id")
        if not isinstance(rid, str) or rid in labels:
            raise ValueError("duplicate or invalid ground-truth record identifier")
        impact = row.get("impact_classification")
        if impact not in {"NEGATIVE_TO_POSITIVE", "POSITIVE_TO_NEGATIVE", "UNCHANGED_NEGATIVE", "UNCHANGED_POSITIVE", "NOT_EVALUABLE"}:
            raise ValueError("invalid evaluation impact classification")
        if scenario_id is not None and row.get("scenario_id") != scenario_id:
            raise ValueError("ground truth scenario identifier mismatch")
        if split is not None and row.get("source_split") != split:
            raise ValueError("ground truth split assignment mismatch")
        labels[rid] = 1 if impact in {"NEGATIVE_TO_POSITIVE", "POSITIVE_TO_NEGATIVE"} else (0 if impact in {"UNCHANGED_NEGATIVE", "UNCHANGED_POSITIVE"} else None)
    return labels


def _result_row(bid, category, setting, sid, split, seed, budget, labels, selected, ranked=None):
    all_ids = list(labels)
    metrics = confusion_metrics(labels, selected, all_ids)
    ranking = ranking_metrics(labels, ranked) if ranked is not None else None
    affected_count = sum(value == 1 for value in labels.values())
    tp, fp = metrics["tp"], metrics["fp"]
    recall = metrics["recall"]["value"]
    return {"baseline_id": bid, "evaluation_category": category, "evaluation_setting": setting,
            "scenario_id": sid, "dataset_split": split, "random_seed": seed,
            "review_budget": budget, "eligible_record_count": metrics["eligible_record_count"],
            "evaluable_record_count": metrics["evaluable_record_count"], "affected_record_count": affected_count,
            "selected_record_count": len(selected), "affected_records_discovered": tp,
            "affected_records_missed": metrics["fn"], "true_positives": tp, "true_negatives": metrics["tn"],
            "false_positives": fp, "false_negatives": metrics["fn"],
            "precision": metrics["precision"]["value"], "precision_status": metrics["precision"]["status"],
            "recall": recall, "recall_status": metrics["recall"]["status"],
            "f1": metrics["f1"]["value"], "f1_status": metrics["f1"]["status"],
            "accuracy": metrics["accuracy"]["value"], "balanced_accuracy": metrics["balanced_accuracy"]["value"],
            "false_negative_rate": metrics["false_negative_rate"]["value"],
            "false_positive_rate": metrics["false_positive_rate"]["value"],
            "affected_record_prevalence": metrics["affected_record_prevalence"]["value"],
            "actual_review_percentage": metrics["review_workload"]["value"],
            "review_workload_reduction": metrics["review_workload_reduction"]["value"],
            "average_precision": ranking["average_precision"]["value"] if ranking else None,
            "pr_auc_trapezoidal": ranking["pr_auc_trapezoidal"]["value"] if ranking else None,
            "missing_prediction_count": ranking["missing_prediction_count"] if ranking else 0,
            "invalid_label_count": metrics["invalid_label_count"],
            "recall_wilson_95": recall_wilson_interval(tp, affected_count),
            "metric_statuses": {name: value["status"] for name, value in metrics.items()
                                if isinstance(value, dict) and "status" in value},
            "scenario_support": "LOW_SUPPORT_EXPLORATORY_ONLY" if sid == "A05" else "SUPPORTED",
            "primary_aggregation_included": sid in PRIMARY_SCENARIOS}


def _evaluate_rankings(predictions, labels_by_key, scenarios, splits, budgets, baseline_ids, settings, seeds):
    rows, target_budgets = [], {}
    for (bid, sid, split, setting, seed), ranked in predictions.items():
        if sid not in scenarios or split not in splits:
            continue
        labels = labels_by_key[(sid, split)]
        ids = {record["record_id"] for record in ranked}
        if ids != set(labels):
            raise ValueError(f"prediction/ground-truth population mismatch: {bid}/{sid}/{split}/{setting}")
        target_budgets[f"{bid}|{sid}|{split}|{setting}|{seed}"] = minimum_recall_budgets(ranked, labels)
        if bid == "R01":
            continue
        if bid == "B01" and seed not in seeds:
            continue
        for budget in budgets:
            selected, _ = select_at_budget(ranked, budget)
            rows.append(_result_row(bid, "score_blind_candidate", setting, sid, split, seed, budget,
                                    labels, selected, ranked))
    return rows, target_budgets


def _summary_means(rows, group_fields, metrics):
    grouped = defaultdict(list)
    for row in rows:
        grouped[tuple(row[field] for field in group_fields)].append(row)
    result = []
    for key, group in sorted(grouped.items(), key=lambda item: tuple(str(v) for v in item[0])):
        item = dict(zip(group_fields, key))
        item["seed_count"] = len(group)
        for metric in metrics:
            values = [row[metric] for row in group if isinstance(row.get(metric), (int, float)) and not isinstance(row.get(metric), bool)]
            item[metric + "_mean"] = statistics.fmean(values) if values else None
            item[metric + "_population_sd"] = statistics.pstdev(values) if len(values) > 1 else (0.0 if values else None)
        result.append(item)
    return result


def _family_aggregates(rows):
    metrics = ("precision", "recall", "f1", "accuracy", "balanced_accuracy", "average_precision",
               "pr_auc_trapezoidal", "actual_review_percentage", "review_workload_reduction")
    grouped = defaultdict(list)
    for row in rows:
        if not row["primary_aggregation_included"] or row.get("evaluation_category") != "score_blind_candidate":
            continue
        family = "A01_A02_DEPENDENT_FAMILY" if row["scenario_id"] in {"A01", "A02"} else row["scenario_id"]
        grouped[(row["baseline_id"], row["evaluation_setting"], row["dataset_split"], row["random_seed"], row["review_budget"], family)].append(row)
    family_rows = []
    for key, values in sorted(grouped.items(), key=lambda item: tuple(str(v) for v in item[0])):
        baseline, setting, split, seed, budget, family = key
        entry = {"baseline_id": baseline, "evaluation_setting": setting, "dataset_split": split,
                 "random_seed": seed, "review_budget": budget, "scenario_family": family,
                 "scenario_count": len(values), "aggregation": "unweighted macro mean; paired A01/A02 kept in one dependent family" if family == "A01_A02_DEPENDENT_FAMILY" else "single scenario"}
        for metric in metrics:
            numbers = [row[metric] for row in values if row.get(metric) is not None]
            entry[metric] = statistics.fmean(numbers) if numbers else None
        family_rows.append(entry)
    overall_groups = defaultdict(list)
    for row in family_rows:
        overall_groups[(row["baseline_id"], row["evaluation_setting"], row["dataset_split"], row["random_seed"], row["review_budget"])].append(row)
    overall = []
    for key, values in sorted(overall_groups.items(), key=lambda item: tuple(str(v) for v in item[0])):
        item = dict(zip(("baseline_id", "evaluation_setting", "dataset_split", "random_seed", "review_budget"), key))
        item["scenario_families"] = len(values)
        families = {row["scenario_family"] for row in values}
        description = "unweighted macro mean across available primary families; A01/A02 dependency counted once; A05 excluded"
        if "A04" not in families:
            description += "; A04 NOT_APPLICABLE for this baseline"
        item["aggregation"] = description
        for metric in metrics:
            numbers = [row[metric] for row in values if row.get(metric) is not None]
            item[metric] = statistics.fmean(numbers) if numbers else None
        overall.append(item)
    return family_rows, overall


CSV_FIELDS = ["baseline_id", "evaluation_category", "evaluation_setting", "scenario_id", "dataset_split",
              "eligible_record_count", "affected_record_count", "review_budget", "selected_record_count",
              "true_positives", "false_positives", "false_negatives", "precision", "recall", "f1",
              "review_workload_reduction", "average_precision", "pr_auc_trapezoidal", "scenario_support"]


def _write_csv(path, rows):
    with Path(path).open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def run_baseline_experiment(benchmark_dir="data/benchmarks", source_dir="data/raw",
                           phase2_audit="reports/phase_02_benchmark_audit.json", guideline_dir="configs/guidelines",
                           config_path="configs/baselines.json", lexical_path=None, report_dir="reports",
                           baseline_ids=None, scenarios=None, settings=None, splits=None, seeds=None,
                           review_budgets=None):
    started_all = time.perf_counter()
    validation_started = time.perf_counter()
    manifest, phase2_validation, integrity = _verify_phase2(benchmark_dir, phase2_audit, guideline_dir)
    integrity_seconds = time.perf_counter() - validation_started
    config = load_and_validate_config(config_path)
    lexical_path = Path(lexical_path or config["lexical_config"])
    lexical_config = load_and_validate_lexical_config(lexical_path)
    selected_baselines = sorted(baseline_ids or [item["baseline_id"] for item in config["baselines"]])
    if not selected_baselines or set(selected_baselines) - {item["baseline_id"] for item in config["baselines"]}:
        raise ValueError("unknown or empty baseline selection")
    selected_scenarios = sorted(scenarios or EXPECTED_SCENARIOS)
    selected_splits = list(splits or SPLITS)
    selected_settings = list(settings or ("SETTING_1", "SETTING_2"))
    if set(selected_scenarios) - EXPECTED_SCENARIOS or not selected_scenarios:
        raise ValueError("unknown or empty scenario selection")
    if set(selected_splits) - set(SPLITS) or not selected_splits or len(selected_splits) != len(set(selected_splits)):
        raise ValueError("invalid split selection")
    if set(selected_settings) - {"SETTING_1", "SETTING_2"} or not selected_settings or len(selected_settings) != len(set(selected_settings)):
        raise ValueError("invalid evaluation setting selection")
    if "B02" in selected_baselines and "SETTING_2" not in selected_settings:
        raise ValueError("B02 requires --setting SETTING_2")
    effective_seeds = list(seeds if seeds is not None else config["random_seeds"])
    if any(type(seed) is not int or seed < 0 for seed in effective_seeds) or len(effective_seeds) != len(set(effective_seeds)) or not effective_seeds:
        raise ValueError("seeds must be unique non-negative integers")
    budgets = select_review_budgets(config["review_budgets"], review_budgets)
    run_configuration = {"baseline_config_sha256": config["sha256"], "lexical_config_sha256": canonical_sha256(lexical_config),
                         "implementation_version": "phase3-baselines-1.0.1",
                         "benchmark_manifest_sha256": sha256_file(Path(benchmark_dir) / "manifest.json"),
                         "baseline_ids": selected_baselines, "scenarios": selected_scenarios,
                         "settings": selected_settings, "splits": selected_splits,
                         "random_seeds": effective_seeds, "review_budgets": budgets,
                         "dataset_revision": manifest["configuration"]["dataset_revision"]}
    experiment_id = canonical_sha256(run_configuration)
    run_dir = Path("data/baseline_runs") / experiment_id
    report_dir = Path(report_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    report_json = report_dir / "phase_03_baseline_results.json"
    report_csv = report_dir / "phase_03_baseline_comparison.csv"
    run_manifest_path = run_dir / "run_manifest.json"

    if run_manifest_path.is_file():
        prior = json.loads(run_manifest_path.read_text(encoding="utf-8"))
        if prior.get("experiment_id") != experiment_id:
            raise ValueError("existing baseline run directory belongs to another frozen configuration")
        for relative, expected in prior.get("artifacts", {}).items():
            path = run_dir / relative
            if not path.is_file() or sha256_file(path) != expected["sha256"] or path.stat().st_size != expected["bytes"]:
                raise ValueError(f"cached baseline run artifact is missing or corrupted: {relative}")
        cached_result_path = run_dir / "baseline_results.json"
        results = json.loads(cached_result_path.read_text(encoding="utf-8"))
        report_dir.mkdir(parents=True, exist_ok=True)
        report_json.write_text(json.dumps(results, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
        _write_csv(report_csv, results["comparison_rows"])
        return {"cached": True, "experiment_id": experiment_id, "run_dir": str(run_dir), "result": results,
                "phase2_validation": phase2_validation}
    if any(run_dir.iterdir()):
        raise ValueError(f"incomplete baseline run directory exists: {run_dir}; inspect/remove it before a fresh run")

    input_started = time.perf_counter()
    loaded = _scenario_split_records(benchmark_dir, selected_scenarios, selected_splits, selected_settings)
    input_seconds = time.perf_counter() - input_started
    candidate_started = time.perf_counter()
    predictions, applicability, ranking_times = _generate_candidate_predictions(
        loaded, selected_baselines, selected_settings, effective_seeds, lexical_config, set(selected_scenarios))
    candidate_seconds = time.perf_counter() - candidate_started
    # Repeat ranking generation before label loading and compare canonical candidate artifacts.
    repro_started = time.perf_counter()
    predictions_again, applicability_again, _ = _generate_candidate_predictions(
        loaded, selected_baselines, selected_settings, effective_seeds, lexical_config, set(selected_scenarios))
    reproducible = ({key: _canonical_predictions(value) for key, value in predictions.items()} ==
                    {key: _canonical_predictions(value) for key, value in predictions_again.items()} and applicability == applicability_again)
    repro_seconds = time.perf_counter() - repro_started
    if not reproducible:
        raise ValueError("candidate ranking outputs failed deterministic replay check")
    prediction_artifacts = _save_predictions(run_dir, predictions)
    policy_artifacts, policy_selected = _save_policies(run_dir, loaded, selected_baselines, selected_settings, selected_scenarios, selected_splits)
    prediction_artifacts.update(policy_artifacts)

    # Score-aware reference is independent of candidate dataflow and is saved before GT is loaded.
    candidate_ids = {(sid, split): {row["record_id"] for row in loaded[(sid, split, "SETTING_1")]}
                     for sid in selected_scenarios for split in selected_splits}
    reference_predictions, reference_seconds, reference_replay_seconds = {}, 0.0, 0.0
    reference_reproducible = True
    if "R01" in selected_baselines:
        reference_started = time.perf_counter()
        registry = load_registry(guideline_dir)
        reference = recompute_reference(source_dir, manifest, registry, candidate_ids)
        reference_seconds = time.perf_counter() - reference_started
        for (sid, split), rows in reference.items():
            if sid not in selected_scenarios or split not in selected_splits:
                continue
            ranked = [{"record_id": row["record_id"], "ranking_score": int(row["affected"]), **row} for row in rows]
            ranked.sort(key=lambda row: (-row["ranking_score"], row["record_id"]))
            reference_predictions[(sid, split)] = ranked
        reference_replay_started = time.perf_counter()
        reference_again = recompute_reference(source_dir, manifest, registry, candidate_ids)
        normalized_again = {}
        for (sid, split), reference_rows in reference_again.items():
            normalized_again[(sid, split)] = sorted(
                [{"record_id": row["record_id"], "ranking_score": int(row["affected"]), **row} for row in reference_rows],
                key=lambda row: (-row["ranking_score"], row["record_id"]))
        reference_reproducible = ({key: _canonical_predictions(value) for key, value in reference_predictions.items()} ==
                                  {key: _canonical_predictions(value) for key, value in normalized_again.items()})
        reference_replay_seconds = time.perf_counter() - reference_replay_started
        if not reference_reproducible:
            raise ValueError("independent exact-rule reference replay was not reproducible")
        for (sid, split), ranked in reference_predictions.items():
            relative = Path("predictions") / "R01" / sid / split / "SETTING_R" / "reference.jsonl"
            prediction_artifacts[str(relative)] = _write_jsonl(run_dir / relative, ranked)

    # Candidate rankings and reference predictions are now frozen on disk. Ground truth is loaded only for evaluation.
    gt_started = time.perf_counter()
    ground_truth = {(sid, split): _jsonl(Path(benchmark_dir) / sid / split / "evaluation_ground_truth.jsonl")
                    for sid in selected_scenarios for split in selected_splits}
    labels_by_key = {key: _labels_from_gt(rows, *key) for key, rows in ground_truth.items()}
    gt_seconds = time.perf_counter() - gt_started
    evaluation_started = time.perf_counter()
    rows, target_budgets = _evaluate_rankings(predictions, labels_by_key, selected_scenarios, selected_splits,
                                               budgets, selected_baselines, selected_settings, effective_seeds)
    reference_results = {}
    if "R01" in selected_baselines:
        for key, reference_ranked in reference_predictions.items():
            sid, split = key
            gt = {row["record_id"]: row for row in ground_truth[key]}
            ref = {row["record_id"]: row for row in reference_ranked}
            if set(gt) != set(ref):
                raise ValueError(f"independent reference population does not align with benchmark: {sid}/{split}")
            disagreements = sum(any(ref[rid].get(field) != gt[rid].get(field) for field in
                                    ("previous_label", "updated_label", "impact_classification")) for rid in gt)
            reference_results[f"{sid}|{split}"] = {"records_recomputed_from_source_scores": len(ref),
                "records_compared": len(gt), "disagreements": disagreements,
                "consistency": "PASS" if disagreements == 0 else "FAIL",
                "interpretation": "Deterministic implementation consistency check; not predictive accuracy, semantic reasoning, or generalization."}
            labels = labels_by_key[key]
            ranked = reference_ranked
            target_budgets[f"R01|{sid}|{split}|SETTING_R|None"] = minimum_recall_budgets(ranked, labels)
            for budget in budgets:
                selected, _ = select_at_budget(ranked, budget)
                rows.append(_result_row("R01", "score_aware_reference", "SETTING_R", sid, split, None,
                                        budget, labels, selected, ranked))
    for (policy, sid, split, setting), selected_ids in policy_selected.items():
        labels = labels_by_key[(sid, split)]
        rows.append(_result_row(policy, "operational_policy", setting, sid, split, None,
                                "ALL" if policy == "P01" else "NONE", labels, selected_ids))
    for (bid, sid, split, setting, seed), reason in applicability.items():
        rows.append({"baseline_id": bid, "evaluation_category": "score_blind_candidate",
            "evaluation_setting": setting, "scenario_id": sid, "dataset_split": split,
            "random_seed": seed, "review_budget": None, "status": "NOT_APPLICABLE", "reason": reason,
            "scenario_support": "LOW_SUPPORT_EXPLORATORY_ONLY" if sid == "A05" else "SUPPORTED",
            "primary_aggregation_included": sid in PRIMARY_SCENARIOS})
    evaluation_seconds = time.perf_counter() - evaluation_started

    # Random-seed variability uses separate seed-level evaluations; do not select a best seed.
    random_seed_summary = _summary_means([row for row in rows if row["baseline_id"] == "B01" and isinstance(row.get("precision"), (int, float))],
        ("scenario_id", "dataset_split", "evaluation_setting", "review_budget"),
        ("precision", "recall", "f1", "average_precision", "pr_auc_trapezoidal", "actual_review_percentage", "review_workload_reduction"))
    family_rows, overall = _family_aggregates(rows)
    total_seconds = time.perf_counter() - started_all
    candidate_records_ranked = sum(len(values) for values in predictions.values())
    result = {"project": "TruthLens", "phase": "03", "status": "PASS",
        "dataset_revision": manifest["configuration"]["dataset_revision"],
        "benchmark_manifest_identifier": sha256_file(Path(benchmark_dir) / "manifest.json"),
        "benchmark_integrity": integrity, "benchmark_validator": phase2_validation,
        "phase2_scenario_counts": manifest["scenario_statistics"],
        "baseline_configuration": run_configuration | {"experiment_id": experiment_id},
        "environment": {"python": sys.version.split()[0], "virtual_environment": "existing .venv preserved",
             "additional_dependencies_installed": False, "dataset_downloads": 0,
             "external_ai_services_or_paid_apis": False},
        "baseline_configuration_checksum": config["sha256"], "lexical_configuration_checksum": run_configuration["lexical_config_sha256"],
        "baseline_definitions": config["baselines"], "evaluation_settings": selected_settings,
        "applicability": [{"key": list(key), "status": reason} for key, reason in sorted(applicability.items(), key=lambda x: str(x[0]))],
        "candidate_metrics": [row for row in rows if row["evaluation_category"] == "score_blind_candidate" and "status" not in row],
        "operational_policy_metrics": [row for row in rows if row["evaluation_category"] == "operational_policy"],
        "reference_metrics": [row for row in rows if row["evaluation_category"] == "score_aware_reference"],
        "comparison_rows": rows, "random_seed_variability": random_seed_summary,
        "retrospective_minimum_review_budgets_for_recall_targets": target_budgets,
        "reference_consistency_results": reference_results,
        "primary_family_aggregates": family_rows, "primary_overall_aggregates": overall,
        "scenario_support": manifest["scenario_suitability"],
        "leakage_validation": {"benchmark_validation_passed": phase2_validation["passed"],
             "candidate_field_allowlist_enforced": True, "candidate_generation_completed_before_ground_truth_load": True,
             "prediction_artifacts_written_before_ground_truth_load": True,
             "setting1_previous_label_excluded": True, "setting2_previous_label_only_extra": True,
             "candidate_prediction_fields": ["record_id", "ranking_score"],
             "record_identifiers_used_for_semantic_prediction": False,
             "implementation_boundary": "These checks cover this CLI and algorithm interfaces; they are not a proof against all external leakage."},
        "reproducibility": {"candidate_predictions_recomputed_pre_evaluation": True,
             "canonical_rankings_identical": reproducible, "deterministic_artifact_sha256": {key: value["sha256"] for key, value in prediction_artifacts.items()},
             "reference_recomputed_pre_evaluation": "R01" in selected_baselines,
             "reference_canonical_rankings_identical": reference_reproducible,
             "volatile_timing_excluded_from_comparison": True,
             "test_evaluation_runs_for_this_frozen_configuration": 1},
        "execution_time_seconds": {"benchmark_integrity_validation": integrity_seconds,
             "candidate_input_loading": input_seconds, "candidate_ranking_generation": candidate_seconds,
             "candidate_ranking_replay_check": repro_seconds, "score_aware_reference_generation": reference_seconds,
             "score_aware_reference_replay_check": reference_replay_seconds,
             "ground_truth_loading": gt_seconds, "metric_and_budget_evaluation": evaluation_seconds,
             "total": total_seconds,
             "candidate_ranking_records_processed": candidate_records_ranked,
             "candidate_ranking_records_per_second": candidate_records_ranked / candidate_seconds if candidate_seconds else None,
             "cpu_usage": "NOT MEASURED", "gpu_usage": "NOT MEASURED", "peak_memory": "NOT MEASURED", "monetary_cost": "NOT MEASURED"},
        "warnings": ["All conclusions are for controlled numerical Track A experiments; semantic Track B remains PROTOCOL READY — DATA PENDING.",
             "A05 is LOW_SUPPORT and excluded from primary aggregates; its one affected validation and test rows are exploratory only.",
             "A01 and A02 use the same affected examples with reversed transition direction and are aggregated as one paired family.",
             "Bounded streaming samples do not establish full-population representativeness.",
             "B04 A04 is NOT_APPLICABLE because no defensible identity-targeting lexicon is established.",
             "Wilson intervals are descriptive conditional binomial intervals; the bounded Phase 1 sample may not be a probability sample."],
        "errors": [f"R01 reference disagreement in {key}" for key, item in reference_results.items() if item["consistency"] != "PASS"],
        "run_artifacts": prediction_artifacts}
    if result["errors"]:
        result["status"] = "BLOCKED"
    for metric_row in result["comparison_rows"]:
        metric_row["scenario_support"] = "LOW_SUPPORT_EXPLORATORY_ONLY" if metric_row["scenario_id"] == "A05" else "SUPPORTED"
        metric_row["primary_aggregation_included"] = metric_row["scenario_id"] in PRIMARY_SCENARIOS
    result_path = run_dir / "baseline_results.json"
    payload = (json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    result_path.write_bytes(payload)
    prediction_artifacts["baseline_results.json"] = {"sha256": hashlib.sha256(payload).hexdigest(), "bytes": len(payload), "rows": len(rows)}
    run_manifest = {"experiment_id": experiment_id, "configuration": run_configuration,
                    "artifacts": prediction_artifacts}
    (run_dir / "run_manifest.json").write_text(json.dumps(run_manifest, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    report_dir.mkdir(parents=True, exist_ok=True)
    report_json.write_text(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    _write_csv(report_csv, rows)
    return {"cached": False, "experiment_id": experiment_id, "run_dir": str(run_dir), "result": result,
            "phase2_validation": phase2_validation}
