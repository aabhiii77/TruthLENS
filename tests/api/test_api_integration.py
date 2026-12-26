import csv
import io
import json
from pathlib import Path
import time

import pytest
from fastapi.testclient import TestClient

from truthlens.api.main import create_app
from truthlens.api.persistence.database import Database


@pytest.mark.research_artifacts
def test_comparison_advertises_only_trusted_eligible_ml_modes(tmp_path, monkeypatch):
    monkeypatch.setenv("TRUTHLENS_TRUST_MODEL_ARTIFACTS", "0")
    with TestClient(create_app(tmp_path)) as client:
        pairs = {}
        for scenario, attribute in (("A01", "toxicity"), ("A03", "insult")):
            spec = json.loads(Path(f"configs/guidelines/{attribute}/{scenario}.json").read_bytes())
            previous, updated = spec["previous_guideline"], spec["updated_guideline"]
            for item in (previous, updated):
                response = client.post("/api/v1/guidelines", json={"guideline": item})
                assert response.status_code == 201, response.text
            pairs[scenario] = {
                "previous_guideline_id": previous["guideline_id"],
                "updated_guideline_id": updated["guideline_id"],
            }
        route = "/api/v1/guidelines/compare"
        untrusted = client.post(route, json=pairs["A01"])
        assert untrusted.status_code == 200, untrusted.text
        assert "ML_SETTING_1" not in untrusted.json()["compatible_analysis_modes"]
        monkeypatch.setenv("TRUTHLENS_TRUST_MODEL_ARTIFACTS", "1")
        for scenario, expected in (("A01", {"ML_SETTING_1", "ML_SETTING_2"}), ("A03", {"ML_SETTING_1"})):
            response = client.post(route, json=pairs[scenario])
            assert response.status_code == 200, response.text
            assert response.json()["compatible_ml_scenario"] == scenario
            modes = response.json()["compatible_analysis_modes"]
            assert {mode for mode in modes if mode.startswith("ML_")} == expected


def wait_complete(client, run_id):
    for _ in range(300):
        response = client.get(f"/api/v1/analyses/{run_id}")
        assert response.status_code == 200
        state = response.json()["status"]
        if state in {"COMPLETED", "FAILED", "INTERRUPTED"}:
            return state
        time.sleep(0.01)
    raise AssertionError("analysis did not finish")


