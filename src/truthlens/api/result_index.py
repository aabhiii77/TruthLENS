"""Versioned offsets into immutable JSONL with independently anchored chunk hashes."""

from contextlib import closing, contextmanager
import hashlib
import json
from itertools import zip_longest
import os
from pathlib import Path
import sqlite3
import tempfile

from truthlens.api.security_controls import StorageLimit, limit_sqlite
from truthlens.engine.migration import is_mandatory_queue_item
from truthlens.engine.service import canonical_json

INDEX = "result-index/index.sqlite3"
CATALOG = "result-index/catalog.json"
VERSION = 1
CHUNK_BYTES = 128 * 1024
MAX_ROW_BYTES = 8 * 1024**2
FILES = {
    "impact": "impact_results.jsonl",
    "queue": "review_queue.jsonl",
    "proposal": "migration_proposals.jsonl",
}
FILTER_COLUMNS = (
    "impact_status",
    "effective_method",
    "review_status",
    "abstention_reason",
    "model_id",
    "scenario_id",
    "guideline_change_type",
    "change_type",
    "previous_label_inconsistent",
    "ranking_score",
    "verified_transition",
    "review_priority",
)
APPROVAL_FIELDS = [
    "record_id",
    "previous_label",
    "updated_label",
    "guideline_id",
    "decision_id",
    "provenance",
    "approved_at",
]
APPROVAL_SQL = """SELECT d.* FROM review_decisions d WHERE d.run_id=?
AND d.decision IN ('APPROVE_PROPOSAL','ASSIGN_UPDATED_LABEL') AND d.version=(
  SELECT MAX(d2.version) FROM review_decisions d2 WHERE d2.run_id=d.run_id
  AND d2.record_id=d.record_id)
ORDER BY d.record_id"""


class IndexIntegrityError(ValueError):
    pass


class IncompatibleRankingGroups(ValueError):
    pass


def _result_keys(row):
    return tuple(
        bool(row.get(key)) if key == "previous_label_inconsistent" else row.get(key)
        for key in FILTER_COLUMNS
    )


def _entries(path, table, catalog):
    chunks = catalog["chunks"]
    digest = hashlib.sha256()
    block = hashlib.sha256()
    offset = start = 0
    fields = set()
    with path.open("rb") as source:
        for ordinal, line in enumerate(iter(lambda: source.readline(MAX_ROW_BYTES + 1), b"")):
            if len(line) > MAX_ROW_BYTES or not line.endswith(b"\n"):
                raise IndexIntegrityError("invalid artifact record size or framing")
            if offset > start and offset - start + len(line) > CHUNK_BYTES:
                chunks.append((start, offset - start, block.hexdigest()))
                start, block = offset, hashlib.sha256()
            digest.update(line)
            block.update(line)
            row = json.loads(line)
            fields.update(row)
            yield (
                ordinal,
                row["record_id"],
                len(chunks),
                offset - start,
                len(line),
                *(
                    _result_keys(row)
                    if table == "impact"
                    else (is_mandatory_queue_item(row),)
                    if table == "queue"
                    else ()
                ),
            )
            offset += len(line)
        if offset > start:
            chunks.append((start, offset - start, block.hexdigest()))
    catalog.update(size_bytes=offset, sha256=digest.hexdigest(), fields=sorted(fields))


