"""Failure-injection checks for SQLite review and analysis metadata transactions."""

import csv
import hashlib
import io
import sqlite3
import time

from fastapi.testclient import TestClient
import pytest

from truthlens.api.main import create_app
from truthlens.api.persistence.database import Database


OLD_GUIDELINE = {
    "guideline_id": "transaction_fixture_v1",
    "version": "v1",
    "target_attribute": "toxicity",
    "title": "Original threshold",
    "description": "Temporary exact-analysis fixture",
    "rule_type": "numerical_threshold",
    "rule": {"field": "toxicity", "operator": ">=", "threshold": 0.5},
    "missing_value_policy": "not_evaluable",
    "uncertain_case_policy": "not_evaluable",
    "change_rationale": "Temporary transaction fixture",
    "provenance": {"origin": "software fixture"},
    "experimental_status": "EXPERIMENTAL_NOT_HISTORICAL",
}
NEW_GUIDELINE = {
    **OLD_GUIDELINE,
    "guideline_id": "transaction_fixture_v2",
    "version": "v2",
    "title": "Updated threshold",
    "rule": {"field": "toxicity", "operator": ">=", "threshold": 0.3},
}
SOURCE_CSV = (
    b"record_id,text,toxicity,previous_label\n"
    b"r-1,fixture text,0.4,0\n"
    b"r-2,other,0.1,0\n"
    b"r-3,third,0.45,0\n"
    b"r-4,pending proposal,0.35,0\n"
)


class InjectedSQLiteFailure(RuntimeError):
    """Raised after a targeted SQL write executes but before its transaction commits."""


class FailureController:
    def __init__(
        self,
        sql_fragment: str,
        *,
        record_id: str | None = None,
        fail_on_match: int = 1,
    ):
        self.sql_fragment = sql_fragment.lower()
        self.record_id = record_id
        self.fail_on_match = fail_on_match
        self.match_count = 0
        self.armed = True
        self.triggered = False
        self.in_transaction = False
        self.rows_visible_before_failure = 0
        self.exception = ""

    def matches(self, sql: str, args: tuple) -> bool:
        if not self.armed or self.sql_fragment not in sql.lower():
            return False
        if self.record_id is not None and (len(args) <= 2 or args[2] != self.record_id):
            return False
        self.match_count += 1
        return self.match_count == self.fail_on_match


class FaultInjectingConnection:
    """Connection proxy that fails after the target statement has changed the open txn."""

    def __init__(self, connection: sqlite3.Connection, controller: FailureController):
        self.connection = connection
        self.controller = controller

    def __enter__(self):
        self.connection.__enter__()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return self.connection.__exit__(exc_type, exc_value, traceback)

    def execute(self, sql: str, args=()):
        cursor = self.connection.execute(sql, args)
        if self.controller.matches(sql, args):
            self.controller.triggered = True
            self.controller.armed = False
            self.controller.in_transaction = self.connection.in_transaction
            if "review_decisions" in self.controller.sql_fragment:
                self.controller.rows_visible_before_failure = self.connection.execute(
                    "SELECT COUNT(*) FROM review_decisions WHERE run_id=? AND record_id=?",
                    (args[1], args[2]),
                ).fetchone()[0]
            elif "analysis_artifacts" in self.controller.sql_fragment:
                self.controller.rows_visible_before_failure = self.connection.execute(
                    "SELECT COUNT(*) FROM analysis_artifacts WHERE run_id=?", (args[1],)
                ).fetchone()[0]
            self.controller.exception = "InjectedSQLiteFailure after SQL write"
            raise InjectedSQLiteFailure(self.controller.exception)
        return cursor

    def __getattr__(self, name):
        return getattr(self.connection, name)


def arm_failure(db: Database, controller: FailureController, monkeypatch):
    original_connect = db.connect

    def connect_with_failure():
        return FaultInjectingConnection(original_connect(), controller)

    monkeypatch.setattr(db, "connect", connect_with_failure)


def add_dataset_and_guidelines(client: TestClient) -> str:
    uploaded = client.post(
        "/api/v1/datasets",
        files={"file": ("transaction-fixture.csv", SOURCE_CSV, "text/csv")},
    )
    assert uploaded.status_code == 201, uploaded.text
    dataset_id = uploaded.json()["dataset_id"]
    for guideline in (OLD_GUIDELINE, NEW_GUIDELINE):
        response = client.post("/api/v1/guidelines", json={"guideline": guideline})
        assert response.status_code == 201, response.text
    return dataset_id


