from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import secrets
from threading import Barrier
import time

from fastapi.testclient import TestClient
import pytest

from scripts.workspace_backup import transfer
from truthlens.api import main
from truthlens.api.enterprise import MinuteLimit, create_enterprise_app

from .test_es2_streaming import client_for
from .test_es4_jobs import wait

API = "/api/v1"


@pytest.fixture
def enterprise(tmp_path, monkeypatch):
    principals = {}
    settings = {}
    for tenant in ("alpha", "beta"):
        settings[tenant] = {"principals": [], "retention_days": 2, "max_datasets": 2}
        for role in ("admin", "maintainer", "reviewer", "reader"):
            key = f"TEST_ES5_{tenant}_{role}".upper()
            token = secrets.token_urlsafe(32)
            monkeypatch.setenv(key, token)
            settings[tenant]["principals"].append({"id": role, "role": role, "token_env": key})
            principals[tenant, role] = {
                "Authorization": f"Bearer {token}",
                "X-TruthLENS-Workspace": tenant,
            }
    return create_enterprise_app(tmp_path, {"workspaces": settings}), principals


def start(client, headers):
    up = client.post(
        API + "/datasets",
        headers=headers,
        files={"file": ("safe.csv", b"record_id,toxicity\na,0.4\nb,0.9\n")},
    )
    assert up.status_code == 201, up.text
    ds = up.json()["dataset_id"]
    spec = json.loads(Path("configs/guidelines/toxicity/A01.json").read_bytes())
    body = {"dataset_id": ds, "mode": "EXACT", "review_budget": {"type": "absolute", "value": 0}}
    for key in ("previous_guideline", "updated_guideline"):
        assert (
            client.post(
                API + "/guidelines",
                headers=headers,
                json={
                    "guideline": spec[key],
                },
            ).status_code
            == 201
        )
        body[key + "_id"] = spec[key]["guideline_id"]
    run = client.post(API + "/analyses", headers=headers, json=body)
    assert run.status_code == 202, run.text
    return ds, API + "/analyses/" + run.json()["run_id"]


def test_roles_resources_and_review_actors(enterprise):
    app, identities = enterprise
    writer = identities["alpha", "maintainer"]
    reviewer = identities["alpha", "reviewer"]
    reader = identities["alpha", "reader"]
    admin = identities["alpha", "admin"]
    other = identities["beta", "admin"]
    with TestClient(app, headers=writer, base_url="http://localhost") as client:
        assert client.get("/readyz", headers={}).status_code == 200
        assert client.get(API + "/datasets", headers={"Authorization": ""}).status_code == 401
        assert (
            client.get(API + "/datasets", headers={"X-TruthLENS-Workspace": "beta"}).status_code
            == 401
        )
        assert (
            client.post(
                API + "/datasets", headers=reader, files={"file": ("x.csv", b"x")}
            ).status_code
            == 403
        )
        dataset, run = start(client, writer)
        assert wait(client, run, {"COMPLETED", "FAILED"})["status"] == "COMPLETED"
        assert client.get(API + "/datasets", headers=other).json()["total"] == 0
        paths = [
            API + f"/datasets/{dataset}",
            API + f"/datasets/{dataset}/preview",
            run,
            run + "/results?record_id=a",
            run + "/reviews",
            run + "/review-progress",
            run + "/exports/impact_results.jsonl",
        ]
        for path in paths:
            assert client.get(path, headers=other).status_code == 404, path
        assert client.get(run + "/results", headers=reader).headers["cache-control"] == "no-store"
        body = {"record_id": "a", "decision": "APPROVE_PROPOSAL"}
        assert client.post(run + "/reviews", headers=reader, json=body).status_code == 403
        assert client.post(run + "/reviews", headers=other, json=body).status_code == 404

        with ThreadPoolExecutor(10) as pool:
            statuses = list(
                pool.map(
                    lambda _: client.post(
                        run + "/reviews",
                        headers=reviewer,
                        json=body,
                    ).status_code,
                    range(10),
                )
            )
        assert statuses.count(201) == 1
        assert statuses.count(409) == 9
        alpha = app.state.workspaces["alpha"]
        actor = alpha.app.state.db.one("SELECT actor FROM review_attribution")
        assert actor == {"actor": "reviewer"}
        beta = app.state.workspaces["beta"]
        assert beta.app.state.db.one("SELECT count(*) n FROM review_decisions")["n"] == 0
        assert not list((beta.storage.path / "runs").glob("*"))
        patch = client.get(run + "/exports/approved_migration_patch.csv", headers=reviewer)
        assert patch.status_code == 200 and patch.content.splitlines()[1].startswith(b"a,0,1,")
        assert client.get(API + "/workspace/audit", headers=reader).status_code == 403
        events = client.get(API + "/workspace/audit", headers=admin).json()["items"]
        serialized = json.dumps(events)
        assert any(e["outcome"] == 201 and e["actor"] == "reviewer" for e in events)
        assert reviewer["Authorization"] not in serialized and "APPROVE_PROPOSAL" not in serialized