def build_index(run_directory: Path, verified_artifacts, *, result_count=None, destination=None, budget=None):
    """Build in private storage and compare every source byte with the expected artifact."""
    destination = destination if destination is not None else run_directory
    index_directory = destination / Path(INDEX).parent
    index_directory.mkdir()
    catalog = {"version": VERSION, "tables": {}}
    index_path = destination / INDEX
    with closing(sqlite3.connect(index_path)) as db, db:
        db.execute("PRAGMA cache_size=-4096")
        db.execute("PRAGMA temp_store=FILE")
        if budget is not None:
            db.execute("PRAGMA journal_mode=OFF")
            limit_sqlite(db, budget.remaining)
        db.execute(f"PRAGMA user_version={VERSION}")
        result_columns = ",".join(
            key
            + (
                " INTEGER"
                if key == "previous_label_inconsistent"
                else " REAL"
                if key == "ranking_score"
                else " TEXT"
            )
            for key in FILTER_COLUMNS
        )
        for table, name in FILES.items():
            part = {"chunks": []}
            extra = (
                ", " + result_columns
                if table == "impact"
                else (", mandatory INTEGER NOT NULL" if table == "queue" else "")
            )
            db.execute(
                f"CREATE TABLE {table} (ordinal INTEGER PRIMARY KEY, record_id TEXT NOT NULL, "
                f"chunk INTEGER NOT NULL, offset INTEGER NOT NULL, length INTEGER NOT NULL{extra})"
            )
            placeholders = ",".join(
                "?"
                for _ in range(
                    5 + (len(FILTER_COLUMNS) if table == "impact" else int(table == "queue"))
                )
            )
            db.executemany(
                f"INSERT INTO {table} VALUES ({placeholders})",
                _entries(run_directory / name, table, part),
            )
            info = verified_artifacts[name]
            if any(part[key] != info[key] for key in ("size_bytes", "sha256")):
                raise IndexIntegrityError("artifact changed during index construction")
            part["count"] = db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            if table == "impact" and result_count is not None and part["count"] != result_count:
                raise IndexIntegrityError("artifact count differs from run summary")
            db.execute(f"CREATE UNIQUE INDEX {table}_id ON {table}(record_id)")
            catalog["tables"][table] = part
        for column in (
            "impact_status",
            "effective_method",
            "review_status",
            "model_id",
            "guideline_change_type",
            "abstention_reason",
        ):
            db.execute(f"CREATE INDEX impact_{column} ON impact({column},record_id)")
        db.execute(
            "CREATE INDEX impact_rank ON impact((ranking_score IS NULL),ranking_score DESC,record_id)"
        )
        db.execute("CREATE INDEX queue_priority ON queue(mandatory DESC,record_id)")
        for table in ("queue", "proposal"):
            if db.execute(
                f"SELECT 1 FROM {table} a LEFT JOIN impact b USING(record_id) "
                "WHERE b.record_id IS NULL LIMIT 1"
            ).fetchone():
                raise IndexIntegrityError("unmatched queue or proposal")
        if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise IndexIntegrityError("result index verification failed")
    catalog["index_bytes"] = index_path.stat().st_size
    with index_path.open("rb") as file:
        catalog["index_sha256"] = hashlib.file_digest(file, "sha256").hexdigest()
    index_path = destination / CATALOG
    payload = (canonical_json(catalog) + "\n").encode()
    if budget is not None:
        budget.use(catalog["index_bytes"] + len(payload))
    with index_path.open("xb") as file:
        file.write(payload)
        file.flush()
        os.fsync(file.fileno())
    return {"sha256": hashlib.sha256(payload).hexdigest(), "size_bytes": len(payload)}


def _readonly(path, *, immutable=False):
    return path.resolve().as_uri() + ("?mode=ro&immutable=1" if immutable else "?mode=ro")


