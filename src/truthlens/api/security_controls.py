"""Controls shared by the single-host enterprise gateway and its workers."""

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
from hmac import compare_digest
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import threading
from urllib.parse import urlsplit


class StorageLimit(OSError):
    """An operation exhausted its allocated disk budget."""


def private_path(path, *, file):
    path = Path(path)
    if not path.is_absolute() or path.resolve() != path or not (
        path.is_file() if file else path.is_dir()
    ):
        raise ValueError("expected an absolute, existing private path without links")
    if os.name == "posix":
        info = path.stat()
        if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o077:
            raise ValueError("private path must belong to the service and exclude group and other access")
    return path


def validate_production(config, root, certificate, key):
    if config.get("mode", "local") not in {"local", "production"}:
        raise ValueError("invalid enterprise mode")
    if config.get("mode") != "production":
        return
    private_path(Path(root), file=False)
    if not certificate or not key:
        raise ValueError("production mode requires a TLS certificate and private key")
    private_path(Path(key), file=True)
    if not Path(certificate).is_file():
        raise ValueError("production TLS certificate is unavailable")
    for workspace in config["workspaces"].values():
        if workspace.get("workers_enabled", True) is not True:
            raise ValueError("production mode uses workers managed by the workspace service")
        for setting in ("max_storage_bytes", "job_output_bytes", "export_scratch_bytes"):
            if type(workspace.get(setting)) is not int or workspace[setting] <= 0:
                raise ValueError(f"production requires an explicit positive {setting}")
        if workspace["job_output_bytes"] + workspace["export_scratch_bytes"] >= workspace["max_storage_bytes"]:
            raise ValueError("storage quota must cover reserved output and scratch budgets")
        origins = workspace.get("allowed_origins")
        if not isinstance(origins, list) or not origins:
            raise ValueError("production requires explicit HTTPS origins")
        for origin in origins:
            parts = urlsplit(origin)
            if (parts.scheme != "https" or not parts.hostname or parts.username is not None
                    or parts.path or parts.query or parts.fragment or "*" in origin):
                raise ValueError("invalid production origin")
        for principal in workspace["principals"]:
            if "credential_file" not in principal or "token_env" in principal:
                raise ValueError("production requires individual credential files")


def credential(path):
    """Read a separately provisioned, expiring credential without retaining it."""
    with private_path(path, file=True).open("rb") as source:
        raw = source.read(4097)
    if len(raw) > 4096:
        raise ValueError("credential file bounds exceeded")
    obj = json.loads(raw)
    secret = obj["token"]
    expiry = datetime.fromisoformat(obj["expires_at"])
    if not re.fullmatch(r"[A-Za-z0-9_-]{43,512}", secret) or expiry.tzinfo is None:
        raise ValueError("credential must contain a strong token and a timezone-aware expiry")
    return secret.encode("ascii"), expiry


def matches_credential(path, supplied, now):
    try:
        secret, expires = credential(path)
        return now < expires and compare_digest(secret, supplied)
    except (OSError, ValueError, KeyError, TypeError):
        # Rotation can replace the file atomically. A deleted or invalid file
        # revokes the credential immediately.
        return False


@contextmanager
def exclusive_service(root):
    lock = root / ".service.lock"
    if lock.is_symlink():
        raise ValueError("linked service lock is forbidden")
    with lock.open("a+b") as file:
        if not file.tell():
            file.write(b"0")
            file.flush()
        file.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


class ByteBudget:
    def __init__(self, maximum):
        self.remaining = maximum

    def use(self, count):
        if count > self.remaining:
            raise StorageLimit("reserved output space exhausted")
        self.remaining -= count


def tree_bytes(path):
    total = 0
    for item in path.rglob("*"):
        try:
            info = item.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISREG(info.st_mode):
            total += info.st_size
    return total


def limit_sqlite(con, maximum):
    pages = maximum // con.execute("PRAGMA page_size").fetchone()[0]
    if pages < con.execute("PRAGMA page_count").fetchone()[0] + 2:
        raise StorageLimit("insufficient bytes reserved for SQLite output")
    con.execute(f"PRAGMA max_page_count={pages}")


GENESIS = "0" * 64


