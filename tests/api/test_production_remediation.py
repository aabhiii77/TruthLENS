from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import secrets
import sqlite3
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest

from truthlens.api.enterprise import create_enterprise_app
from truthlens.api.result_index import CATALOG, INDEX, IndexIntegrityError, IndexedRun
from truthlens.api.run_integrity import verify_run
from truthlens.api.security_controls import AuditJournal, AuditUnavailable

from .test_es4_jobs import wait
from .test_es5_enterprise import API, start


def write_credential(file, *, token=None, expires_in=10):
    token = token or secrets.token_urlsafe(32)
    staged = file.with_suffix(".new")
    staged.write_text(json.dumps({
        "token": token,
        "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=expires_in)).isoformat(),
    }), encoding="utf-8")
    staged.chmod(0o600)
    staged.replace(file)
    return token


@pytest.fixture
def production(tmp_path):
    root = tmp_path / "workspaces"
    root.mkdir(mode=0o700)
    certificate, key = tmp_path / "cert.pem", tmp_path / "key.pem"
    # Actual TLS is exercised with the production browser/restart harness.
    certificate.touch(mode=0o600)
    key.touch(mode=0o600)
    config = {"mode": "production", "workspaces": {}}
    credentials = {}
    for tenant in ("alpha", "beta"):
        principals = []
        for role in ("admin", "reader"):
            path = tmp_path / f"{tenant}-{role}.json"
            token = write_credential(path)
            credentials[tenant, role] = (path, token)
            principals.append({"id": role, "role": role, "credential_file": str(path)})
        config["workspaces"][tenant] = {
            "principals": principals, "allowed_origins": ["https://localhost"],
            "max_storage_bytes": 16 * 1024**2,
            "job_output_bytes": 1024**2,
            "export_scratch_bytes": 64 * 1024,
        }

    def app():
        return create_enterprise_app(root, config, certificate=certificate, key=key)

    def headers(tenant="alpha", role="admin", token=None):
        return {"Authorization": "Bearer " + (token or credentials[tenant, role][1]),
                "X-TruthLENS-Workspace": tenant}

    return root, config, credentials, app, headers


def test_production_transport_configuration_and_live_credential_lifecycle(production):
    root, config, credentials, app, headers = production
    with pytest.raises(ValueError, match="requires a TLS"):
        create_enterprise_app(root, config)
    config["workspaces"]["alpha"]["allowed_origins"] = ["http://localhost"]
    with pytest.raises(ValueError, match="production origin"):
        app()
    config["workspaces"]["alpha"]["allowed_origins"] = ["https://localhost"]
    with TestClient(app(), base_url="https://localhost") as client:
        assert client.get("http://localhost/healthz").status_code == 400
        assert client.get("/readyz").status_code == 200
        endpoint = API + "/workspace/me"
        assert client.get(endpoint, headers=headers()).json() == {"actor": "admin", "role": "admin"}
        assert client.get(API + "/workspace/audit", headers=headers(role="reader")).status_code == 403
        assert client.get(endpoint, headers=headers("beta", token=credentials["alpha", "admin"][1])).status_code == 401
        path, initial = credentials["alpha", "admin"]
        expired = write_credential(path, expires_in=-2)
        assert client.get(endpoint, headers=headers(token=expired)).status_code == 401
        rotated = write_credential(path)
        assert rotated != initial
        assert client.get(endpoint, headers=headers()).status_code == 401
        assert client.get(endpoint, headers=headers(token=rotated)).status_code == 200
        write_credential(credentials["beta", "reader"][0], token=rotated)
        assert client.get(endpoint, headers=headers(token=rotated)).status_code == 401
        path.unlink()
        assert client.get(endpoint, headers=headers(token=rotated)).status_code == 401
        gateway = AuditJournal(root / "security_audit.db")
        assert gateway.verify()["last_sequence"] >= 4
        assert rotated.encode() not in (root / "security_audit.db").read_bytes()


def test_audit_loss_fails_readiness_and_denies_a_new_upload(production):
    root, _, _, app, headers = production
    with TestClient(app(), base_url="https://localhost", headers=headers()) as client:
        assert client.get("/readyz").status_code == 200
        journal = root / "alpha/workspace_audit.db"
        journal.rename(journal.with_suffix(".saved"))
        assert client.get("/readyz").status_code == 503
        response = client.post(API + "/datasets", files={"file": ("safe.csv", b"record_id,toxicity\na,0.4\n")})
        assert response.status_code == 503 and response.json()["error_code"] == "AUDIT_UNAVAILABLE"
        with sqlite3.connect(root / "alpha/truthlens.db") as db:
            assert db.execute("SELECT COUNT(*) FROM datasets").fetchone()[0] == 0
    with pytest.raises(AuditUnavailable, match="previously initialized"):
        with TestClient(app(), base_url="https://localhost"):
            pytest.fail("service must not replace the lost journal")


