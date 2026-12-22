"""Build validation-primary comparisons and preserve test as stored aggregates only."""
from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

from truthlens.benchmarking.efficiency import efficiency

ROOT = Path(__file__).resolve().parents[3]
SCENARIOS = ("A01", "A02", "A03", "A04")
FAMILY = {"A01": "F01", "A02": "F01", "A03": "F02", "A04": "F03"}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _index(rows, key):
    return {r[key]: r for r in rows}


def _target_count(ranked, labels, target):
    import math
    positives = sum(value == 1 for value in labels.values())
    if not positives:
        return None
    required = math.ceil(target * positives)
    found = 0
    for count, row in enumerate(ranked, 1):
        found += labels.get(row["record_id"]) == 1
        if found >= required:
            return count
    return None


def policy_target(policy, population, positives):
    """Fixed policies have a single operating point, independent of the positive recall target."""
    if policy not in {"P01", "P02"}:
        raise ValueError("expected Review All or Review None")
    reviews = population if policy == "P01" else 0
    reached = policy == "P01" and positives > 0
    return {
        "minimum_reviews": reviews if reached else None,
        "review_workload": reviews / population if reached else None,
        "missed_at_target": 0 if policy == "P01" else positives,
        "status": "UNDEFINED" if not positives else "REACHED" if reached else "NOT_REACHED",
    }


def _result_row(method, category, split, scenario, setting, budget, n, affected, reviewed, found,
                ap=None, source=None, evidence="PREVIOUSLY MEASURED", seed=None):
    eff = efficiency(n, affected, reviewed, found)
    return {"method_id": method, "category": category, "dataset_split": split,
            "scenario_id": scenario, "scenario_family": FAMILY.get(scenario, "EXPLORATORY_A05"),
            "setting": setting, "review_budget": budget, "eligible_records": n,
            "affected_records": affected, "reviewed_records": reviewed,
            "discovered_affected": found, "missed_affected": affected - found,
            "recall": eff["recall"], "precision": found / reviewed if reviewed else None,
            "average_precision": ap, "discoveries_per_100_reviews": eff["discoveries_per_100_reviews"],
            "reviews_per_discovery": eff["reviews_per_discovery"],
            "random_expected_discoveries": eff["random_expected_discoveries"],
            "random_seed": seed, "evidence_class": evidence, "source_artifact": source}