def event_hash(row):
    return hashlib.sha256(json.dumps(row, ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()


class AuditUnavailable(RuntimeError):
    pass


class AuditJournal:
    def __init__(self, path):
        self.path = path
        self.healthy = False
        self.lock = threading.Lock()

    @contextmanager
    def connect(self, *, create=False):
        if self.path.is_symlink():
            raise AuditUnavailable("linked audit journal")
        # mode=rw stops SQLite from silently replacing a lost journal.
        uri = self.path.resolve().as_uri() + ("?mode=rwc" if create else "?mode=rw")
        con = sqlite3.connect(uri, uri=True, timeout=3)
        con.row_factory = sqlite3.Row
        try:
            with con:
                yield con
        finally:
            con.close()

    def initialize(self):
        sentinel = self.path.with_suffix(".initialized")
        if sentinel.exists() and not self.path.is_file():
            raise AuditUnavailable("previously initialized audit journal is missing")
        with self.connect(create=True) as con:
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("""CREATE TABLE IF NOT EXISTS security_events (
                seq INTEGER PRIMARY KEY, timestamp TEXT NOT NULL, actor TEXT NOT NULL,
                action TEXT NOT NULL, outcome INTEGER NOT NULL, request_id TEXT NOT NULL,
                previous TEXT NOT NULL, digest TEXT NOT NULL)""")
            con.execute("""CREATE TABLE IF NOT EXISTS security_head (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1), seq INTEGER NOT NULL,
                digest TEXT NOT NULL)""")
            con.execute("INSERT OR IGNORE INTO security_head VALUES (1,0,?)", (GENESIS,))
            con.execute("""CREATE TABLE IF NOT EXISTS security_anchor (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1), seq INTEGER NOT NULL,
                digest TEXT NOT NULL)""")
            con.execute("INSERT OR IGNORE INTO security_anchor VALUES (1,0,?)", (GENESIS,))
        self.verify()
        if not sentinel.exists():
            with sentinel.open("xb") as out:
                out.flush()
                os.fsync(out.fileno())

    @staticmethod
    def check_head(con):
        head = con.execute("SELECT seq,digest FROM security_head WHERE singleton=1").fetchone()
        last = con.execute("SELECT seq,digest FROM security_events ORDER BY seq DESC LIMIT 1").fetchone()
        if last is None:
            last = con.execute("SELECT seq,digest FROM security_anchor WHERE singleton=1").fetchone()
        if head is None or last is None or tuple(last) != tuple(head):
            raise AuditUnavailable("audit head does not match")
        return tuple(head)

    def probe(self):
        try:
            with self.connect() as con:
                con.execute("BEGIN")
                self.check_head(con)
        except (sqlite3.Error, OSError, AuditUnavailable):
            self.healthy = False
        return self.healthy

    def append(self, actor, action, outcome, request_id):
        try:
            with self.lock, self.connect() as con:
                con.execute("BEGIN IMMEDIATE")
                seq, previous = self.check_head(con)
                entry = (seq + 1, datetime.now(timezone.utc).isoformat(), actor, action,
                         outcome, request_id, previous)
                digest = event_hash(entry)
                con.execute("INSERT INTO security_events VALUES (?,?,?,?,?,?,?,?)", (*entry, digest))
                con.execute("UPDATE security_head SET seq=?,digest=? WHERE singleton=1", (seq + 1, digest))
            self.healthy = True
        except (sqlite3.Error, OSError, TypeError, AuditUnavailable) as exc:
            self.healthy = False
            raise AuditUnavailable("audit journal unavailable") from exc

    def verify(self):
        with self.connect() as con:
            con.execute("BEGIN")
            start, _ = self.verify_range(con)
            head = con.execute("SELECT seq,digest FROM security_head WHERE singleton=1").fetchone()
            if head is None or tuple(head) != start:
                raise AuditUnavailable("audit head does not match verified journal")
        self.healthy = True
        return {"last_sequence": start[0], "head_sha256": start[1]}

    @staticmethod
    def verify_range(con, cutoff=None, output=None):
        seq, previous = tuple(con.execute("SELECT seq,digest FROM security_anchor WHERE singleton=1").fetchone())
        anchor = (seq, previous)
        if output is not None:
            output.write(json.dumps({"anchor": anchor}) + "\n")
        for row in con.execute("SELECT * FROM security_events ORDER BY seq"):
            if cutoff is not None and row["timestamp"] >= cutoff:
                break
            *fields, digest = tuple(row)
            seq += 1
            if fields[0] != seq or fields[-1] != previous or event_hash(fields) != digest:
                raise AuditUnavailable("audit continuity or digest mismatch")
            if output is not None:
                output.write(json.dumps(dict(row)) + "\n")
            previous = digest
        return (seq, previous), seq - anchor[0]

    def archive(self, cutoff, destination):
        """Retire a verified prefix while preserving an evidence file and chain anchor."""
        private_path(destination.parent, file=False)
        self.verify()
        with self.lock, self.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            _, count = self.verify_range(con, cutoff)
            if not count:
                return 0
            with os.fdopen(os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600),
                           "w", encoding="utf-8", newline="\n") as archive:
                (seq, digest), count = self.verify_range(con, cutoff, archive)
                archive.flush()
                os.fsync(archive.fileno())
            if os.name == "posix":
                directory = os.open(destination.parent, os.O_RDONLY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
            con.execute("UPDATE security_anchor SET seq=?,digest=? WHERE singleton=1", (seq, digest))
            con.execute("DELETE FROM security_events WHERE seq<=?", (seq,))
            return count

    def recent(self, cutoff):
        try:
            with self.connect() as con:
                return [dict(row) for row in con.execute(
                    "SELECT * FROM security_events WHERE timestamp>=? ORDER BY seq DESC LIMIT 100",
                    (cutoff,),
                )]
        except (sqlite3.Error, OSError) as exc:
            self.healthy = False
            raise AuditUnavailable("audit journal cannot be read") from exc
