import argparse
import hashlib
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from truthlens.engine.reporting import write_run
from truthlens.engine.schema import load_records
from truthlens.engine.service import run_analysis


def main():
    parser = argparse.ArgumentParser(description="Run local TruthLens exact impact analysis or ML review prioritization")
    parser.add_argument("--input", required=True, help="UTF-8 JSONL or CSV dataset")
    parser.add_argument("--previous-guideline", required=True)
    parser.add_argument("--updated-guideline", required=True)
    parser.add_argument("--dataset-id", default="local-dataset")
    parser.add_argument("--mode", choices=("AUTO", "EXACT", "ML_SETTING_1", "ML_SETTING_2", "REVIEW_ONLY"), default=None)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--review-budget-percent", type=float)
    group.add_argument("--review-budget-count", type=int)
    parser.add_argument("--output-dir", default="data/engine_runs")
    parser.add_argument("--batch-size", type=int)
    parser.add_argument("--config", default="configs/engine.json")
    parser.add_argument("--scenario", choices=("A01", "A02", "A03", "A04"), help="Optional assertion that guidelines match a supported scenario")
    args = parser.parse_args()
    try:
        config = json.loads(Path(args.config).read_text(encoding="utf-8"))
        if args.batch_size is not None:
            if not 1 <= args.batch_size <= config["max_batch_size"]:
                raise ValueError("batch size outside configured limits")
            config["batch_size"] = args.batch_size
        previous_path, updated_path = Path(args.previous_guideline), Path(args.updated_guideline)
        if previous_path.stat().st_size > config["max_guideline_bytes"] or updated_path.stat().st_size > config["max_guideline_bytes"]:
            raise ValueError("guideline file exceeds configured size limit")
        previous = json.loads(previous_path.read_text(encoding="utf-8"))
        updated = json.loads(updated_path.read_text(encoding="utf-8"))
        input_started = time.perf_counter()
        records = load_records(args.input, config)
        budget = ({"type": "percent", "value": args.review_budget_percent} if args.review_budget_percent is not None else
                  {"type": "absolute", "value": args.review_budget_count} if args.review_budget_count is not None else
                  {"type": "percent", "value": config["default_review_budget_percent"]})
        input_sha = hashlib.sha256(Path(args.input).read_bytes()).hexdigest()
        input_loading_seconds = time.perf_counter() - input_started
        result = run_analysis(records, dataset_id=args.dataset_id, previous=previous, updated=updated, mode=args.mode or config["default_mode"],
                              review_budget=budget, config=config, input_checksum=input_sha, input_loading_seconds=input_loading_seconds)
        if args.scenario and result["audit"]["model_registry"]:
            matched = any(x["scenario_id"] == args.scenario and x["previous_rule_signature"] == result["audit"]["guideline_comparison"]["previous_checksum"] and x["updated_rule_signature"] == result["audit"]["guideline_comparison"]["updated_checksum"] for x in result["audit"]["model_registry"]["models"])
            if not matched:
                raise ValueError("guidelines do not match the asserted supported scenario")
        run_dir, manifest = write_run(args.output_dir, result)
        print(f"Completed run {result['audit']['run_id']}: {len(records)} records, {result['audit']['review_queue_count']} review items, {result['audit']['proposed_migration_count']} migration proposals.")
        print(f"Outputs: {run_dir}")
        return 0
    except Exception as exc:
        print(f"Impact analysis failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
