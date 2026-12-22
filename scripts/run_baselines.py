#!/usr/bin/env python
"""Run frozen deterministic baselines against the existing Phase 2 benchmark."""
import argparse
import json
import sys
from pathlib import Path

from truthlens.evaluation.evaluator import run_baseline_experiment
from truthlens.evaluation.reporting import write_phase3_report


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark-dir", type=Path, default=Path("data/benchmarks"))
    parser.add_argument("--source-dir", type=Path, default=Path("data/raw"))
    parser.add_argument("--phase2-audit", type=Path, default=Path("reports/phase_02_benchmark_audit.json"))
    parser.add_argument("--guideline-dir", type=Path, default=Path("configs/guidelines"))
    parser.add_argument("--config", type=Path, default=Path("configs/baselines.json"))
    parser.add_argument("--lexical-config", type=Path)
    parser.add_argument("--report-dir", type=Path, default=Path("reports"))
    parser.add_argument("--baseline", nargs="+", choices=["R01", "B01", "B02", "B03", "B04", "P01", "P02"])
    parser.add_argument("--scenario", nargs="+", choices=["A01", "A02", "A03", "A04", "A05"])
    parser.add_argument("--setting", nargs="+", choices=["SETTING_1", "SETTING_2"])
    parser.add_argument("--split", nargs="+", choices=["train", "validation", "test"])
    parser.add_argument("--seeds", "--seed", dest="seeds", nargs="+", type=int,
                        help="override the frozen default random seeds (default: 42 43 44 45 46)")
    parser.add_argument("--review-budgets", nargs="+", type=float,
                        help="select an ascending subset of frozen budgets (0.05 0.10 0.20 0.30 0.50 1.00)")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        print("Verifying Phase 2 benchmark, checksums, splits, scenarios and duplicate exclusions...", flush=True)
        print("Generating and freezing score-blind rankings before loading evaluation ground truth...", flush=True)
        run = run_baseline_experiment(args.benchmark_dir, args.source_dir, args.phase2_audit,
            args.guideline_dir, args.config, args.lexical_config, args.report_dir,
            args.baseline, args.scenario, args.setting, args.split, args.seeds, args.review_budgets)
        write_phase3_report(run["result"], args.report_dir, run["result"].get("verification"))
        result = run["result"]
        print(json.dumps({"cached": run["cached"], "experiment_id": run["experiment_id"],
            "status": result["status"], "candidate_metric_rows": len(result["candidate_metrics"]),
            "reference_comparisons": len(result["reference_consistency_results"]),
            "total_seconds": result["execution_time_seconds"]["total"],
            "reports": [str(args.report_dir / "phase_03_baseline_results.json"),
                        str(args.report_dir / "phase_03_baseline_comparison.csv"),
                        str(args.report_dir / "PHASE_03_REPORT.md")]}, indent=2), flush=True)
        return 0 if result["status"] == "PASS" else 3
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"Baseline run failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
