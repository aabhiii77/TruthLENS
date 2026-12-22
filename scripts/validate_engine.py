import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from truthlens.engine.registry import ModelRegistry
from truthlens.benchmark.validation import validate_benchmark


def validate_run(run_dir):
    root = Path(run_dir)
    manifest = json.loads((root / "run_manifest.json").read_text(encoding="utf-8"))
    errors = []
    if manifest.get("processing_status") != "COMPLETED":
        errors.append("run manifest is not marked completed")
    for relative, info in manifest["output_checksums"].items():
        path = root / relative
        import hashlib
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != info["sha256"] or path.stat().st_size != info["bytes"]:
            errors.append(f"output checksum mismatch: {relative}")
    results = [json.loads(x) for x in (root / "impact_results.jsonl").read_text(encoding="utf-8").splitlines()]
    if len(results) != manifest["output_record_count"] or len({x["record_id"] for x in results}) != len(results):
        errors.append("output record count or identifier uniqueness failure")
    if any(x.get("calibrated_probability") is not None for x in results):
        errors.append("uncalibrated model score represented as probability")
    if any("text" in x or "source_text" in x for x in results):
        errors.append("raw source text found in record-level results")
    queue = [json.loads(x) for x in (root / "review_queue.jsonl").read_text(encoding="utf-8").splitlines()]
    if len(queue) != sum(x.get("review_status") == "SELECTED" for x in results):
        errors.append("review queue does not match selected review statuses")
    proposals = [json.loads(x) for x in (root / "migration_proposals.jsonl").read_text(encoding="utf-8").splitlines()]
    if any(item.get("executed") is not False for item in proposals):
        errors.append("migration proposal was marked as executed")
    if errors:
        raise ValueError("; ".join(errors))
    return {"passed": True, "record_count": len(results), "checksums_checked": len(manifest["output_checksums"])}


parser = argparse.ArgumentParser(description="Validate Phase 5 trusted artifacts and optional engine run outputs")
parser.add_argument("--run-dir")
args = parser.parse_args()
try:
    benchmark = validate_benchmark("data/benchmarks", "configs/guidelines")
    if not benchmark["passed"]:
        raise ValueError("Phase 2 benchmark integrity validation failed")
    registry = ModelRegistry()
    outcome = validate_run(args.run_dir) if args.run_dir else {"passed": True, "checksums_checked": 0}
    print(f"PASS: benchmark verified; {len(registry.model_entries)} model compatibility entries; runtime compatible={registry.runtime_compatible}; run checks={outcome['checksums_checked']}.")
except Exception as exc:
    print(f"Engine validation failed: {exc}", file=sys.stderr)
    raise SystemExit(1) from exc