def add_exact_run(client: TestClient) -> tuple[str, str]:
    dataset_id = add_dataset_and_guidelines(client)
    created = client.post(
        "/api/v1/analyses",
        json={
            "dataset_id": dataset_id,
            "previous_guideline_id": OLD_GUIDELINE["guideline_id"],
            "updated_guideline_id": NEW_GUIDELINE["guideline_id"],
            "mode": "EXACT",
            "review_budget": {"type": "percent", "value": 0.5},
        },
    )
    assert created.status_code == 202, created.text
    run_id = created.json()["run_id"]
    assert wait_for_run(client, run_id) == "COMPLETED"
    return dataset_id, run_id


def wait_for_run(client: TestClient, run_id: str) -> str:
    for _ in range(500):
        response = client.get(f"/api/v1/analyses/{run_id}")
        assert response.status_code == 200, response.text
        status = response.json()["status"]
        if status in {"COMPLETED", "FAILED", "INTERRUPTED"}:
            return status
        time.sleep(0.01)
    raise AssertionError(f"analysis {run_id} did not finish")


def persisted_checks(db_path, dataset_id: str, expected_dataset_hash: str) -> None:
    fresh = Database(db_path)
    with fresh.connect() as connection:
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        actual_hash = connection.execute(
            "SELECT sha256 FROM datasets WHERE id=?", (dataset_id,)
        ).fetchone()[0]
        assert actual_hash == expected_dataset_hash