def test_quota_and_retention_never_delete_a_referenced_source(enterprise):
    app, identities = enterprise
    headers = identities["alpha", "admin"]
    with TestClient(app, headers=headers, base_url="http://localhost") as client:
        referenced, run = start(client, headers)
        assert wait(client, run, {"COMPLETED", "FAILED"})["status"] == "COMPLETED"
        file = {"file": ("safe.csv", b"record_id,toxicity\na,0.4\n")}
        unreferenced = client.post(API + "/datasets", files=file).json()["dataset_id"]
        assert client.post(API + "/datasets", files=file).status_code == 429
        workspace = app.state.workspaces["alpha"]
        old = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
        workspace.app.state.db.execute("UPDATE datasets SET created_at=?", (old,))
        assert client.get(API + "/workspace/retention").json()["eligible"] == [unreferenced]
        assert client.post(API + "/workspace/retention").json()["removed"] == [unreferenced]
        assert client.get(API + f"/datasets/{referenced}").status_code == 200
        assert client.get(API + f"/datasets/{unreferenced}").status_code == 404


def test_workspace_backup_restore_preserves_approvals(enterprise, tmp_path):
    app, identities = enterprise
    with TestClient(
        app, headers=identities["alpha", "admin"], base_url="http://localhost"
    ) as client:
        dataset, run = start(client, identities["alpha", "admin"])
        assert wait(client, run, {"COMPLETED", "FAILED"})["status"] == "COMPLETED"
        assert (
            client.post(
                run + "/reviews",
                json={
                    "record_id": "a",
                    "decision": "APPROVE_PROPOSAL",
                },
            ).status_code
            == 201
        )
        patch = client.get(run + "/exports/approved_migration_patch.csv").content
        metrics = client.get(API + "/workspace/metrics").json()
        assert metrics["runs"]["COMPLETED"] == 1
    backup = tmp_path / "backup"
    source = app.state.workspaces["alpha"].storage.path
    restored = tmp_path / "restored"
    assert transfer(source, backup)["files"] > 5
    assert transfer(backup, restored, restore=True)["files"] > 5
    with client_for(restored) as client:
        assert client.get(API + "/datasets/" + dataset).status_code == 200
        assert client.get(run + "/exports/approved_migration_patch.csv").content == patch
    with pytest.raises(ValueError, match="nonexistent destination"):
        transfer(backup, restored, restore=True)
    result = next((backup / "runs").rglob("impact_results.jsonl"))
    with result.open("ab") as stream:
        stream.write(b"x")
    with pytest.raises(ValueError, match="checksum"):
        transfer(backup, tmp_path / "corrupted-restore", restore=True)
    assert not (tmp_path / "corrupted-restore").exists()


