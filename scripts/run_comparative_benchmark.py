"""Run the validation-primary Phase 10 analysis; never evaluates test records."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from truthlens.benchmarking.reporting import generate_reports  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="TruthLens repository root")
    parser.add_argument("--split", choices=("validation",), default="validation",
                        help="New derivations are deliberately restricted to validation")
    args = parser.parse_args()
    out = generate_reports(args.root.resolve())
    print(f"Phase 10 reports generated: {out}")
    print("Held-out test ground truth and predictions were not opened.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