def test_review_write_failure_rolls_back_history_versions_and_approved_export(
    tmp_path, monkeypatch
):
    with TestClient(create_app(tmp_path)) as client:
        dataset_id, run_id = add_exact_run(client)
        db = client.app.state.db
        db_path = db.path
        dataset = db.one("SELECT * FROM datasets WHERE id=?", (dataset_id,))
        source_path = client.app.state.storage / "datasets" / dataset_id / dataset["storage_ref"]
        source_hash = hashlib.sha256(source_path.read_bytes()).hexdigest()
        assert source_hash == dataset["sha256"]
        assert client.get("/api/v1/capabilities").json()["automatic_relabelling"] == "DISABLED"

        controller = FailureController("INSERT INTO review_decisions", record_id="r-1")
        arm_failure(db, controller, monkeypatch)
        failed_approval = client.post(
            f"/api/v1/analyses/{run_id}/reviews",
            headers={"Idempotency-Key": "approval-r1"},
            json={"record_id": "r-1", "decision": "APPROVE_PROPOSAL"},
        )
        assert failed_approval.status_code == 409
        assert failed_approval.json()["error_code"] == "REVIEW_CONFLICT"
        assert controller.triggered and controller.in_transaction
        assert controller.rows_visible_before_failure == 1
        assert controller.exception == "InjectedSQLiteFailure after SQL write"

        fresh = Database(db_path)
        assert fresh.all(
            "SELECT * FROM review_decisions WHERE run_id=? AND record_id='r-1'", (run_id,)
        ) == []
        assert client.get(f"/api/v1/analyses/{run_id}/reviews?record_id=r-1").json()["items"] == []
        failed_patch = client.get(
            f"/api/v1/analyses/{run_id}/exports/approved_migration_patch.csv"
        )
        assert list(csv.DictReader(io.StringIO(failed_patch.content.decode("utf-8-sig")))) == []

        # A pending item and an explicit rejection are excluded from approved patches.
        rejected = client.post(
            f"/api/v1/analyses/{run_id}/reviews",
            json={"record_id": "r-3", "decision": "REJECT_PROPOSAL"},
        )
        assert rejected.status_code == 201
        assert fresh.all(
            "SELECT * FROM review_decisions WHERE run_id=? AND record_id='r-2'", (run_id,)
        ) == []
        proposal_rows = list(
            csv.DictReader(
                io.StringIO(
                    client.get(
                        f"/api/v1/analyses/{run_id}/exports/migration_proposals.csv"
                    ).content.decode("utf-8-sig")
                )
            )
        )
        assert any(item["record_id"] == "r-4" for item in proposal_rows)

        approved = client.post(
            f"/api/v1/analyses/{run_id}/reviews",
            headers={"Idempotency-Key": "approval-r1"},
            json={"record_id": "r-1", "decision": "APPROVE_PROPOSAL"},
        )
        assert approved.status_code == 201, approved.text
        assert approved.json()["version"] == 1
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                "INSERT INTO review_decisions VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    "competing-version-1",
                    run_id,
                    "r-1",
                    "REJECT_PROPOSAL",
                    None,
                    1,
                    None,
                    None,
                    NEW_GUIDELINE["guideline_id"],
                    "2026-12-13T00:00:00+00:00",
                    None,
                ),
            )
        patch = client.get(f"/api/v1/analyses/{run_id}/exports/approved_migration_patch.csv")
        rows = list(csv.DictReader(io.StringIO(patch.content.decode("utf-8-sig"))))
        assert len(rows) == 1
        assert rows[0]["record_id"] == "r-1" and rows[0]["updated_label"] == "1"
        assert {item["record_id"] for item in rows}.isdisjoint({"r-3", "r-4"})

        duplicate = client.post(
            f"/api/v1/analyses/{run_id}/reviews",
            headers={"Idempotency-Key": "approval-r1"},
            json={"record_id": "r-1", "decision": "APPROVE_PROPOSAL"},
        )
        assert duplicate.status_code == 201 and duplicate.json()["duplicate"] is True
        assert fresh.all(
            "SELECT version FROM review_decisions WHERE run_id=? AND record_id='r-1' ORDER BY version",
            (run_id,),
        ) == [{"version": 1}]

        failed_correction = FailureController("INSERT INTO review_decisions", record_id="r-1")
        arm_failure(db, failed_correction, monkeypatch)
        response = client.post(
            f"/api/v1/analyses/{run_id}/reviews",
            json={
                "record_id": "r-1",
                "decision": "ASSIGN_UPDATED_LABEL",
                "updated_label": 0,
                "expected_version": 1,
            },
        )
        assert response.status_code == 409
        assert failed_correction.triggered and failed_correction.in_transaction
        assert failed_correction.rows_visible_before_failure == 2
        assert fresh.all(
            "SELECT version,decision,approved_label FROM review_decisions WHERE run_id=? AND record_id='r-1' ORDER BY version",
            (run_id,),
        ) == [{"version": 1, "decision": "APPROVE_PROPOSAL", "approved_label": 1}]
        history = client.get(f"/api/v1/analyses/{run_id}/reviews?record_id=r-1").json()["items"]
        assert [item["version"] for item in history] == [1]
        assert list(
            csv.DictReader(
                io.StringIO(
                    client.get(
                        f"/api/v1/analyses/{run_id}/exports/approved_migration_patch.csv"
                    ).content.decode("utf-8-sig")
                )
            )
        )[0]["updated_label"] == "1"

        correction = client.post(
            f"/api/v1/analyses/{run_id}/reviews",
            json={
                "record_id": "r-1",
                "decision": "ASSIGN_UPDATED_LABEL",
                "updated_label": 0,
                "expected_version": 1,
            },
        )
        assert correction.status_code == 201 and correction.json()["version"] == 2
        assert correction.json()["supersedes"] == approved.json()["decision_id"]
        stale = client.post(
            f"/api/v1/analyses/{run_id}/reviews",
            json={"record_id": "r-1", "decision": "REJECT_PROPOSAL", "expected_version": 1},
        )
        assert stale.status_code == 409 and stale.json()["error_code"] == "REVIEW_VERSION_CONFLICT"
        history = client.get(f"/api/v1/analyses/{run_id}/reviews?record_id=r-1").json()["items"]
        assert [item["version"] for item in history] == [1, 2]
        assert history[1]["supersedes_id"] == approved.json()["decision_id"]
        patch_rows = list(
            csv.DictReader(
                io.StringIO(
                    client.get(
                        f"/api/v1/analyses/{run_id}/exports/approved_migration_patch.csv"
                    ).content.decode("utf-8-sig")
                )
            )
        )
        assert len(patch_rows) == 1 and patch_rows[0]["updated_label"] == "0"
        assert hashlib.sha256(source_path.read_bytes()).hexdigest() == source_hash
        persisted_checks(db_path, dataset_id, source_hash)