def test_enterprise_ingress_limits_origin_host_and_private_response(enterprise):
    app, identities = enterprise
    admin = identities["alpha", "admin"]
    with TestClient(app, base_url="http://localhost", headers=admin) as client:
        assert client.get("/readyz", headers={"Host": "other.invalid"}).status_code == 400
        reply = client.get(API + "/workspace/me")
        assert reply.status_code == 200
        assert reply.headers["Cache-Control"] == "no-store"
        assert reply.headers["X-Content-Type-Options"] == "nosniff"
        assert "frame-ancestors 'none'" in reply.headers["Content-Security-Policy"]
        assert (
            client.post(
                API + "/workspace/retention", headers={"Origin": "https://other.invalid"}
            ).status_code
            == 403
        )
        large = b" " * (1024**2 + 1)
        response = client.post(API + "/guidelines", content=large)
        assert (response.status_code, response.json()["error_code"]) == (413, "REQUEST_TOO_LARGE")
        assert client.get(API + "/guidelines").json()["items"] == []
        app.state.workspaces["alpha"].request_limits["admin"] = MinuteLimit(1)
        assert client.get(API + "/workspace/me").status_code == 200
        limited = client.get(API + "/workspace/me")
        assert limited.status_code == 429 and limited.headers["Retry-After"] == "60"
        assert (
            client.get(API + "/workspace/me", headers=identities["beta", "reader"]).status_code
            == 200
        )


def test_two_workspaces_process_concurrently_in_separate_stores(enterprise, monkeypatch):
    app, identities = enterprise
    gate = Barrier(2, timeout=10)
    write = main.write_exact

    def simultaneous(*args, **kwargs):
        gate.wait()
        return write(*args, **kwargs)

    monkeypatch.setattr(main, "write_exact", simultaneous)
    with TestClient(app, base_url="http://localhost") as client:

        def journey(tenant):
            actor = identities[tenant, "maintainer"]
            _, route = start(client, actor)
            for _ in range(500):
                state = client.get(route, headers=actor).json()["status"]
                if state == "COMPLETED":
                    assert (
                        client.get(route + "/summary", headers=actor).json()[
                            "verified_affected_records"
                        ]
                        == 1
                    )
                    return route
                assert state != "FAILED"
                time.sleep(0.02)
            pytest.fail("parallel job did not complete")

        with ThreadPoolExecutor(2) as workers:
            alpha, beta = workers.map(journey, ("alpha", "beta"))
        assert client.get(alpha, headers=identities["beta", "reader"]).status_code == 404
        assert client.get(beta, headers=identities["alpha", "reader"]).status_code == 404


def test_expired_enterprise_credential_and_failure_rate(tmp_path, monkeypatch):
    live, expired = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    monkeypatch.setenv("EXAMPLE_LIVE", live)
    monkeypatch.setenv("EXAMPLE_EXPIRED", expired)
    app = create_enterprise_app(
        tmp_path,
        {
            "failed_logins_per_minute": 1,
            "workspaces": {
                "demo": {
                    "principals": [
                        {"id": "admin", "role": "admin", "token_env": "EXAMPLE_LIVE"},
                        {
                            "id": "reader",
                            "role": "reader",
                            "token_env": "EXAMPLE_EXPIRED",
                            "expires_at": (
                                datetime.now(timezone.utc) - timedelta(seconds=1)
                            ).isoformat(),
                        },
                    ]
                }
            },
        },
    )
    with TestClient(app, base_url="http://localhost") as client:
        scoped = {"X-TruthLENS-Workspace": "demo"}
        assert (
            client.get(
                API + "/workspace/me",
                headers=scoped
                | {
                    "Authorization": f"Bearer {expired}",
                },
            ).status_code
            == 401
        )
        assert client.get(API + "/workspace/me", headers=scoped).status_code == 429
        assert (
            client.get(
                API + "/workspace/me",
                headers=scoped
                | {
                    "Authorization": f"Bearer {live}",
                },
            ).status_code
            == 200
        )