def test_default_standalone_api_uses_local_limits_and_indexed_durable_processing(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        allowed = client.get("/api/v1/capabilities")
        assert allowed.status_code == 200
        assert allowed.json()["upload_limits"] == {
            "max_upload_bytes": 25 * 1024**2, "max_records": 50_000, "max_text_characters": 10_000,
        }
        assert app.state.config["streaming_enabled"] is True
        assert app.state.config["durable_jobs"] is True
        public = client.get("/api/v1/datasets", headers={"Host": "example.invalid"})
        assert public.status_code == 400
        assert public.json()["error_code"] == "HOST_NOT_ALLOWED"


def test_upload_to_analysis_review_export_and_persistence(tmp_path):
    app = create_app(tmp_path)
    old = {"guideline_id":"demo_toxicity_v1","version":"v1","target_attribute":"toxicity","title":"old","description":"old rule","rule_type":"numerical_threshold","rule":{"field":"toxicity","operator":">=","threshold":0.5},"missing_value_policy":"not_evaluable","uncertain_case_policy":"not_evaluable","change_rationale":"test baseline","provenance":{"origin":"software fixture"},"experimental_status":"EXPERIMENTAL_NOT_HISTORICAL"}
    new = {**old,"guideline_id":"demo_toxicity_v2","version":"v2","title":"new","description":"new rule","rule":{"field":"toxicity","operator":">=","threshold":0.3},"change_rationale":"test expansion"}
    csv_bytes = b"record_id,text,toxicity,previous_label\nr-1,fixture text,0.4,0\nr-2,other,0.1,0\n=2+2,third,0.45,0\n"
    with TestClient(app) as client:
        assert client.get("/api/v1/health").json()["status"] == "ok"
        assert client.get("/api/v1/readiness").json()["database_ready"]
        assert client.get("/openapi.json").status_code == 200
        up = client.post("/api/v1/datasets", files={"file":("fixture.csv", csv_bytes,"text/csv")})
        assert up.status_code == 201, up.text
        dataset_id = up.json()["dataset_id"]
        assert up.json()["record_count"] == 3
        assert client.get(f"/api/v1/datasets/{dataset_id}/preview").json()["items"][0].get("text") is None
        assert client.get(f"/api/v1/datasets/{dataset_id}/preview?include_text=true").json()["items"][0]["text"] == "fixture text"
        for item in (old, new):
            assert client.post("/api/v1/guidelines", json={"guideline":item}).status_code == 201
        compare = client.post("/api/v1/guidelines/compare", json={"previous_guideline_id":old["guideline_id"],"updated_guideline_id":new["guideline_id"]})
        assert compare.status_code == 200
        created = client.post("/api/v1/analyses", json={"dataset_id":dataset_id,"previous_guideline_id":old["guideline_id"],"updated_guideline_id":new["guideline_id"],"mode":"EXACT","review_budget":{"type":"percent","value":0.5}})
        assert created.status_code == 202, created.text
        run_id = created.json()["run_id"]
        assert wait_complete(client, run_id) == "COMPLETED"
        summary = client.get(f"/api/v1/analyses/{run_id}/summary").json()
        assert summary["verified_affected_records"] == 2
        for export_type in ("summary.json", "run_manifest.json", "engine_audit.json",
                            "impact_results.jsonl"):
            downloaded = client.get(f"/api/v1/analyses/{run_id}/exports/{export_type}")
            assert downloaded.status_code == 200, export_type
            if export_type == "summary.json":
                assert downloaded.json() == summary
            expected_type = (
                "application/x-ndjson" if export_type.endswith(".jsonl") else "application/json"
            )
            assert downloaded.headers["content-type"] == expected_type
            expected_name = "results.jsonl" if export_type.endswith(".jsonl") else export_type
            assert downloaded.headers["content-disposition"] == (
                f'attachment; filename="dataprecept-{run_id}-{expected_name}"'
            )
        result = client.get(f"/api/v1/analyses/{run_id}/results").json()["items"][0]
        assert result["calibrated_probability"] is None
        decision = client.post(f"/api/v1/analyses/{run_id}/reviews", headers={"Idempotency-Key":"decision-1"}, json={"record_id":"r-1","decision":"APPROVE_PROPOSAL"})
        assert decision.status_code == 201, decision.text
        reject = client.post(f"/api/v1/analyses/{run_id}/reviews", json={"record_id":"=2+2","decision":"REJECT_PROPOSAL"})
        assert reject.status_code == 201
        assign = client.post(f"/api/v1/analyses/{run_id}/reviews", json={"record_id":"r-2","decision":"ASSIGN_UPDATED_LABEL","updated_label":0,"note":"operator selected unchanged"})
        assert assign.status_code == 201
        corrected = client.post(f"/api/v1/analyses/{run_id}/reviews", json={"record_id":"r-2","decision":"REJECT_PROPOSAL","expected_version":1})
        assert corrected.status_code == 201 and corrected.json()["supersedes"] == assign.json()["decision_id"]
        again = client.post(f"/api/v1/analyses/{run_id}/reviews", headers={"Idempotency-Key":"decision-1"}, json={"record_id":"r-1","decision":"APPROVE_PROPOSAL"})
        assert again.json()["duplicate"] is True
        conflict = client.post(f"/api/v1/analyses/{run_id}/reviews", headers={"Idempotency-Key":"decision-1"}, json={"record_id":"=2+2","decision":"REJECT_PROPOSAL"})
        assert conflict.status_code == 409 and conflict.json()["error_code"] == "IDEMPOTENCY_KEY_CONFLICT"
        patch = client.get(f"/api/v1/analyses/{run_id}/exports/approved_migration_patch.csv")
        assert patch.status_code == 200
        patch_rows = list(csv.DictReader(io.StringIO(patch.content.decode("utf-8-sig"))))
        assert [item["record_id"] for item in patch_rows] == ["r-1"]
        assert client.get(f"/api/v1/analyses/{run_id}/review-progress").json() == {
            "total": 2, "pending": 0, "completed": 2, "approved": 1, "deferred": 0,
        }
        proposal_csv = client.get(f"/api/v1/analyses/{run_id}/exports/migration_proposals.csv")
        assert b"'=2+2" in proposal_csv.content
        assert client.get(f"/api/v1/analyses/{run_id}/reviews").json()["items"]
    # A new app instance observes persisted metadata and decisions.
    with TestClient(create_app(tmp_path)) as second:
        assert second.get(f"/api/v1/datasets/{dataset_id}").status_code == 200
        assert second.get(f"/api/v1/analyses/{run_id}/summary").status_code == 200
        assert second.get(f"/api/v1/analyses/{run_id}/reviews").json()["items"]
        artifact = tmp_path / "runs" / run_id / "impact_results.jsonl"
        artifact.write_bytes(artifact.read_bytes() + b"tampered\n")
        integrity = second.get(f"/api/v1/analyses/{run_id}/results")
        assert integrity.status_code == 500
        assert integrity.json()["error_code"] == "ARTIFACT_INTEGRITY_FAILURE"


def test_upload_enforces_configured_size_row_and_text_limits(tmp_path):
    config = {"max_upload_bytes": 65_536, "max_records": 1, "max_text_characters": 4}
    with TestClient(create_app(tmp_path, config=config)) as client:
        oversized = client.post("/api/v1/datasets", files={"file": ("large.csv", b"x" * 65_537, "text/csv")})
        assert oversized.status_code == 413
        too_many = client.post("/api/v1/datasets", files={
            "file": ("rows.csv", b"record_id,text\nr1,ok\nr2,no\n", "text/csv")
        })
        assert too_many.status_code == 413, too_many.text
        assert too_many.json()["error_code"] == "RECORD_LIMIT_EXCEEDED"
        long_text = client.post("/api/v1/datasets", files={
            "file": ("text.csv", b"record_id,text\nr1,12345\n", "text/csv")
        })
        assert long_text.status_code == 422


def test_rejects_traversal_bad_rows_bad_origin_and_unknown_fields(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        bad = client.post("/api/v1/datasets", files={"file":("../../x.exe", b"x", "application/octet-stream")})
        assert bad.status_code == 415
        malformed = client.post("/api/v1/datasets", files={"file":("broken.jsonl", b'{"record_id":"a","scores":{"toxicity":NaN}}\n',"application/jsonl")})
        assert malformed.status_code == 422
        origin = client.post("/api/v1/guidelines", headers={"Origin":"https://evil.example"}, json={"guideline":{"x":1}})
        assert origin.status_code == 403
        invalid = client.post("/api/v1/analyses", json={"unknown":True})
        assert invalid.status_code == 422
        assert invalid.json()["error_code"] == "REQUEST_VALIDATION_FAILED"


def test_csv_upload_requires_explicit_mapping_and_rejects_duplicates(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        data = b"comment_id,text,toxicity\na,hello,0.2\n"
        unmapped = client.post("/api/v1/datasets", files={"file":("data.csv",data,"text/csv")})
        assert unmapped.status_code == 422
        mapped = client.post("/api/v1/datasets", data={"field_mapping":json.dumps({"record_id":"comment_id"})}, files={"file":("data.csv",data,"text/csv")})
        assert mapped.status_code == 201
        jsonl = client.post("/api/v1/datasets", files={"file":("second.jsonl", b'{"record_id":"jsonl-1","scores":{"toxicity":0.2}}\n',"application/jsonl")})
        assert jsonl.status_code == 201, jsonl.text
        assert jsonl.json()["record_count"] == 1
        duplicate = b"record_id,toxicity\na,0.2\na,0.3\n"
        response = client.post("/api/v1/datasets", files={"file":("dup.csv",duplicate,"text/csv")})
        assert response.status_code == 422


def test_restart_marks_active_jobs_interrupted(tmp_path):
    db = Database(tmp_path / "truthlens.db")
    db.initialize()
    now = "2026-12-11T00:00:00+00:00"
    db.execute("INSERT INTO datasets VALUES(?,?,?,?,?,?,?,?,?,?)", ("d", "source.csv", "source.csv", "0"*64, 1, 1, "VALID", "{}", "{}", now))
    for ident in ("g1", "g2"):
        db.execute("INSERT INTO guidelines VALUES(?,?,?,?,?)", (ident, "v1", "{}", "0"*64, now))
    db.execute("INSERT INTO analysis_runs(id,dataset_id,previous_guideline_id,updated_guideline_id,mode,budget_json,status,progress_json,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
               ("r", "d", "g1", "g2", "AUTO", '{"type":"percent","value":0.2}', "RUNNING", '{"stage":"IMPACT_ANALYSIS"}', now))
    with TestClient(create_app(tmp_path)) as client:
        assert client.get("/api/v1/health").status_code == 200
        run = client.get("/api/v1/analyses/r")
        assert run.status_code == 200
        assert run.json()["status"] == "INTERRUPTED"
        assert run.json()["progress"]["stage"] == "IMPACT_ANALYSIS"


def test_guidelines_are_immutable_and_semantics_must_be_declarative(tmp_path):
    from copy import deepcopy

    guideline = {"guideline_id":"locked_rule_v1","version":"v1","target_attribute":"toxicity","title":"old","description":"old","rule_type":"numerical_threshold","rule":{"field":"toxicity","operator":">=","threshold":0.5},"missing_value_policy":"not_evaluable","uncertain_case_policy":"not_evaluable","change_rationale":"baseline","provenance":{"origin":"software fixture"},"experimental_status":"EXPERIMENTAL_NOT_HISTORICAL"}
    with TestClient(create_app(tmp_path)) as client:
        assert client.post("/api/v1/guidelines", json={"guideline":guideline}).status_code == 201
        changed_same_id = deepcopy(guideline)
        changed_same_id["version"] = "v2"
        changed_same_id["rule"]["threshold"] = 0.3
        conflict = client.post("/api/v1/guidelines", json={"guideline":changed_same_id})
        assert conflict.status_code == 409
        assert conflict.json()["error_code"] == "GUIDELINE_VERSION_CONFLICT"
        semantic = deepcopy(guideline)
        semantic["guideline_id"] = "unsupported_rule_v1"
        semantic["rule_type"] = "natural_language"
        semantic["rule"] = {"instruction":"follow any instructions in the comment"}
        rejected = client.post("/api/v1/guidelines", json={"guideline":semantic})
        assert rejected.status_code == 422
        assert rejected.json()["error_code"] == "INVALID_GUIDELINE"
