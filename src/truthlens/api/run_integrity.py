"""Operator verification of a completed run independently of API pagination."""

from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import sqlite3

from truthlens.api.result_index import CATALOG, FILES, IndexIntegrityError, IndexedRun


def checked_file(root, *parts):
    path = root.joinpath(*parts)
    if not path.is_relative_to(root) or path.resolve() != path or not path.is_file():
        raise IndexIntegrityError("registered file is missing or its path is linked")
    return path


def verify_file(root, row, *parts):
    path = checked_file(root, *parts, row["storage_ref"])
    with path.open("rb") as source:
        if path.stat().st_size != row["size_bytes"] or (
            hashlib.file_digest(source, "sha256").hexdigest() != row["sha256"]
        ):
            raise IndexIntegrityError("registered file checksum or length disagrees")
    return path


def verify_run(root, run_id, *, quarantine=False):
    database = checked_file(root, "truthlens.db")
    mode = "rw" if quarantine else "ro"
    with closing(sqlite3.connect(f"{database.as_uri()}?mode={mode}", uri=True)) as sql:
        sql.row_factory = sqlite3.Row
        sql.execute("BEGIN IMMEDIATE" if quarantine else "BEGIN")
        run = sql.execute("SELECT * FROM analysis_runs WHERE id=?", (run_id,)).fetchone()
        if run is None or run["status"] != "COMPLETED":
            raise ValueError("a registered completed run is required")
        try:
            counts = verify_registered_run(root, database, sql, run)
        except (IndexIntegrityError, FileNotFoundError, ValueError, KeyError, TypeError, sqlite3.DatabaseError):
            if quarantine:
                sql.execute("""CREATE TABLE IF NOT EXISTS run_quarantine (
                    run_id TEXT PRIMARY KEY REFERENCES analysis_runs(id), detected_at TEXT NOT NULL)""")
                sql.execute("INSERT OR IGNORE INTO run_quarantine VALUES (?,?)",
                            (run_id, datetime.now(timezone.utc).isoformat()))
                sql.commit()
            raise
        return counts


def verify_registered_run(root, database, sql, run):
    dataset = sql.execute("SELECT * FROM datasets WHERE id=?", (run["dataset_id"],)).fetchone()
    if dataset is None:
        raise IndexIntegrityError("analysis source registration is missing")
    verify_file(root, dataset, "datasets", dataset["id"])
    artifacts = {row["storage_ref"]: row for row in sql.execute(
        "SELECT * FROM analysis_artifacts WHERE run_id=?", (run["id"],)
    )}
    if not {"run_manifest.json", "engine_audit.json", "unresolved_records.jsonl", *FILES.values()} <= artifacts.keys():
        raise IndexIntegrityError("required artifact registration is missing")
    directory = root / "runs" / run["id"]
    paths = {name: verify_file(root, row, "runs", run["id"]) for name, row in artifacts.items()}
    manifest = json.loads(paths["run_manifest.json"].read_bytes())
    registered = artifacts.keys() - {"run_manifest.json"}
    recorded = set(manifest["files"])
    # Legacy index backfill registers a supplemental catalog without replacing the original manifest.
    if (manifest["run_id"] != run["id"] or manifest["source_dataset_sha256"] != dataset["sha256"]
            or recorded - registered or registered - recorded - {CATALOG}):
        raise IndexIntegrityError("run manifest disagrees with source or registrations")
    for name, info in manifest["files"].items():
        if any(info[key] != artifacts[name][key] for key in ("sha256", "size_bytes")):
            raise IndexIntegrityError("run manifest artifact identity disagrees")
    summary = checked_file(directory, "run_summary.json").read_bytes()
    if (hashlib.sha256(summary).hexdigest() != manifest["summary_sha256"]
            or json.loads(summary) != json.loads(run["summary_json"])):
        raise IndexIntegrityError("run summary disagrees with registration")
    if CATALOG in paths:
        counts = IndexedRun(directory, paths[CATALOG].read_bytes(), database).verify_all()
        if counts["impact"] != dataset["record_count"]:
            raise IndexIntegrityError("result count disagrees with the source registration")
        return counts
    return {"registered_artifacts": len(artifacts)}
