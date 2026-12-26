import hashlib
import json
from pathlib import Path

from fastapi.testclient import TestClient

from truthlens.api import main

from . import test_es5_enterprise as enterprise_helpers
from .test_es4_jobs import wait
from .test_es5_enterprise import API, start

secured_workspace = enterprise_helpers.enterprise


def test_deleted_analysis_removes_results_only_and_records_actor(secured_workspace):
    app, identities = secured_workspace
    writer = identities["alpha", "maintainer"]
    storage = app.state.workspaces["alpha"].storage.path
    with TestClient(app, headers=writer, base_url="http://localhost") as client:
        dataset, route = start(client, writer)
        assert wait(client, route, {"COMPLETED", "FAILED"})["status"] == "COMPLETED"
        report = client.get(route + "/summary").json()
        assert report["review_candidate_records"] == 1
        run = route.rsplit("/", 1)[1]
        source, = (storage / "datasets" / dataset).glob("*.csv")
        before = hashlib.sha256(source.read_bytes()).hexdigest()
        assert client.get(route + "/original-record?record_id=a").json() == {"text": None, "record_id": "a"}
        assert client.get(route + "/original-record?record_id=missing").status_code == 404
        assert client.get(route + "/original-record?record_id=a", headers=identities["beta", "admin"]).status_code == 404
        assert client.delete(API + "/datasets/" + dataset).status_code == 409
        assert client.delete(route, headers=identities["alpha", "reader"]).status_code == 403
        assert client.delete(route, headers=identities["beta", "admin"]).status_code == 404
        assert client.delete(route, headers={"Origin": "http://localhost:5199"}).status_code == 403
        assert client.delete(route).status_code == 204
        assert client.delete(route).status_code == 204
        assert not (storage / "runs" / run).exists()
        for suffix in ("", "/results", "/exports/approved_migration_patch.csv"):
            assert client.get(route + suffix).status_code == 404
        assert client.get(API + "/analyses").json()["total"] == 0
        assert hashlib.sha256(source.read_bytes()).hexdigest() == before
        events = client.get(API + "/workspace/audit", headers=identities["alpha", "admin"]).json()["items"]
        assert any(event["actor"] == "maintainer" and event["action"].startswith("DELETE ")
                   and event["outcome"] == 204 for event in events)
        assert client.delete(API + "/datasets/" + dataset).status_code == 204
        assert not source.exists()


def test_review_history_and_retention_block_deletion(secured_workspace):
    app, identities = secured_workspace
    admin = identities["alpha", "admin"]
    settings = app.state.workspaces["alpha"].app.state.config
    with TestClient(app, headers=admin, base_url="http://localhost") as client:
        _, route = start(client, admin)
        assert wait(client, route, {"COMPLETED", "FAILED"})["status"] == "COMPLETED"
        settings["run_delete_retention_days"] = 1
        assert client.delete(route).json()["error_code"] == "RETENTION_ACTIVE"
        settings["run_delete_retention_days"] = 0
        decision = client.post(route + "/reviews", json={"record_id": "a", "decision": "APPROVE_PROPOSAL"})
        assert decision.status_code == 201
        response = client.delete(route)
        assert response.status_code == 409
        assert response.json()["error_code"] == "REVIEW_HISTORY_EXISTS"
        assert len(client.get(route + "/reviews").json()["items"]) == 1


def test_deferred_file_cleanup_can_retry_without_resurrecting_run(secured_workspace, monkeypatch):
    app, identities = secured_workspace
    admin = identities["alpha", "admin"]
    workspace = app.state.workspaces["alpha"]
    with TestClient(app, headers=admin, base_url="http://localhost") as client:
        dataset, route = start(client, admin)
        assert wait(client, route, {"COMPLETED", "FAILED"})["status"] == "COMPLETED"
        run = route.rsplit("/", 1)[1]
        folder = workspace.storage.path / "runs" / run
        spec = json.loads(Path("configs/guidelines/toxicity/A01.json").read_bytes())
        workspace.app.state.db.execute("UPDATE analysis_runs SET idempotency_key=? WHERE id=?", ("once", run))
        delete_dir = main.shutil.rmtree

        def temporarily_locked(directory, *args, **kwargs):
            if directory == folder:
                raise PermissionError("test fixture lock")
            return delete_dir(directory, *args, **kwargs)

        with monkeypatch.context() as scoped:
            scoped.setattr(main.shutil, "rmtree", temporarily_locked)
            reply = client.delete(route)
            assert reply.status_code == 202 and reply.json()["cleanup_pending"]
        assert folder.exists() and client.get(route).status_code == 404
        replay = client.post(API + "/analyses", headers={"Idempotency-Key": "once"}, json={
            "dataset_id": dataset, "mode": "EXACT", "review_budget": {"type": "absolute", "value": 0},
            **{key + "_id": spec[key]["guideline_id"] for key in ("previous_guideline", "updated_guideline")},
        })
        assert replay.status_code == 409 and replay.json()["error_code"] == "ANALYSIS_DELETED"
        assert client.delete(route).status_code == 204 and not folder.exists()
