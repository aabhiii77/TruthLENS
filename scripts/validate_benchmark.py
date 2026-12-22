#!/usr/bin/env python
"""Validate an existing benchmark manifest, outputs, statistics, and leakage controls."""
import argparse
import json
import sys
from pathlib import Path

from truthlens.benchmark.validation import validate_benchmark


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("data/benchmarks"))
    parser.add_argument("--guideline-dir", type=Path, default=Path("configs/guidelines"))
    args = parser.parse_args(argv)
    try:
        result = validate_benchmark(args.output_dir, args.guideline_dir)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"Benchmark validation failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({key: value for key, value in result.items() if key != "scenario_statistics"}, indent=2))
    if not result["passed"]:
        return 3
    print("Benchmark validation passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
