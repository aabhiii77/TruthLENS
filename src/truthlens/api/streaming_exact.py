"""Stage ordered exact results and aggregate metadata with bounded memory."""

from collections import Counter
from contextlib import ExitStack
from datetime import datetime, timezone
import hashlib
from itertools import batched, islice
import os
import time
import uuid

from truthlens.engine import ENGINE_VERSION
from truthlens.engine.comparison import compare_guidelines
from truthlens.engine.detector import prepare_record
from truthlens.engine.migration import proposals
from truthlens.engine.prioritization import budget_summary, set_review_status
from truthlens.engine.registry import ModelRegistry
from truthlens.engine.schema import validate_record, validate_request
from truthlens.engine.service import canonical_json, registry_warnings

RESULTS = "impact_results.jsonl"
QUEUE = "review_queue.jsonl"
PROPOSALS = "migration_proposals.jsonl"
UNRESOLVED = "unresolved_records.jsonl"


class JsonLinesWriter:
    def __init__(self, stream, output_budget=None):
        self.output_budget = output_budget
        self.stream = stream
        self.digest = hashlib.sha256()
        self.size = 0

    def write(self, row):
        data = (canonical_json(row) + "\n").encode("utf-8")
        self.write_bytes(data)

    def write_bytes(self, data):
        if self.output_budget is not None:
            self.output_budget.use(len(data))
        self.stream.write(data)
        self.digest.update(data)
        self.size += len(data)

    def finalize(self):
        self.stream.flush()
        os.fsync(self.stream.fileno())
        return {"sha256": self.digest.hexdigest(), "size_bytes": self.size}

    def restore(self, source, expected):
        remaining = expected["size_bytes"]
        with source.open("rb") as stream:
            while remaining:
                part = stream.read(min(remaining, 65536))
                if not part:
                    raise ValueError("checkpoint prefix is truncated")
                self.write_bytes(part)
                remaining -= len(part)
        if self.digest.hexdigest() != expected["sha256"]:
            raise ValueError("checkpoint prefix checksum mismatch")


class ResultCounts:
    def __init__(self):
        self.routing = Counter()
        self.reasons = Counter()
        self.models = Counter()
        self.deferred_mandatory = 0
        self.mandatory = 0

    def add(self, row):
        self.routing[row["impact_status"]] += 1
        self.routing[f"METHOD:{row['effective_method']}"] += 1
        self.routing[f"REVIEW:{row['review_status']}"] += 1
        self.routing.update(f"REASON:{code}" for code in row["reason_codes"])
        self.reasons[row["routing_reason"] or "UNSPECIFIED"] += 1
        if row["model_id"]:
            self.models[row["model_id"]] += 1
        self.mandatory += bool(row["review_mandatory"])
        self.deferred_mandatory += bool(
            row["review_mandatory"] and row["review_status"] == "DEFERRED_BY_BUDGET"
        )

    def restore(self, state):
        self.routing.update(state["routing"])
        self.reasons.update(state["reasons"])
        self.models.update(state["models"])
        self.deferred_mandatory = state["deferred_mandatory"]
        self.mandatory = state["mandatory"]