class IndexedRun:
    def __init__(self, directory, catalog, decisions_path):
        self.directory = directory
        self.catalog = json.loads(catalog)
        self.decisions_path = decisions_path
        path = self.directory / INDEX
        if (
            self.catalog["version"] != VERSION
            or path.parent.is_symlink()
            or path.is_symlink()
            or path.stat().st_size != self.catalog["index_bytes"]
        ):
            raise IndexIntegrityError("invalid index version or size")

    @contextmanager
    def connect(self, *, decisions=False):
        with closing(
            sqlite3.connect(_readonly(self.directory / INDEX, immutable=True), uri=True)
        ) as conn:
            conn.row_factory = sqlite3.Row
            if conn.execute("PRAGMA user_version").fetchone()[0] != VERSION:
                raise IndexIntegrityError("unsupported index layout")
            if decisions:
                conn.execute("ATTACH DATABASE ? AS reviews", (_readonly(self.decisions_path),))
            conn.execute("PRAGMA query_only=ON")
            conn.execute("BEGIN")
            yield conn

    def verify_all(self):
        """Reconcile every index entry and artifact byte against the registered catalog."""
        index = self.directory / INDEX
        expected_index = self.catalog.get("index_sha256")
        if expected_index:
            with index.open("rb") as source:
                if hashlib.file_digest(source, "sha256").hexdigest() != expected_index:
                    raise IndexIntegrityError("result index checksum mismatch")
        with self.connect() as conn:
            if [row[0] for row in conn.execute("PRAGMA integrity_check")] != ["ok"]:
                raise IndexIntegrityError("result index structural check failed")
            for table, name in FILES.items():
                path = self.directory / name
                if path.is_symlink():
                    raise IndexIntegrityError("linked result artifact")
                actual = {"chunks": [], "count": 0}
                with closing(_entries(path, table, actual)) as entries:
                    indexed = conn.execute(f"SELECT * FROM {table} ORDER BY ordinal")
                    for entry, row in zip_longest(entries, indexed):
                        if row is None or entry != tuple(row):
                            raise IndexIntegrityError("missing, unexpected or changed result index entry")
                        actual["count"] += 1
                expected = dict(self.catalog["tables"][table])
                expected["chunks"] = [tuple(chunk) for chunk in expected["chunks"]]
                if actual != expected:
                    raise IndexIntegrityError("result artifact differs from registered catalog")
        return {name: self.catalog["tables"][name]["count"] for name in FILES}

    def read(self, table, entries):
        with self.reader(table) as get:
            return [get(reference) for reference in entries]

    @contextmanager
    def reader(self, table):
        part = self.catalog["tables"][table]
        path = self.directory / FILES[table]
        if path.is_symlink() or path.stat().st_size != part["size_bytes"]:
            raise IndexIntegrityError("artifact size changed")
        with path.open("rb") as stream:
            block_id, block = None, b""

            def get(reference):
                nonlocal block_id, block
                chunk, offset, length = (reference[k] for k in ("chunk", "offset", "length"))
                if not 0 <= chunk < len(part["chunks"]) or not 0 < length <= MAX_ROW_BYTES:
                    raise IndexIntegrityError("invalid index pointer")
                if chunk != block_id:
                    start, size, sha = part["chunks"][chunk]
                    stream.seek(start)
                    block = stream.read(size)
                    if len(block) != size or hashlib.sha256(block).hexdigest() != sha:
                        raise IndexIntegrityError("artifact chunk checksum mismatch")
                    block_id = chunk
                if not (0 <= offset and offset + length <= len(block)):
                    raise IndexIntegrityError("invalid record bounds")
                payload = block[offset : offset + length]
                if (offset and block[offset - 1] != 10) or not payload.endswith(b"\n"):
                    raise IndexIntegrityError("invalid record framing")
                row = json.loads(payload)
                if row["record_id"] != reference["record_id"]:
                    raise IndexIntegrityError("index record identifier mismatch")
                if table == "impact" and _result_keys(row) != tuple(
                    reference[key] for key in FILTER_COLUMNS
                ):
                    raise IndexIntegrityError("index filter metadata mismatch")
                if table == "queue" and is_mandatory_queue_item(row) != reference["mandatory"]:
                    raise IndexIntegrityError("index priority mismatch")
                return row

            yield get

    def lookup(self, record_id):
        with self.connect() as conn:
            output = []
            for table in ("impact", "proposal"):
                item = conn.execute(
                    f"SELECT * FROM {table} WHERE record_id=?", (record_id,)
                ).fetchone()
                output.append(self.read(table, (item,))[0] if item is not None else None)
            return tuple(output)

    def page(self, filters, change_type, order, offset, limit):
        if filters.keys() - {*FILTER_COLUMNS, "record_id"}:
            raise ValueError("unsupported result filter column")
        clauses = [f"{key}=?" for key in filters]
        values = list(filters.values())
        if change_type:
            clauses.append("(guideline_change_type=? OR change_type=?)")
            values.extend((change_type, change_type))
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self.connect() as conn:
            ordering = "record_id"
            if order == "ranking_score":
                groups = conn.execute(
                    "SELECT DISTINCT model_id,scenario_id FROM impact"
                    + where
                    + (" AND " if where else " WHERE ")
                    + "ranking_score IS NOT NULL LIMIT 2",
                    values,
                ).fetchall()
                if len(groups) > 1:
                    raise IncompatibleRankingGroups()
                ordering = "(ranking_score IS NULL),ranking_score DESC,record_id"
            total = (
                conn.execute("SELECT COUNT(*) FROM impact" + where, values).fetchone()[0]
                if where
                else self.catalog["tables"]["impact"]["count"]
            )
            items = self.read(
                "impact",
                conn.execute(
                    f"SELECT * FROM impact{where} ORDER BY {ordering} LIMIT ? OFFSET ?",
                    (*values, limit, min(offset, total)),
                ),
            )
        return items, total

    def queue(self, run_id, mandatory, status, offset, limit):
        latest = """COALESCE((SELECT decision FROM reviews.review_decisions
            WHERE run_id=? AND record_id=q.record_id ORDER BY version DESC LIMIT 1),'PENDING')"""
        clauses = []
        values = []
        if mandatory is not None:
            clauses.append("q.mandatory=?")
            values.append(mandatory)
        if status:
            clauses.append(f"{latest}=?")
            values.extend((run_id, status))
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self.connect(decisions=True) as conn:
            total = (
                conn.execute("SELECT COUNT(*) FROM queue q" + where, values).fetchone()[0]
                if where
                else self.catalog["tables"]["queue"]["count"]
            )
            refs = conn.execute(
                f"SELECT q.*, {latest} AS decision_status FROM queue q{where} "
                "ORDER BY q.mandatory DESC,q.record_id LIMIT ? OFFSET ?",
                (run_id, *values, limit, min(offset, total)),
            ).fetchall()
            return [
                row | {"decision_status": ref["decision_status"]}
                for row, ref in zip(self.read("queue", refs), refs, strict=True)
            ], total

    def review_progress(self, run_id):
        # Proposals and queued records are disjoint. Start from saved decisions
        # and probe the two record indexes instead of scanning every candidate.
        tables = self.catalog["tables"]
        total = tables["proposal"]["count"] + tables["queue"]["count"]
        with self.connect(decisions=True) as conn:
            counts = conn.execute(
                """WITH latest AS (
                    SELECT d.decision,
                           (EXISTS (SELECT 1 FROM proposal WHERE record_id=d.record_id)
                            OR EXISTS (SELECT 1 FROM queue WHERE record_id=d.record_id)) AS candidate
                    FROM reviews.review_decisions d WHERE d.run_id=? AND d.version=(
                        SELECT MAX(d2.version) FROM reviews.review_decisions d2
                        WHERE d2.run_id=d.run_id AND d2.record_id=d.record_id)
                )
                SELECT COUNT(CASE WHEN candidate AND decision IN (
                           'APPROVE_PROPOSAL','REJECT_PROPOSAL','CONFIRM_UNCHANGED','ASSIGN_UPDATED_LABEL'
                       ) THEN 1 END) AS completed,
                       COUNT(CASE WHEN candidate AND decision='DEFER' THEN 1 END) AS deferred,
                       COUNT(CASE WHEN decision IN ('APPROVE_PROPOSAL','ASSIGN_UPDATED_LABEL')
                           THEN 1 END) AS approved
                FROM latest""",
                (run_id,),
            ).fetchone()
        return {"total": total, "pending": total - counts["completed"] - counts["deferred"], **dict(counts)}

    def iter_export(self, table):
        if table not in FILES:
            raise ValueError("unsupported result export table")
        with self.connect() as conn, self.reader(table) as get:
            for row in conn.execute(f"SELECT * FROM {table} ORDER BY ordinal"):
                yield get(row)

    def approvals(self, run_id):
        # Snapshot stays pinned from the first SELECT through materialization.
        with (
            closing(sqlite3.connect(_readonly(self.decisions_path), uri=True)) as reviews,
            self.connect() as index,
            self.reader("impact") as get,
        ):
            reviews.row_factory = sqlite3.Row
            for row in reviews.execute(APPROVAL_SQL, (run_id,)):
                ref = index.execute(
                    "SELECT * FROM impact WHERE record_id=?", (row["record_id"],)
                ).fetchone()
                if ref is None:
                    raise IndexIntegrityError("approved record has no indexed result")
                yield approved_row(row, get(ref))