@pytest.mark.parametrize("streaming", [False, True])
def test_analysis_artifact_metadata_batch_rolls_back_after_injected_write(
    tmp_path, monkeypatch, streaming
):
    config = {"streaming_enabled": streaming, "durable_jobs": False}
    with TestClient(create_app(tmp_path, config=config)) as client:
        dataset_id, committed_run_id = add_exact_run(client)
        db = client.app.state.db
        db_path = db.path
        committed_artifacts = db.one(
            "SELECT COUNT(*) AS count FROM analysis_artifacts WHERE run_id=?",
            (committed_run_id,),
        )["count"]
        assert committed_artifacts > 0
        dataset = db.one("SELECT * FROM datasets WHERE id=?", (dataset_id,))
        source_path = client.app.state.storage / "datasets" / dataset_id / dataset["storage_ref"]
        source_hash = hashlib.sha256(source_path.read_bytes()).hexdigest()

        controller = FailureController("INSERT INTO analysis_artifacts", fail_on_match=2)
        arm_failure(db, controller, monkeypatch)
        submitted = client.post(
            "/api/v1/analyses",
            json={
                "dataset_id": dataset_id,
                "previous_guideline_id": OLD_GUIDELINE["guideline_id"],
                "updated_guideline_id": NEW_GUIDELINE["guideline_id"],
                "mode": "EXACT",
                "review_budget": {"type": "percent", "value": 0.5},
            },
        )
        assert submitted.status_code == 202, submitted.text
        failed_run_id = submitted.json()["run_id"]
        assert wait_for_run(client, failed_run_id) == "FAILED"
        assert controller.triggered and controller.in_transaction
        assert controller.rows_visible_before_failure == 2
        assert controller.exception == "InjectedSQLiteFailure after SQL write"

        fresh = Database(db_path)
        assert fresh.one("SELECT status,summary_json FROM analysis_runs WHERE id=?", (failed_run_id,)) == {
            "status": "FAILED",
            "summary_json": None,
        }
        assert fresh.all("SELECT * FROM analysis_artifacts WHERE run_id=?", (failed_run_id,)) == []
        assert fresh.one(
            "SELECT COUNT(*) AS count FROM analysis_artifacts WHERE run_id=?", (committed_run_id,)
        )["count"] == committed_artifacts

        # Only the streaming worker removes its run directory on rollback.
        orphan_output = client.app.state.storage / "runs" / failed_run_id / "impact_results.jsonl"
        assert orphan_output.is_file() is not streaming
        for endpoint in ("results", "exports/impact_results.jsonl", "exports/summary.json"):
            response = client.get(f"/api/v1/analyses/{failed_run_id}/{endpoint}")
            assert response.status_code == 409
            assert response.json()["error_code"] == "ANALYSIS_NOT_COMPLETED"
        assert hashlib.sha256(source_path.read_bytes()).hexdigest() == source_hash
        persisted_checks(db_path, dataset_id, source_hash)


def test_analysis_enqueue_failure_removes_unserviceable_queued_row(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    with TestClient(create_app(tmp_path, config={"durable_jobs": False})) as client:
        dataset_id = add_dataset_and_guidelines(client)
        db = client.app.state.db

        def reject_submission(*_args, **_kwargs):
            raise RuntimeError("injected executor submission failure")

        monkeypatch.setattr(ThreadPoolExecutor, "submit", reject_submission)
        response = client.post(
            "/api/v1/analyses",
            json={
                "dataset_id": dataset_id,
                "previous_guideline_id": OLD_GUIDELINE["guideline_id"],
                "updated_guideline_id": NEW_GUIDELINE["guideline_id"],
                "mode": "EXACT",
                "review_budget": {"type": "percent", "value": 0.5},
            },
        )
        assert response.status_code == 500
        assert response.json()["error_code"] == "INTERNAL_ERROR"
        assert db.all("SELECT * FROM analysis_runs") == []
        now = "2026-12-13T00:00:00+00:00"
        parent_run_id = "failed-parent"
        db.execute(
            "INSERT INTO analysis_runs(id,dataset_id,previous_guideline_id,updated_guideline_id,mode,budget_json,status,progress_json,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (
                parent_run_id,
                dataset_id,
                OLD_GUIDELINE["guideline_id"],
                NEW_GUIDELINE["guideline_id"],
                "EXACT",
                '{"type":"percent","value":0.5}',
                "FAILED",
                '{"stage":"FAILED"}',
                now,
            ),
        )
        retry = client.post(f"/api/v1/analyses/{parent_run_id}/retry")
        assert retry.status_code == 500
        assert retry.json()["error_code"] == "INTERNAL_ERROR"
        assert db.all("SELECT id,status FROM analysis_runs") == [
            {"id": parent_run_id, "status": "FAILED"}
        ]
        with Database(db.path).connect() as fresh_connection:
            assert fresh_connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert fresh_connection.execute("PRAGMA foreign_key_check").fetchall() == []

