"""Independently verify evidence in a stopped or quiescent workspace."""

import argparse
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from truthlens.api.run_integrity import verify_run  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("run_id")
    parser.add_argument("--quarantine-on-failure", action="store_true")
    args = parser.parse_args()
    try:
        evidence = verify_run(args.workspace.resolve(strict=True), args.run_id,
                              quarantine=args.quarantine_on_failure)
    except (OSError, ValueError, sqlite3.DatabaseError) as exc:
        parser.exit(1, f"Integrity verification failed ({type(exc).__name__}).\n")
    print(json.dumps(evidence, sort_keys=True))


if __name__ == "__main__":
    main()
