"""Verify a security journal or archive old events while the service is stopped."""

import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from truthlens.api.security_controls import (  # noqa: E402
    AuditJournal, AuditUnavailable, exclusive_service, private_path,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Root of the production service storage")
    parser.add_argument("journal", type=Path, help="Absolute path to the workspace or gateway audit database")
    parser.add_argument("--archive-to", type=Path)
    parser.add_argument("--retain-days", type=int, default=90)
    args = parser.parse_args()
    if args.retain_days < 1:
        parser.error("retain-days must be positive")
    try:
        root = private_path(args.root, file=False)
        audit = args.journal
        if (audit.resolve() != audit or not audit.is_relative_to(root)
                or audit.name not in {"workspace_audit.db", "security_audit.db"}):
            raise ValueError("select a journal within the service root")
        journal = AuditJournal(audit)
        with exclusive_service(root):
            result = journal.verify()
            if args.archive_to:
                cutoff = datetime.now(timezone.utc) - timedelta(days=args.retain_days)
                result["archived_events"] = journal.archive(cutoff.isoformat(), args.archive_to)
                result.update(journal.verify())
    except (OSError, sqlite3.Error, AuditUnavailable, ValueError) as exc:
        parser.exit(1, f"Security journal operation failed ({type(exc).__name__}).\n")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
