"""Small versioned SQLite store using parameterized SQL and explicit transactions."""
import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

SCHEMA_VERSION = 2


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)

    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=15)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def initialize(self, *, durable=False):
        with closing(self.connect()) as db, db:
            db.execute("PRAGMA journal_mode = WAL")
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)")
            version = db.execute("SELECT COALESCE(MAX(version), 0) FROM schema_migrations").fetchone()[0]
            if version > SCHEMA_VERSION:
                raise RuntimeError("Database schema is newer than this API supports")
            if version < 1:
                sql = """
                    CREATE TABLE datasets (
                        id TEXT PRIMARY KEY, storage_ref TEXT NOT NULL UNIQUE, original_filename TEXT NOT NULL,
                        sha256 TEXT NOT NULL, size_bytes INTEGER NOT NULL, record_count INTEGER NOT NULL,
                        validation_status TEXT NOT NULL, schema_json TEXT NOT NULL, mapping_json TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    );
                    CREATE TABLE guidelines (
                        id TEXT PRIMARY KEY, version TEXT NOT NULL, content_json TEXT NOT NULL,
                        sha256 TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(id, version)
                    );
                    CREATE TABLE analysis_runs (
                        id TEXT PRIMARY KEY, dataset_id TEXT NOT NULL REFERENCES datasets(id),
                        previous_guideline_id TEXT NOT NULL REFERENCES guidelines(id),
                        updated_guideline_id TEXT NOT NULL REFERENCES guidelines(id), mode TEXT NOT NULL,
                        budget_json TEXT NOT NULL, status TEXT NOT NULL, progress_json TEXT NOT NULL,
                        summary_json TEXT, created_at TEXT NOT NULL, started_at TEXT, completed_at TEXT,
                        error_json TEXT, parent_run_id TEXT REFERENCES analysis_runs(id), idempotency_key TEXT
                    );
                    CREATE UNIQUE INDEX run_idempotency ON analysis_runs(idempotency_key) WHERE idempotency_key IS NOT NULL;
                    CREATE TABLE analysis_artifacts (
                        id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES analysis_runs(id),
                        artifact_type TEXT NOT NULL, storage_ref TEXT NOT NULL, sha256 TEXT NOT NULL,
                        size_bytes INTEGER NOT NULL, created_at TEXT NOT NULL
                    );
                    CREATE TABLE review_decisions (
                        id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES analysis_runs(id),
                        record_id TEXT NOT NULL, decision TEXT NOT NULL, approved_label INTEGER,
                        version INTEGER NOT NULL, supersedes_id TEXT REFERENCES review_decisions(id),
                        note TEXT, guideline_id TEXT NOT NULL, created_at TEXT NOT NULL,
                        idempotency_key TEXT, UNIQUE(run_id, record_id, version)
                    );
                    CREATE UNIQUE INDEX review_idempotency ON review_decisions(idempotency_key) WHERE idempotency_key IS NOT NULL;
                    CREATE INDEX runs_dataset ON analysis_runs(dataset_id);
                    CREATE INDEX artifacts_run ON analysis_artifacts(run_id);
                    CREATE INDEX reviews_record ON review_decisions(run_id, record_id, version);
                """
                for statement in sql.split(";"):
                    if statement.strip():
                        db.execute(statement)
                from datetime import datetime, timezone
                db.execute("INSERT INTO schema_migrations VALUES (?, ?)", (1, datetime.now(timezone.utc).isoformat()))
            if durable and version < 2:
                from datetime import datetime, timezone
                db.execute(
                    """CREATE TABLE analysis_jobs (
                        run_id TEXT PRIMARY KEY REFERENCES analysis_runs(id),
                        fingerprint TEXT NOT NULL, owner TEXT, token TEXT, lease_until REAL,
                        attempts INTEGER NOT NULL DEFAULT 0, checkpoint TEXT
                    )"""
                )
                db.execute("CREATE INDEX job_lease ON analysis_jobs(lease_until)")
                db.execute(
                    "CREATE TABLE analysis_workers (id TEXT PRIMARY KEY, pid INTEGER, heartbeat REAL)"
                )
                db.execute("INSERT INTO schema_migrations VALUES (?,?)", (
                    2, datetime.now(timezone.utc).isoformat(),
                ))

    def one(self, sql, args=()):
        with self.connect() as db:
            row = db.execute(sql, args).fetchone()
            return dict(row) if row else None

    def all(self, sql, args=()):
        with self.connect() as db:
            return [dict(row) for row in db.execute(sql, args).fetchall()]

    def execute(self, sql, args=()):
        with self.connect() as db:
            cursor = db.execute(sql, args)
            return cursor.rowcount

    @contextmanager
    def transaction(self):
        """Run related SQL statements on one connection and commit or roll back together."""
        with self.connect() as db:
            yield db

    def json_value(self, value):
        return json.loads(value) if value is not None else None
