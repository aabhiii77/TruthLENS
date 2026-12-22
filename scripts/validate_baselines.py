#!/usr/bin/env python
"""Validate saved Phase 3 predictions, metrics, checksums and separation."""
import argparse
import json
import sys
from pathlib import Path

from truthlens.evaluation.validation import validate_baseline_run


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark-dir", type=Path, default=Path("data/benchmarks"))
    parser.add_argument("--phase2-audit", type=Path, default=Path("reports/phase_02_benchmark_audit.json"))
    parser.add_argument("--guideline-dir", type=Path, default=Path("configs/guidelines"))
    parser.add_argument("--config", type=Path, default=Path("configs/baselines.json"))
    parser.add_argument("--report", type=Path, default=Path("reports/phase_03_baseline_results.json"))
    parser.add_argument("--csv", type=Path, default=Path("reports/phase_03_baseline_comparison.csv"))
    parser.add_argument("--run-dir", type=Path, help="defaults to run directory named by the report experiment identifier")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    result = validate_baseline_run(args.benchmark_dir, args.phase2_audit, args.guideline_dir,
        args.config, args.report, args.csv, args.run_dir)
    print(json.dumps(result, indent=2), flush=True)
    return 0 if result["passed"] else 3


if __name__ == "__main__":
    sys.exit(main())