def test_audit_retention_preserves_chain_and_detects_modified_event(tmp_path):
    journal = AuditJournal(tmp_path / "journal.db")
    journal.initialize()
    journal.append("admin", "GET workspace/audit", 200, "trace-a")
    stamp = (datetime.now(timezone.utc) + timedelta(seconds=1)).isoformat()
    archive = tmp_path / "archive.jsonl"
    assert journal.archive(stamp, archive) == 1
    chain = [json.loads(line) for line in archive.read_text().splitlines()]
    journal.append("reviewer", "POST reviews", 201, "trace-b")
    rows = journal.recent("")
    assert rows[0]["previous"] == chain[-1]["digest"]
    assert journal.verify()["last_sequence"] == 2
    with journal.connect() as db:
        db.execute("UPDATE security_events SET outcome=202")
    with pytest.raises(AuditUnavailable, match="digest mismatch"):
        journal.verify()


def test_output_reservation_serializes_competing_admissions_and_preserves_source(production):
    root, config, _, app, headers = production
    config["workspaces"]["alpha"]["max_storage_bytes"] = 1800 * 1024
    # A paused local dispatcher keeps the reservations observable during both admissions.
    config["mode"] = "local"
    monkey_tokens = {}
    for spec in config["workspaces"].values():
        spec["workers_enabled"] = False
        for principal in spec["principals"]:
            file = Path(principal.pop("credential_file"))
            monkey_tokens[key := file.stem] = json.loads(file.read_bytes())["token"]
            principal["token_env"] = key
    with patch.dict("os.environ", monkey_tokens), TestClient(app(), base_url="http://localhost", headers=headers()) as client:
        dataset, run = start(client, headers())
        source = root / "alpha/datasets" / dataset / "source.csv"
        before = next(source.parent.glob("*.csv")).read_bytes()
        spec = json.loads(Path("configs/guidelines/toxicity/A01.json").read_bytes())
        body = {"dataset_id": dataset, "mode": "EXACT", "review_budget": {"type": "absolute", "value": 0},
                **{f"{name}_guideline_id": spec[f"{name}_guideline"]["guideline_id"]
                   for name in ("previous", "updated")}}
        with ThreadPoolExecutor(2) as pool:
            rejected = list(pool.map(lambda _: client.post(API + "/analyses", json=body), range(2)))
        assert all(r.status_code == 429 and r.json()["error_code"] == "STORAGE_CAPACITY_EXCEEDED" for r in rejected)
        assert client.post(run + "/cancel").status_code == 200
        with ThreadPoolExecutor(2) as pool:
            responses = list(pool.map(lambda _: client.post(API + "/analyses", json=body), range(2)))
        assert sorted(response.status_code for response in responses) == [202, 429]
        assert next(source.parent.glob("*.csv")).read_bytes() == before


def test_whole_run_verification_quarantines_missing_index_rows(production):
    root, _, _, app, headers = production
    with TestClient(app(), base_url="https://localhost", headers=headers()) as client:
        _, route = start(client, headers())
        assert wait(client, route, {"COMPLETED", "FAILED"})["status"] == "COMPLETED"
        run_id = route.rsplit("/", 1)[1]
        workspace = root / "alpha"
        assert verify_run(workspace, run_id)["impact"] == 2
        index = workspace / "runs" / run_id / INDEX
        directory = workspace / "runs" / run_id
        older_catalog = json.loads((directory / CATALOG).read_bytes())
        older_catalog.pop("index_sha256")
        with sqlite3.connect(index) as db:
            db.execute("DELETE FROM impact WHERE ordinal=1")
        with pytest.raises(IndexIntegrityError, match="missing, unexpected or changed"):
            IndexedRun(directory, json.dumps(older_catalog), workspace / "truthlens.db").verify_all()
        with pytest.raises(IndexIntegrityError, match="index checksum mismatch"):
            verify_run(workspace, run_id, quarantine=True)
        for path in ("/results", "/exports/impact_results.jsonl", "/reviews"):
            result = client.get(route + path)
            assert result.status_code == 409 and result.json()["error_code"] == "ARTIFACT_QUARANTINED"
        assert index.is_file()


def test_output_and_export_budgets_leave_registered_evidence_consistent(production):
    root, config, _, app, headers = production
    config["workspaces"]["alpha"]["job_output_bytes"] = 64
    config["workspaces"]["beta"]["export_scratch_bytes"] = 8
    with TestClient(app(), base_url="https://localhost", headers=headers()) as client:
        _, tiny = start(client, headers())
        deadline = wait(client, tiny, {"COMPLETED", "FAILED"})
        assert deadline["status"] == "FAILED"
        assert client.get(tiny + "/results", headers=headers()).status_code == 409
        assert not (root / "alpha/runs" / deadline["run_id"]).exists()

        _, run = start(client, headers("beta"))
        client.headers.update(headers("beta"))
        assert wait(client, run, {"COMPLETED", "FAILED"})["status"] == "COMPLETED"
        for name in ("impact_results.jsonl", "review_queue.csv", "impact_results.jsonl"):
            rejected = client.get(f"{run}/exports/{name}", headers=headers("beta"))
            assert rejected.status_code == 429
            assert rejected.json()["error_code"] == "STORAGE_CAPACITY_EXCEEDED"
        assert client.get(run + "/results", headers=headers("beta")).json()["total"] == 2
        assert not list((root / "beta/export-scratch").iterdir())