def write_exact(
    records,
    *,
    stage,
    dataset,
    previous,
    updated,
    budget,
    config,
    run_id,
    progress,
    resume=None,
    checkpoint=None,
    output_budget=None,
):
    """Consume a validated, ordered iterator and stage files until source verification."""
    started = time.perf_counter()
    validate_request(dataset["id"], previous, updated, "EXACT", budget, config, ())
    validation_seconds = time.perf_counter() - started
    comparison_started = time.perf_counter()
    comparison = compare_guidelines(previous, updated)
    comparison_seconds = time.perf_counter() - comparison_started
    registry = ModelRegistry(
        config["model_dir"], config.get("model_registry_source"), config.get("guideline_dir")
    )
    engine_run_id = uuid.uuid4().hex
    counts = ResultCounts()
    total = 0
    artifact_counts = Counter()
    restored = 0
    eval_seconds = 0.0
    loop_started = time.perf_counter()
    with ExitStack() as stack:
        writers = {
            name: JsonLinesWriter(stack.enter_context((stage / name).open("xb")), output_budget)
            for name in (RESULTS, QUEUE, PROPOSALS, UNRESOLVED)
        }
        if resume is not None:
            directory, state = resume
            restored = state["rows"]
            if not 0 < restored <= dataset["record_count"]:
                raise ValueError("invalid checkpoint record count")
            for name, writer in writers.items():
                writer.restore(directory / name, state["files"][name])
            counts.restore(state["counts"])
            artifact_counts.update(state["artifact_counts"])
            for _ in islice(records, restored):
                total += 1
            if total != restored:
                raise ValueError("source ended before checkpoint position")
            progress(total)
        last_checkpoint = total
        for chunk in batched(records, config["batch_size"]):
            for record in chunk:
                validate_record(record, config["max_text_characters"])
                if previous["target_attribute"] not in (record.get("scores") or {}):
                    raise ValueError("EXACT mode requires the target annotation score key")
                evaluation_start = time.perf_counter()
                row, model_request = prepare_record(
                    record, run_id, "EXACT", previous, updated, comparison, registry
                )
                if model_request is not None:
                    raise ValueError("unexpected model request in EXACT mode")
                if row["effective_method"] == "EXACT_RULES":
                    eval_seconds += time.perf_counter() - evaluation_start
                # Exact analysis has no discretionary ranked candidates. Mandatory
                # records remain selected even when they exceed the total budget.
                set_review_status(row, row["review_mandatory"])
                counts.add(row)
                writers[RESULTS].write(row)
                migrations, review = proposals((row,))
                for name, rows in ((PROPOSALS, migrations), (QUEUE, review)):
                    for item in rows:
                        writers[name].write(item)
                        artifact_counts[name] += 1
                if row["impact_status"] in {"ABSTAINED", "INVALID_INPUT"}:
                    writers[UNRESOLVED].write(row)
                    artifact_counts[UNRESOLVED] += 1
                total += 1
            if total > dataset["record_count"]:
                raise ValueError("stored dataset row count changed")
            progress(total)
            if checkpoint and (
                total - last_checkpoint >= config["checkpoint_records"]
                or total == dataset["record_count"]
            ):
                checkpoint(
                    {
                        "rows": total,
                        "files": {name: writer.finalize() for name, writer in writers.items()},
                        "counts": vars(counts),
                        "artifact_counts": artifact_counts,
                    }
                )
                last_checkpoint = total
        if total != dataset["record_count"]:
            raise ValueError("stored dataset row count changed")
        files = {name: writer.finalize() for name, writer in writers.items()}
    loop_seconds = time.perf_counter() - loop_started
    budget_result = budget_summary(
        budget, total, counts.mandatory, 0, 0, counts.routing["VERIFIED_AFFECTED"], []
    )
    duration = time.perf_counter() - started
    audit = {
        "project": "TruthLens",
        "phase": "05",
        "engine_version": ENGINE_VERSION,
        "run_id": engine_run_id,
        "run_created_at_utc": datetime.now(timezone.utc).isoformat(),
        "dataset_id": dataset["id"],
        "input_dataset_sha256": dataset["sha256"],
        "previous_guideline_id": previous["guideline_id"],
        "previous_guideline_checksum": comparison["previous_checksum"],
        "updated_guideline_id": updated["guideline_id"],
        "updated_guideline_checksum": comparison["updated_checksum"],
        "guideline_comparison": comparison,
        "analysis_mode": "EXACT",
        "review_budget": budget_result,
        "input_record_count": total,
        "output_record_count": total,
        "routing_counts": dict(counts.routing),
        "model_registry": registry.audit_summary(),
        "processing_status": "COMPLETED",
        "warnings": registry_warnings(registry),
        "errors": [],
        "runtime": {key: registry.runtime[key] for key in ("python", "numpy", "scikit_learn")},
        "training_timestamp_provenance": registry.training_timestamp,
        "execution_time_seconds": duration,
        "api_execution_seconds": duration,
        "timings": {
            "input_validation_seconds": validation_seconds,
            "guideline_comparison_seconds": comparison_seconds,
            "exact_evaluation_seconds": eval_seconds,
            "stream_parse_evaluate_and_write_seconds": loop_seconds,
        },
        "records_per_second": total / max(1e-12, duration),
        "records_restored_from_checkpoint": restored,
        "proposed_migration_count": artifact_counts[PROPOSALS],
        "review_queue_count": artifact_counts[QUEUE],
        "unresolved_count": artifact_counts[UNRESOLVED],
        "model_cache_hits": 0,
        "model_cache_misses": 0,
        "model_cache_reuse_count": 0,
        "peak_memory": "NOT MEASURED",
        "cpu_utilization": "NOT MEASURED",
    }
    return audit, counts, files
