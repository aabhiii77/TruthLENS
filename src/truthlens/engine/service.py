"""Bounded local impact-analysis service."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
import time
import uuid

from truthlens.engine import ENGINE_VERSION
from truthlens.engine.comparison import compare_guidelines
from truthlens.engine.detector import finish_model_result, prepare_record
from truthlens.engine.migration import proposals
from truthlens.engine.prioritization import prioritize
from truthlens.engine.registry import ModelRegistry
from truthlens.engine.schema import validate_request
from truthlens.ml.features import matrix_for
from truthlens.ml.models import scores as model_scores


def canonical_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def registry_warnings(registry):
    warnings = []
    if any(m["operational_eligibility"] == "REQUIRES_ADDITIONAL_VALIDATION" for m in registry.model_entries.values()):
        warnings.append("The selected Phase 4 A03 Setting 2 LinearSVC requires additional validation and is not eligible for inference.")
    if registry.training_timestamp == "UNKNOWN":
        warnings.append("Phase 4 training timestamp is UNKNOWN; this run records a separate artifact verification timestamp.")
    return warnings


def score_groups(pending, registry, dataset_id, previous, updated, counters, timings):
    """Score one logical batch with the established model and grouped error handling."""
    for (_, setting), group in pending.items():
        entry = group[0][2]
        try:
            load_started = time.perf_counter()
            bundle, cache_status = registry.load(entry)
            timings["model_loading_seconds"] += time.perf_counter() - load_started
            counters["model_cache_hits"] += cache_status == "CACHE_HIT"
            counters["model_cache_misses"] += cache_status == "CACHE_MISS"
            matrix_rows = []
            for _, record, _ in group:
                matrix_rows.append({"record_id": record["record_id"], "source_dataset_id": record.get("source_dataset_id", dataset_id),
                                    "source_dataset_revision": record.get("source_dataset_revision", "LOCAL"), "source_split": record.get("source_split", "inference"),
                                    "scenario_id": entry["scenario_id"], "previous_guideline": previous, "updated_guideline": updated,
                                    "text": record.get("text", ""), **({"previous_label": record["previous_label"]} if setting == "SETTING_2" else {})})
            predict_started = time.perf_counter()
            matrix = matrix_for(matrix_rows, setting, bundle["vectorizer"])
            values = model_scores(bundle["model"], matrix)
            timings["model_inference_seconds"] += time.perf_counter() - predict_started
            for (result, record, model_entry), score in zip(group, values, strict=True):
                finish_model_result(record, result, model_entry, setting, bundle, score, previous, updated)
        except Exception as exc:
            # Preserve per-record traceability; avoid echoing filesystem paths or raw text.
            reason = "MODEL_ARTIFACT_INVALID" if "ARTIFACT" in str(exc) or isinstance(exc, (OSError, ValueError)) else "MODEL_RUNTIME_INCOMPATIBLE"
            for result, _, _ in group:
                result.update({"impact_status": "ABSTAINED", "effective_method": "ABSTAIN", "abstention_reason": reason,
                               "reason_codes": sorted(set(result["reason_codes"] + [reason])), "review_mandatory": True,
                               "review_status": "REQUIRED", "ranking_score": None, "calibrated_probability": None})


def run_analysis(records, *, dataset_id, previous, updated, mode="AUTO", review_budget=None, config=None, model_dir=None,
                 results_path=None, guideline_dir=None, input_checksum=None, input_loading_seconds=0.0):
    if config is None:
        from truthlens.runtime import load_engine_config
        config = load_engine_config()
    review_budget = review_budget or {"type": "percent", "value": config["default_review_budget_percent"]}
    validation_started = time.perf_counter()
    validate_request(dataset_id, previous, updated, mode, review_budget, config, records)
    validation_seconds = time.perf_counter() - validation_started
    comparison_started = time.perf_counter()
    comparison = compare_guidelines(previous, updated)
    comparison_seconds = time.perf_counter() - comparison_started
    registry = ModelRegistry(model_dir or config["model_dir"], results_path or config.get("model_registry_source"),
                             guideline_dir or config.get("guideline_dir"))
    run_id = uuid.uuid4().hex
    results = []
    counters = Counter()
    timings = Counter()
    exact_evaluation_seconds = 0.0
    batch_size = config["batch_size"]
    for start in range(0, len(records), batch_size):
        batch_started = time.perf_counter()
        batch = records[start:start+batch_size]
        pending = defaultdict(list)
        for record in batch:
            detection_started = time.perf_counter()
            row, request = prepare_record(record, run_id, mode, previous, updated, comparison, registry)
            if row["effective_method"] == "EXACT_RULES":
                exact_evaluation_seconds += time.perf_counter() - detection_started
            results.append(row)
            if request:
                pending[(request[0]["model_id"], request[1])].append((row, record, request[0]))
        score_groups(pending, registry, dataset_id, previous, updated, counters, timings)
        timings["batch_processing_seconds"] += time.perf_counter() - batch_started
    priority_started = time.perf_counter()
    budget_summary = prioritize(results, review_budget)
    timings["review_prioritization_seconds"] = time.perf_counter() - priority_started
    for row in results:
        counters[row["impact_status"]] += 1
        counters[f"METHOD:{row['effective_method']}"] += 1
        counters[f"REVIEW:{row['review_status']}"] += 1
        for code in row["reason_codes"]:
            counters[f"REASON:{code}"] += 1
    migration_proposals, review_queue = proposals(results)
    unresolved = [r for r in results if r["impact_status"] in {"ABSTAINED", "INVALID_INPUT"} or r["review_status"] in {"DEFERRED_BY_BUDGET", "UNRESOLVED_NOT_SELECTED"}]
    if input_checksum is None:
        digest = hashlib.sha256()
        for record in records:
            digest.update((canonical_json(record) + "\n").encode("utf-8"))
        input_checksum = digest.hexdigest()
    audit = {"project": "TruthLens", "phase": "05", "engine_version": ENGINE_VERSION, "run_id": run_id,
             "run_created_at_utc": datetime.now(timezone.utc).isoformat(), "dataset_id": dataset_id,
             "input_dataset_sha256": input_checksum,
             "previous_guideline_id": previous.get("guideline_id"), "previous_guideline_checksum": comparison["previous_checksum"],
             "updated_guideline_id": updated.get("guideline_id"), "updated_guideline_checksum": comparison["updated_checksum"],
             "guideline_comparison": comparison, "analysis_mode": mode, "review_budget": budget_summary,
             "input_record_count": len(records), "output_record_count": len(results), "routing_counts": dict(counters),
             "model_registry": registry.audit_summary(), "processing_status": "COMPLETED", "warnings": registry_warnings(registry), "errors": [],
             "runtime": {"python": registry.runtime["python"], "numpy": registry.runtime["numpy"], "scikit_learn": registry.runtime["scikit_learn"]},
             "training_timestamp_provenance": registry.training_timestamp, "execution_time_seconds": validation_seconds+comparison_seconds+timings["batch_processing_seconds"]+timings["review_prioritization_seconds"],
             "timings": {"input_loading_seconds": input_loading_seconds, "input_validation_seconds": validation_seconds,
                         "guideline_comparison_seconds": comparison_seconds, "exact_evaluation_seconds": exact_evaluation_seconds, **dict(timings)},
             "records_per_second": len(records)/max(1e-12, validation_seconds+comparison_seconds+timings["batch_processing_seconds"]),
             "proposed_migration_count": len(migration_proposals), "review_queue_count": len(review_queue), "unresolved_count": len(unresolved),
             "model_cache_hits": counters["model_cache_hits"], "model_cache_misses": counters["model_cache_misses"],
             "model_cache_reuse_count": counters["model_cache_hits"], "peak_memory": "NOT MEASURED", "cpu_utilization": "NOT MEASURED"}
    return {"audit": audit, "results": results, "review_queue": review_queue, "migration_proposals": migration_proposals,
            "unresolved_records": unresolved, "registry": registry}
