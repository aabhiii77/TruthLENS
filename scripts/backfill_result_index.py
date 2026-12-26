"""Offline activation or deactivation of an index for a completed legacy run."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import sys
import tempfile
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from truthlens.api.persistence.database import Database  # noqa: E402
from truthlens.api.result_index import CATALOG, FILES, build_index  # noqa: E402


def backfill(storage, run_id, *, deactivate=False):
    run_id = str(uuid.UUID(run_id))
    storage = storage.resolve(strict=True)
    run_dir = storage / "runs" / run_id
    if run_dir.resolve(strict=True) != run_dir or not (storage / "truthlens.db").is_file():
        raise ValueError("expected a local DataPrecept run and database")
    db = Database(storage / "truthlens.db")
    run = db.one("SELECT status,summary_json FROM analysis_runs WHERE id=?", (run_id,))
    if not run or run["status"] != "COMPLETED":
        raise ValueError("index backfill requires a completed run")
    index_dir = run_dir / Path(CATALOG).parent
    if deactivate:
        count = db.execute(
            "DELETE FROM analysis_artifacts WHERE run_id=? AND storage_ref=?", (run_id, CATALOG)
        )
        return {"deactivated": bool(count), "retained_directory": index_dir.name}
    if index_dir.exists() or index_dir.is_symlink():
        raise FileExistsError("index directory already exists")
    files = {}
    for name in FILES.values():
        path = run_dir / name
        if path.is_symlink():
            raise ValueError("run artifact cannot be a symlink")
        files[name] = db.one(
            "SELECT sha256,size_bytes FROM analysis_artifacts WHERE run_id=? AND storage_ref=?",
            (run_id, name),
        )
    if not all(files.values()):
        raise ValueError("missing approved artifact metadata")
    summary = json.loads(run["summary_json"])
    with tempfile.TemporaryDirectory(prefix="index-backfill-", dir=run_dir) as scratch:
        stage = Path(scratch)
        info = build_index(
            run_dir, files, result_count=summary["total_submitted_records"], destination=stage
        )
        (stage / index_dir.name).rename(index_dir)
        try:
            db.execute(
                "INSERT INTO analysis_artifacts VALUES (?,?,?,?,?,?,?)",
                (
                    str(uuid.uuid4()),
                    run_id,
                    "result_index",
                    CATALOG,
                    info["sha256"],
                    info["size_bytes"],
                    datetime.now(timezone.utc).isoformat(),
                ),
            )
        except Exception:
            shutil.rmtree(index_dir)
            raise
    return info


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("storage", type=Path)
    parser.add_argument("run_id")
    parser.add_argument("--deactivate", action="store_true")
    args = parser.parse_args()
    print(json.dumps(backfill(args.storage, args.run_id, deactivate=args.deactivate)))