def approved_row(decision, result):
    return dict(
        record_id=decision["record_id"],
        previous_label=result.get("computed_previous_label", result.get("previous_label")),
        updated_label=decision["approved_label"],
        guideline_id=decision["guideline_id"],
        decision_id=decision["id"],
        provenance="human_operator_decision",
        approved_at=decision["created_at"],
    )


def verified_download(source, info, *, maximum=None, directory=None):
    """Copy and verify before exposing a byte, with constant-size reads."""
    if maximum is not None and info["size_bytes"] > maximum:
        raise StorageLimit("export exceeds reserved scratch space")
    output = tempfile.TemporaryFile("w+b", dir=directory)
    try:
        if source.is_symlink():
            raise IndexIntegrityError("artifact cannot be a symlink")
        digest = hashlib.sha256()
        with source.open("rb") as stream:
            while part := stream.read(CHUNK_BYTES):
                if maximum is not None and output.tell() + len(part) > maximum:
                    raise StorageLimit("export exceeds reserved scratch space")
                digest.update(part)
                output.write(part)
        if output.tell() != info["size_bytes"] or digest.hexdigest() != info["sha256"]:
            raise IndexIntegrityError("download checksum mismatch")
        output.seek(0)
        return output, info["size_bytes"], info["sha256"]
    except BaseException:
        output.close()
        raise
