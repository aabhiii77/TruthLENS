"""Validate and display one reproducible illustrative cost scenario."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from truthlens.benchmarking.cost_model import estimate_cost  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--currency", choices=("INR", "USD"), default="INR")
    parser.add_argument("--rate-index", type=int, choices=(0, 1, 2), default=1)
    parser.add_argument("--population", type=int, default=1000)
    parser.add_argument("--review-rate", type=float, default=.2)
    parser.add_argument("--review-minutes", type=float, default=4)
    parser.add_argument("--qa-rate", type=float, default=0)
    args = parser.parse_args()
    config = json.loads((ROOT / "configs/cost_analysis.json").read_text(encoding="utf-8"))
    rate = config["currency_rates"][args.currency][args.rate_index]
    base = config["base_assumptions"]
    result = estimate_cost(population=args.population, prevalence=.062,
        review_rate=args.review_rate, review_minutes=args.review_minutes, hourly_rate=rate,
        setup_cost=base["setup_cost"], engine_cost_per_1000=base["engine_cost_per_1000"],
        infrastructure_cost=base["infrastructure_cost"], qa_rate=args.qa_rate,
        qa_minutes=base["qa_minutes"])
    print(json.dumps({"currency": args.currency, "hypothetical_hourly_rate": rate, **result}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
