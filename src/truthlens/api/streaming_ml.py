"""Bounded explicit ML scoring and a disk-backed global review selection."""

from collections import Counter, defaultdict
from contextlib import ExitStack, closing
from datetime import datetime, timezone
from itertools import batched
import json
import sqlite3
import time
import uuid

from truthlens.api.security_controls import limit_sqlite
from truthlens.api.streaming_exact import (
    PROPOSALS,
    QUEUE,
    RESULTS,
    UNRESOLVED,
    JsonLinesWriter,
    ResultCounts,
)
from truthlens.engine import ENGINE_VERSION
from truthlens.engine.comparison import compare_guidelines
from truthlens.engine.detector import prepare_record
from truthlens.engine.migration import proposals
from truthlens.engine.prioritization import budget_summary, group_allocations, set_review_status
from truthlens.engine.registry import ModelRegistry
from truthlens.engine.schema import validate_record, validate_request
from truthlens.engine.service import canonical_json, registry_warnings, score_groups


def write_ranked(
    records, *, stage, dataset, previous, updated, mode, budget, config, run_id, progress, output_budget=None
):
    started = time.perf_counter()
    validate_request(dataset["id"], previous, updated, mode, budget, config, ())
    change = compare_guidelines(previous, updated)
    registry = ModelRegistry(
        config["model_dir"], config.get("model_registry_source"), config.get("guideline_dir")
    )
    if not registry.compatible(previous, updated, mode.removeprefix("ML_"))[0]:
        raise ValueError("no model approved for this run")
    scratch = stage / "scores.sqlite3"
    timings, cache = Counter(), Counter()
    counts, artifact_counts = ResultCounts(), Counter()
    total = 0
    mandatory = 0
    available = Counter()
    try:
        with closing(sqlite3.connect(scratch)) as sql, sql:
            sql.execute("PRAGMA cache_size=-4096")
            sql.execute("PRAGMA temp_store=FILE")
            if output_budget is not None:
                sql.execute("PRAGMA journal_mode=OFF")
                # Keep the other half available for the result streams written while scoring is open.
                limit_sqlite(sql, output_budget.remaining // 2)
            sql.execute("""CREATE TABLE scores (
                ordinal INTEGER PRIMARY KEY, record_id TEXT NOT NULL, model TEXT, scenario TEXT,
                ranking REAL, selected INTEGER NOT NULL, payload TEXT NOT NULL
            )""")
            sql.execute("CREATE UNIQUE INDEX unique_result ON scores(record_id)")
            sql.execute(
                "CREATE INDEX group_order ON scores(model,scenario,ranking DESC,record_id) WHERE ranking IS NOT NULL"
            )
            for batch in batched(records, config["batch_size"]):
                rows, pending = [], defaultdict(list)
                for source in batch:
                    validate_record(source, config["max_text_characters"])
                    if not isinstance(source.get("text"), str):
                        raise ValueError("ML analysis requires text")
                    row, request = prepare_record(
                        source, run_id, mode, previous, updated, change, registry
                    )
                    rows.append(row)
                    if request:
                        entry, setting = request
                        pending[(entry["model_id"], setting)].append((row, source, entry))
                score_groups(pending, registry, dataset["id"], previous, updated, cache, timings)
                entries = []
                for row in rows:
                    selected = row["review_mandatory"]
                    mandatory += selected
                    optional = not selected and row["impact_status"] == "ML_RANKED_UNVERIFIED"
                    model, scenario = row["model_id"], row["scenario_id"]
                    if optional:
                        available[model, scenario] += 1
                    entries.append(
                        (
                            total,
                            row["record_id"],
                            model,
                            scenario,
                            row["ranking_score"] if optional else None,
                            selected,
                            canonical_json(row),
                        )
                    )
                    total += 1
                sql.executemany("INSERT INTO scores VALUES (?,?,?,?,?,?,?)", entries)
                if total > dataset["record_count"]:
                    raise ValueError("stored dataset row count changed")
                progress(total)
            if total != dataset["record_count"]:
                raise ValueError("stored dataset row count changed")
            if output_budget is not None:
                output_budget.use(scratch.stat().st_size)
            quotas = group_allocations(available, budget, total, mandatory)
            for (model, scenario), limit in quotas.items():
                sql.execute(
                    """UPDATE scores SET selected=1 WHERE ordinal IN (
                    SELECT ordinal FROM scores WHERE model=? AND scenario=? AND ranking IS NOT NULL
                    ORDER BY ranking DESC,record_id LIMIT ?)""",
                    (model, scenario, limit),
                )
            with ExitStack() as stack:
                writers = {
                    name: JsonLinesWriter(stack.enter_context((stage / name).open("xb")), output_budget)
                    for name in (RESULTS, QUEUE, PROPOSALS, UNRESOLVED)
                }
                for ordinal, payload, selected in sql.execute(
                    "SELECT ordinal,payload,selected FROM scores ORDER BY ordinal"
                ):
                    row = json.loads(payload)
                    set_review_status(row, selected)
                    counts.add(row)
                    writers[RESULTS].write(row)
                    migrations, queue = proposals((row,))
                    for name, items in ((PROPOSALS, migrations), (QUEUE, queue)):
                        for item in items:
                            writers[name].write(item)
                            artifact_counts[name] += 1
                    if row["impact_status"] in {"ABSTAINED", "INVALID_INPUT"} or row[
                        "review_status"
                    ] in {"DEFERRED_BY_BUDGET", "UNRESOLVED_NOT_SELECTED"}:
                        writers[UNRESOLVED].write(row)
                        artifact_counts[UNRESOLVED] += 1
                    if ordinal % config["batch_size"] == 0:
                        progress(total)
                files = {name: writer.finalize() for name, writer in writers.items()}
    finally:
        scratch.unlink(missing_ok=True)
    duration = time.perf_counter() - started
    summary = budget_summary(
        budget,
        total,
        mandatory,
        sum(quotas.values()),
        counts.routing["REVIEW:DEFERRED_BY_BUDGET"],
        counts.routing["VERIFIED_AFFECTED"],
        [
            {
                "model_id": model,
                "scenario_id": scenario,
                "allocated": quota,
                "available": available[model, scenario],
            }
            for (model, scenario), quota in quotas.items()
        ],
    )
    return (
        {
            "project": "TruthLens",
            "phase": "05",
            "engine_version": ENGINE_VERSION,
            "run_id": uuid.uuid4().hex,
            "run_created_at_utc": datetime.now(timezone.utc).isoformat(),
            "dataset_id": dataset["id"],
            "input_dataset_sha256": dataset["sha256"],
            "previous_guideline_id": previous["guideline_id"],
            "previous_guideline_checksum": change["previous_checksum"],
            "updated_guideline_id": updated["guideline_id"],
            "updated_guideline_checksum": change["updated_checksum"],
            "guideline_comparison": change,
            "analysis_mode": mode,
            "review_budget": summary,
            "input_record_count": total,
            "output_record_count": total,
            "routing_counts": dict(counts.routing),
            "model_registry": registry.audit_summary(),
            "processing_status": "COMPLETED",
            "warnings": registry_warnings(registry),
            "errors": [],
            "runtime": registry.runtime,
            "training_timestamp_provenance": registry.training_timestamp,
            "execution_time_seconds": duration,
            "api_execution_seconds": duration,
            "timings": dict(timings),
            "records_per_second": total / max(1e-12, duration),
            "proposed_migration_count": artifact_counts[PROPOSALS],
            "review_queue_count": artifact_counts[QUEUE],
            "unresolved_count": artifact_counts[UNRESOLVED],
            "model_cache_hits": cache["model_cache_hits"],
            "model_cache_misses": cache["model_cache_misses"],
            "model_cache_reuse_count": cache["model_cache_hits"],
            "peak_memory": "NOT MEASURED",
            "cpu_utilization": "NOT MEASURED",
        },
        counts,
        files,
    )
