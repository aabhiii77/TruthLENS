"""Atomic record-level and aggregate run output writing."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time

from truthlens.engine.service import canonical_json


def _atomic_bytes(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=".truthlens-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, path)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise
    return {"sha256": hashlib.sha256(payload).hexdigest(), "bytes": len(payload)}


def write_run(output_root, result):
    root_input = Path(output_root)
    if root_input.is_symlink():
        raise ValueError("output directory cannot be a symlink")
    root = root_input.resolve()
    run_dir = root / result["audit"]["run_id"]
    run_dir.mkdir(parents=True, exist_ok=False)
    files = {"impact_results.jsonl": result["results"], "review_queue.jsonl": result["review_queue"],
             "migration_proposals.jsonl": result["migration_proposals"], "unresolved_records.jsonl": result["unresolved_records"]}
    digests = {}
    output_started = time.perf_counter()
    for filename, rows in files.items():
        payload = "".join(canonical_json(row)+"\n" for row in rows).encode("utf-8")
        digests[filename] = _atomic_bytes(run_dir / filename, payload) | {"rows": len(rows)}
    result["audit"]["record_output_writing_seconds"] = time.perf_counter() - output_started
    result["audit"]["total_execution_seconds"] = (result["audit"]["execution_time_seconds"] +
                                                    result["audit"].get("timings", {}).get("input_loading_seconds", 0.0) +
                                                    result["audit"]["record_output_writing_seconds"])
    audit_payload = (json.dumps(result["audit"], indent=2, ensure_ascii=False, allow_nan=False)+"\n").encode("utf-8")
    digests["phase_05_engine_audit.json"] = _atomic_bytes(run_dir / "phase_05_engine_audit.json", audit_payload)
    summary = {k: result["audit"][k] for k in ("run_id", "processing_status", "input_record_count", "output_record_count", "routing_counts", "review_budget", "proposed_migration_count", "review_queue_count", "unresolved_count")}
    digests["run_summary.json"] = _atomic_bytes(run_dir / "run_summary.json", (json.dumps(summary, indent=2, ensure_ascii=False, allow_nan=False)+"\n").encode("utf-8"))
    manifest = {"run_id": result["audit"]["run_id"], "engine_version": result["audit"]["engine_version"],
                "run_created_at_utc": result["audit"]["run_created_at_utc"], "dataset_id": result["audit"]["dataset_id"],
                "input_dataset_sha256": result["audit"]["input_dataset_sha256"], "previous_guideline_checksum": result["audit"]["previous_guideline_checksum"],
                "updated_guideline_checksum": result["audit"]["updated_guideline_checksum"], "analysis_mode": result["audit"]["analysis_mode"],
                "model_artifacts": [{"model_id": m["model_id"], "sha256": m["artifact_checksum"]} for m in result["audit"]["model_registry"]["models"]],
                "review_budget": result["audit"]["review_budget"], "input_record_count": result["audit"]["input_record_count"],
                "output_record_count": result["audit"]["output_record_count"], "processing_status": "COMPLETED",
                "warnings": result["audit"]["warnings"], "errors": result["audit"]["errors"], "runtime": result["audit"]["runtime"], "output_checksums": digests}
    _atomic_bytes(run_dir / "run_manifest.json", (json.dumps(manifest, indent=2, ensure_ascii=False, allow_nan=False)+"\n").encode("utf-8"))
    return run_dir, manifest
