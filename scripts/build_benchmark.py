#!/usr/bin/env python
"""Build the deterministic Track A benchmark from verified local Phase 1 samples."""
import argparse
import json
import sys
from pathlib import Path

from truthlens.benchmark.builder import build_benchmark
from truthlens.benchmark.reporting import make_audit, write_reports
from truthlens.benchmark.validation import validate_benchmark


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, default=Path("data/raw"))
    parser.add_argument("--phase1-report", type=Path, default=Path("reports/phase_01_dataset_audit.json"))
    parser.add_argument("--output-dir", type=Path, default=Path("data/benchmarks"))
    parser.add_argument("--guideline-dir", type=Path, default=Path("configs/guidelines"))
    parser.add_argument("--report-dir", type=Path, default=Path("reports"))
    parser.add_argument("--scenario", nargs="+", help="scenario IDs such as A01 A05; default builds all configured scenarios")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--rebuild", action="store_true", help="rebuild outputs after checking the current configuration")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        print("Verifying Phase 1 sample files and manifests...", flush=True)
        result = build_benchmark(args.source_dir, args.output_dir, args.guideline_dir,
                                 args.phase1_report, args.scenario, args.seed, args.rebuild)
        print("Validating checksums, duplicate quarantine, splits, labels, and input/ground-truth separation...", flush=True)
        validation = validate_benchmark(args.output_dir, args.guideline_dir)
        audit = make_audit(result, validation, args.output_dir)
        write_reports(audit, args.report_dir)
        for sid, info in result["manifest"]["scenario_statistics"].items():
            total_affected = sum(s["affected_record_count"] for s in info["splits"].values())
            total_eligible = sum(s["eligible_records"] for s in info["splits"].values())
            status = result["manifest"]["scenario_suitability"][sid]["status"]
            print(f"{sid}: eligible={total_eligible}, affected={total_affected}, suitability={status}")
        print(json.dumps({"cached": result["cached"], "validated": validation["passed"],
                          "output_files_checked": validation["files_checked"],
                          "reports": [str(args.report_dir / "phase_02_benchmark_audit.json"),
                                      str(args.report_dir / "PHASE_02_REPORT.md")]}, indent=2))
        return 0 if validation["passed"] else 3
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"Benchmark build failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