def build_comparison(root: Path = ROOT) -> dict:
    p3_path, p4_path = root / "reports/phase_03_baseline_results.json", root / "reports/phase_04_model_results.json"
    p3, p4 = _json(p3_path), _json(p4_path)
    manifest = _json(root / "data/benchmarks/manifest.json")
    if manifest["configuration"]["dataset_revision"] != "f2970eb3a55777454c94069077cc8d9b5866312d":
        raise ValueError("benchmark revision mismatch")
    if p3["benchmark_integrity"]["manifest_sha256"] != p4["benchmark_integrity"]["manifest_sha256"]:
        raise ValueError("Phase 3 and Phase 4 benchmark manifest mismatch")
    # Check checksums strictly for validation inputs only; never open test payloads.
    p2 = _json(root / "reports/phase_02_benchmark_audit.json")
    manifest_hash = sha256(root / "data/benchmarks/manifest.json")
    if manifest_hash != p3["benchmark_integrity"]["manifest_sha256"]:
        raise ValueError("benchmark manifest checksum mismatch")
    if sha256(root / "reports/phase_02_benchmark_audit.json") != p3["benchmark_integrity"]["phase2_audit_sha256"]:
        raise ValueError("Phase 2 audit checksum mismatch")
    from truthlens.baselines.config import load_and_validate_config, load_and_validate_lexical_config
    from truthlens.guidelines.registry import canonical_sha256, load_registry
    baseline_config = load_and_validate_config(root / "configs/baselines.json")
    lexical_config = load_and_validate_lexical_config(root / "configs/lexical_v1.json")
    if baseline_config["sha256"] != p3["baseline_configuration_checksum"]:
        raise ValueError("frozen baseline configuration checksum mismatch")
    if canonical_sha256(lexical_config) != p3["lexical_configuration_checksum"]:
        raise ValueError("frozen lexical configuration checksum mismatch")
    if sha256(root / "configs/ml_experiments.json") != p4["config_sha256"]:
        raise ValueError("Phase 4 model evaluation configuration checksum mismatch")
    guideline_hashes = {}
    for sid, scenario in load_registry(root / "configs/guidelines").items():
        guideline_hashes.update(scenario.guideline_checksums)
    if guideline_hashes != p2["guideline_configuration_checksums"]:
        raise ValueError("guideline configuration checksums do not match Phase 2 audit")
    validation_paths = []
    for scenario in SCENARIOS:
        for name in ("setting1_text_guidelines.jsonl", "setting2_text_guidelines_previous_label.jsonl", "evaluation_ground_truth.jsonl"):
            rel = f"{scenario}/validation/{name}"
            expected = p2["output_file_checksums"][rel]["sha256"]
            actual = sha256(root / "data/benchmarks" / scenario / "validation" / name)
            if actual != expected:
                raise ValueError(f"validation artifact checksum mismatch: {rel}")
            validation_paths.append({"path": f"data/benchmarks/{rel}", "sha256": actual})

    rows = []
    # Phase 3 frozen, score-blind and operational-policy validation metrics.
    for x in p3["candidate_metrics"] + p3["operational_policy_metrics"]:
        if x["dataset_split"] != "validation" or x["scenario_id"] not in SCENARIOS:
            continue
        if x["evaluation_setting"] not in ("SETTING_1", "SETTING_2"):
            continue
        rows.append(_result_row(x["baseline_id"], x["evaluation_category"], "validation",
            x["scenario_id"], x["evaluation_setting"], x["review_budget"],
            x["eligible_record_count"], x["affected_record_count"], x["selected_record_count"],
            x["true_positives"], x.get("average_precision"), "reports/phase_03_baseline_results.json",
            seed=x.get("random_seed")))

    selected = {(m["scenario"], m["setting"]): m for m in p4["selected_models"]}
    run_manifest = _json(root / "artifacts/models/phase_04/run_manifest.json")
    if run_manifest["config_sha256"] != p4["config_sha256"] or run_manifest["benchmark_manifest_sha256"] != manifest_hash:
        raise ValueError("frozen model run manifest provenance mismatch")
    model_integrity = []
    for key, entry in run_manifest["models"].items():
        if entry["model_id"] == "M03_A03_SETTING_2_seed42":
            continue
        model_path = root / "artifacts/models/phase_04" / entry["path"]
        actual = sha256(model_path)
        if actual != entry["sha256"]:
            raise ValueError(f"eligible model checksum mismatch: {key}")
        model_integrity.append({"model_id": entry["model_id"], "sha256": actual})
    test_csv = list(csv.DictReader((root / "reports/phase_04_model_comparison.csv").open(encoding="utf-8-sig", newline="")))
    frozen_test_rows = []
    for x in test_csv:
        scenario, setting = x.get("scenario_id"), x.get("evaluation_setting")
        if scenario not in SCENARIOS or setting not in ("SETTING_1", "SETTING_2"):
            continue
        frozen_test_rows.append({"model_id": x.get("model_id"), "scenario_id": scenario,
            "setting": setting, "review_budget": float(x.get("review_budget", 0)),
            "average_precision": _float(x.get("average_precision")),
            "recall": _float(x.get("recall")), "matched_baseline_id": x.get("matched_baseline_id"),
            "eligible_records": int(x["eligible_record_count"]),
            "affected_records": int(x["affected_record_count"]),
            "reviewed_records": int(x["selected_record_count"]),
            "discovered_affected": int(x["true_positives"]),
            "missed_affected": int(x["false_negatives"]),
            "precision": _float(x.get("precision")),
            "matched_baseline_recall": _float(x.get("baseline_recall")),
            "recall_delta": _float(x.get("recall_difference")), "average_precision_delta": _float(x.get("average_precision_difference")),
            "evidence_class": "PREVIOUSLY MEASURED FROZEN TEST AGGREGATE",
            "source_artifact": "reports/phase_04_model_comparison.csv",
            "ground_truth_access": "NONE; existing aggregate only"})

    # Reuse saved ML validation rankings (no model loading/inference). Compare their
    # fixed-budget confusion counts and derive validation-only target workloads.
    model_target_rows = []
    for result in p4["validation_results"]:
        sc, setting, model_id = result["scenario"], result["setting"], result["model_id"]
        if sc not in SCENARIOS or (sc, setting) not in selected:
            continue
        eligibility = "ELIGIBLE" if model_id != "M03_A03_SETTING_2_seed42" else "WITHHELD_REQUIRES_ADDITIONAL_VALIDATION"
        if eligibility != "ELIGIBLE":
            for target in (0.80, 0.90, 0.95, 1.0):
                model_target_rows.append({"scenario_id": sc, "scenario_family": FAMILY[sc], "setting": setting,
                    "model_id": model_id, "eligibility": eligibility, "target_recall": target,
                    "eligible_records": None, "affected_records": None, "minimum_reviews": None,
                    "review_workload": None, "missed_at_target": None,
                    "evidence_class": "UNAVAILABLE; model withheld by Phase 4 validation status"})
            continue
        pred_path = root / "artifacts/models/phase_04/predictions/validation" / f"{sc}_{setting}.jsonl"
        predictions = _jsonl(pred_path)
        gt_path = root / "data/benchmarks" / sc / "validation/evaluation_ground_truth.jsonl"
        labels_rows = _jsonl(gt_path)
        labels = {r["record_id"]: (1 if r["impact_classification"] in {"NEGATIVE_TO_POSITIVE", "POSITIVE_TO_NEGATIVE"}
                                    else 0 if r["impact_classification"] in {"UNCHANGED_NEGATIVE", "UNCHANGED_POSITIVE"}
                                    else None) for r in labels_rows}
        ids = {r["record_id"] for r in labels_rows}
        if len(ids) != len(labels_rows) or {r["record_id"] for r in predictions} != ids:
            raise ValueError(f"validation prediction/label population mismatch: {model_id}")
        result.setdefault("_phase10_prediction_sha256", sha256(pred_path))
        ranked = sorted(predictions, key=lambda r: (-r["ranking_score"], r["record_id"]))
        positives = sum(label == 1 for label in labels.values())
        for budget, b in result["budgets"].items():
            count = int(b["selected_count"])
            found = sum(labels[r["record_id"]] == 1 for r in ranked[:count])
            if found != b["tp"] or count != b["selected_count"]:
                raise ValueError(f"saved validation ranking does not replay recorded metrics: {model_id}")
            rows.append(_result_row(model_id, "trained_ml", "validation", sc, setting,
                float(budget), len(ids), positives, count, found, result["average_precision"],
                "artifacts/models/phase_04/predictions/validation/" + pred_path.name,
                "PREVIOUSLY MEASURED; prediction replay verified"))
        for target in (0.80, 0.90, 0.95, 1.0):
            needed = _target_count(ranked, labels, target)
            model_target_rows.append({"scenario_id": sc, "scenario_family": FAMILY[sc], "setting": setting,
                "model_id": model_id, "eligibility": eligibility, "target_recall": target,
                "eligible_records": len(ids), "affected_records": positives, "minimum_reviews": needed,
                "review_workload": needed / len(ids) if needed else None,
                "missed_at_target": max(0, positives - __import__("math").ceil(target * positives)) if needed else None,
                "evidence_class": "NEWLY DERIVED FROM SAVED VALIDATION RANKING AND VALIDATION LABELS"})

    # Baseline target workloads: validation-only replay using frozen score-blind
    # algorithms, then the validation GT. Scores are not persisted or exposed.
    from truthlens.baselines.candidates import score_candidate
    from truthlens.baselines.config import load_and_validate_config, load_and_validate_lexical_config
    from truthlens.evaluation.ranking import rank_predictions
    cfg = load_and_validate_config(root / "configs/baselines.json")
    lex = load_and_validate_lexical_config(root / cfg["lexical_config"])
    baseline_target_rows = []
    operational_target_rows = []
    for sc in SCENARIOS:
        for setting in ("SETTING_1", "SETTING_2"):
            inp = root / "data/benchmarks" / sc / "validation" / ("setting1_text_guidelines.jsonl" if setting == "SETTING_1" else "setting2_text_guidelines_previous_label.jsonl")
            records = _jsonl(inp)
            labels = {r["record_id"]: (1 if r["impact_classification"] in {"NEGATIVE_TO_POSITIVE", "POSITIVE_TO_NEGATIVE"}
                                        else 0 if r["impact_classification"] in {"UNCHANGED_NEGATIVE", "UNCHANGED_POSITIVE"}
                                        else None) for r in _jsonl(root / "data/benchmarks" / sc / "validation/evaluation_ground_truth.jsonl")}
            positives = sum(v == 1 for v in labels.values())
            for policy in ("P01", "P02"):
                for target in (0.80, 0.90, 0.95, 1.0):
                    operational_target_rows.append({"scenario_id": sc, "scenario_family": FAMILY[sc],
                        "setting": setting, "policy_id": policy, "target_recall": target,
                        "eligible_records": len(labels), "affected_records": positives,
                        **policy_target(policy, len(labels), positives),
                        "note": "P01 Review All boundary / P02 Review None boundary; not score-blind predictive baselines"})
            baseline_ids = ["B01", "B03", "B04"] + (["B02"] if setting == "SETTING_2" else [])
            for bid in baseline_ids:
                if bid == "B04" and sc == "A04":
                    continue
                seeds = cfg["random_seeds"] if bid == "B01" else [None]
                for seed in seeds:
                    scores = []
                    for record in records:
                        score, reason = score_candidate(bid, record, setting, cfg, lex, seed)
                        if score is not None:
                            scores.append({"record_id": record["record_id"], "ranking_score": float(score)})
                    ranked = rank_predictions(scores)
                    if len(ranked) != len(labels):
                        raise ValueError(f"candidate applicability population mismatch: {bid}/{sc}/{setting}")
                    for target in (0.80, 0.90, 0.95, 1.0):
                        needed = _target_count(ranked, labels, target)
                        baseline_target_rows.append({"scenario_id": sc, "scenario_family": FAMILY[sc],
                            "setting": setting, "baseline_id": bid, "seed": seed, "target_recall": target,
                            "eligible_records": len(labels), "affected_records": positives,
                            "minimum_reviews": needed, "review_workload": needed / len(labels) if needed else None,
                            "missed_at_target": max(0, positives - __import__("math").ceil(target * positives)) if needed else None,
                            "evidence_class": "NEWLY DERIVED; validation split only"})

    # Family-weighted comparisons: average A01/A02 first, then give F01/F02/F03 equal weight.
    family_rows = []
    keys = {(r["method_id"], r["setting"], r["review_budget"]) for r in rows if r["dataset_split"] == "validation" and r["scenario_id"] in SCENARIOS}
    for method, setting, budget in keys:
        scenario_means = {}
        for sc in SCENARIOS:
            vals = [r["recall"] for r in rows if r["method_id"] == method and r["setting"] == setting and r["review_budget"] == budget and r["scenario_id"] == sc and (r["random_seed"] is not None if method == "B01" else r["random_seed"] is None)]
            if vals:
                scenario_means[sc] = sum(vals) / len(vals)
        families = {family: sum(scenario_means[s] for s in SCENARIOS if FAMILY[s] == family and s in scenario_means) /
                    sum(1 for s in SCENARIOS if FAMILY[s] == family and s in scenario_means)
                    for family in set(FAMILY.values()) if any(FAMILY[s] == family and s in scenario_means for s in SCENARIOS)}
        if families:
            family_rows.append({"method_id": method, "setting": setting, "review_budget": budget,
                "family_mean_recalls": families, "equal_family_mean_recall": sum(families.values()) / len(families),
                "families_covered": len(families), "families_expected": 3,
                "interpretation": "A01/A02 averaged within dependent F01; F02/F03 equally weighted"})

    exact_reference_rows = []
    for scenario in SCENARIOS:
        consistency = p3["reference_consistency_results"][f"{scenario}|validation"]
        for metric in p3["reference_metrics"]:
            if metric["dataset_split"] == "validation" and metric["scenario_id"] == scenario:
                exact_reference_rows.append({"method_id": "R01", "category": "score_aware_exact_reference",
                    "scenario_id": scenario, "setting": "SETTING_R", "dataset_split": "validation",
                    "review_budget": metric["review_budget"], "eligible_records": metric["eligible_record_count"],
                    "affected_records": metric["affected_record_count"],
                    "selected_records": metric["selected_record_count"],
                    "discovered_affected": metric["affected_records_discovered"],
                    "missed_affected": metric["affected_records_missed"],
                    "precision": metric["precision"], "recall": metric["recall"],
                    "average_precision": metric["average_precision"],
                    "consistency": consistency["consistency"],
                    "consistency_records_compared": consistency["records_compared"],
                    "reference_disagreements": consistency["disagreements"],
                    "evidence_class": "PREVIOUSLY MEASURED; exact rule consistency only",
                    "interpretation": "score-aware R01 is not a competitive score-blind or ML ranking"})

    return {"metadata": {"dataset_revision": manifest["configuration"]["dataset_revision"],
        "benchmark_manifest_sha256": p3["benchmark_integrity"]["manifest_sha256"],
        "phase3_report_sha256": sha256(p3_path), "phase4_report_sha256": sha256(p4_path),
        "phase2_audit_sha256": sha256(root / "reports/phase_02_benchmark_audit.json"),
        "phase4_comparison_sha256": sha256(root / "reports/phase_04_model_comparison.csv"),
        "phase4_config_sha256": sha256(root / "configs/ml_experiments.json"),
        "baseline_configuration_canonical_sha256": baseline_config["sha256"],
        "lexical_configuration_canonical_sha256": canonical_sha256(lexical_config),
        "guideline_configuration_checksums_verified": guideline_hashes,
        "model_artifacts_checksum_verified_without_deserialization": model_integrity,
        "model_run_manifest_test_evaluation_status": run_manifest["test_evaluation"],
        "duplicate_policy": manifest["duplicate_policy"],
        "split_source_counts": manifest["source_samples"],
        "frozen_validation_prediction_checksums": {r["model_id"]: r["_phase10_prediction_sha256"]
            for r in p4["validation_results"] if "_phase10_prediction_sha256" in r},
        "validation_files_verified": validation_paths, "held_out_ground_truth_opened": False,
        "test_metrics_status": "previously measured aggregate only; no ground truth or predictions opened",
        "primary_scenarios": list(SCENARIOS), "excluded_exploratory": {"A05": "LOW_SUPPORT"},
        "dependent_family": {"F01": ["A01", "A02"]}, "withheld_model": "M03_A03_SETTING_2_seed42"},
        "validation_comparisons": rows, "frozen_test_comparisons": frozen_test_rows,
        "target_recall_validation": {"models": model_target_rows, "baselines": baseline_target_rows,
            "operational_policies": operational_target_rows},
        "exact_numerical_reference_validation": exact_reference_rows,
        "family_aggregates": family_rows,
        "definitions": {"recall": "TP/(TP+FN); affected records discovered / affected records",
            "average_precision": "ranking average precision; distinct from trapezoidal PR area",
            "discoveries_per_100_reviews": "100*TP/reviewed; undefined at zero reviews",
            "random_expected_discoveries": "reviews*affected/prevalence population, expectation not an observed seed"}}


def _float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
