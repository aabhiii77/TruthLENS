"""Verify, back up, or restore a quiescent local workspace into a new directory."""

import argparse
from contextlib import closing, nullcontext
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from truthlens.api.run_integrity import verify_registered_run  # noqa: E402
from truthlens.api.security_controls import AuditJournal, exclusive_service, private_path  # noqa: E402

MANIFEST = "backup-manifest.json"
DATABASES = ("truthlens.db", "workspace_audit.db")
DATA_FOLDERS = ("datasets", "runs")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def checked_path(root, *parts):
    path = root.joinpath(*parts)
    if not path.is_relative_to(root) or path.resolve() != path or not path.is_file():
        raise ValueError("workspace contains a missing or linked file")
    return path


def verify_workspace(root):
    database = checked_path(root, "truthlens.db")
    with closing(
        sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.row_factory = sqlite3.Row
        if (
            db.execute("PRAGMA quick_check").fetchone()[0] != "ok"
            or db.execute("PRAGMA foreign_key_check").fetchone()
        ):
            raise ValueError("workspace database checks failed")
        if db.execute(
            "SELECT 1 FROM analysis_runs WHERE status IN ('QUEUED','VALIDATING','RUNNING')"
        ).fetchone():
            raise ValueError("drain or cancel active work before backup")
        for identifier, name, sha, size in db.execute("SELECT id,storage_ref,sha256,size_bytes FROM datasets"):
            path = checked_path(root, "datasets", identifier, name)
            if path.stat().st_size != size or digest(path) != sha:
                raise ValueError("workspace source checksum mismatch")
        for run in db.execute("SELECT * FROM analysis_runs WHERE status='COMPLETED'"):
            verify_registered_run(root, database, db, run)
    audit = root / "workspace_audit.db"
    if audit.exists():
        with closing(sqlite3.connect(checked_path(root, audit.name).as_uri() + "?mode=ro", uri=True)) as db:
            current = db.execute("SELECT 1 FROM sqlite_master WHERE name='security_events'").fetchone()
        if current:
            AuditJournal(audit).verify()


def files(root):
    output = {}
    for name in DATABASES:
        path = root / name
        if path.exists():
            output[name] = checked_path(root, name)
    for directory in DATA_FOLDERS:
        for path in (root / directory).rglob("*"):
            if path.is_symlink() or path.resolve() != path:
                raise ValueError("workspace cannot be backed up across linked paths")
            if path.is_file():
                output[path.relative_to(root).as_posix()] = path
    return output


def hash_tree(root):
    return {
        name: {"size_bytes": path.stat().st_size, "sha256": digest(path)}
        for name, path in sorted(files(root).items())
    }


def transfer(source, target, *, restore=False):
    source = source.resolve(strict=True)
    target = target.resolve()
    if source == target or target.exists() or target.is_relative_to(source):
        raise ValueError("backup and restore require a separate nonexistent destination")
    verify_workspace(source)
    existing = None
    if restore:
        existing = json.loads(checked_path(source, MANIFEST).read_bytes())
        if existing.get("format") != 1 or existing["files"] != hash_tree(source):
            raise ValueError("backup manifest differs from backup bytes")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="truthlens-workspace-", dir=target.parent) as temp:
        stage = Path(temp) / "workspace"
        stage.mkdir(mode=0o700)
        for name, path in files(source).items():
            destination = stage / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            if name in DATABASES and not restore:
                with (
                    closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as origin,
                    closing(sqlite3.connect(destination)) as replica,
                ):
                    origin.backup(replica)
            else:
                shutil.copyfile(path, destination)
        verify_workspace(stage)
        result = hash_tree(stage)
        if existing is not None and result != existing["files"]:
            raise ValueError("restored files differ from verified backup bytes")
        if not restore:
            (stage / MANIFEST).write_text(
                json.dumps({"format": 1, "files": result}, indent=2) + "\n", encoding="utf-8"
            )
        stage.rename(target)
    return {"files": len(result), "bytes": sum(info["size_bytes"] for info in result.values())}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("backup", "restore", "verify"))
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", nargs="?", type=Path)
    parser.add_argument("--service-root", type=Path,
                        help="Require a stopped production service and private source and destination")
    args = parser.parse_args()
    lock = nullcontext()
    if args.service_root:
        root = private_path(args.service_root, file=False)
        source = private_path(args.source, file=False)
        affected = args.destination if args.operation == "restore" else source
        if affected is None or affected.resolve().parent != root:
            parser.error("the production workspace must be a direct child of the service root")
        if args.destination is not None:
            private_path(args.destination.parent, file=False)
        lock = exclusive_service(root)
    with lock:
        if args.operation == "verify" and args.destination is None:
            verify_workspace(args.source.resolve(strict=True))
            print('{"verified":true}')
        elif args.operation != "verify" and args.destination is not None:
            print(json.dumps(transfer(args.source, args.destination, restore=args.operation == "restore")))
        else:
            parser.error("specify source and destination for backup or restore, or source only for verify")
