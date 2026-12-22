import hashlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from truthlens.api.main import create_app

from .test_api_integration import wait_complete


DEMO_CSV = (
    b"record_id,text,toxicity\n"
    b"r-1,Example comment for threshold migration.,0.40\n"
    b"r-2,Example comment for unchanged label.,0.80\n"
)


def upload(client, filename, payload, mapping=None):
    response = client.post(
        "/api/v1/datasets",
        files={"file": (filename, payload)},
        data={"field_mapping": json.dumps(mapping)} if mapping else None,
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_demo_schema_and_exact_analysis(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        dataset = upload(client, "truthlens_demo.csv", DEMO_CSV)
        path = f"/api/v1/datasets/{dataset['dataset_id']}"
        schema = client.get(f"{path}/schema").json()
        preview = client.get(f"{path}/preview?limit=2").json()["items"]
        assert [row["scores"] for row in preview] == [{"toxicity": 0.4}, {"toxicity": 0.8}]
        assert schema["missing_counts"] == {"record_id": 0, "text": 0, "toxicity": 0}, schema
        assert schema["observed_types"]["toxicity"] == ["float"]
        assert schema["available_evidence"] == ["toxicity"]
        assert dataset["sha256"] == hashlib.sha256(DEMO_CSV).hexdigest()
        guidelines = []
        for name in ("previous", "updated"):
            guideline = json.loads(Path(f"examples/guideline_{name}.json").read_bytes())
            response = client.post("/api/v1/guidelines", json={"guideline": guideline})
            assert response.status_code == 201, response.text
            guidelines.append(guideline["guideline_id"])
        response = client.post("/api/v1/analyses", json={
            "dataset_id": dataset["dataset_id"],
            "previous_guideline_id": guidelines[0],
            "updated_guideline_id": guidelines[1],
            "mode": "EXACT",
            "review_budget": {"type": "percent", "value": 0.2},
        })
        assert response.status_code == 202, response.text
        run_id = response.json()["run_id"]
        assert wait_complete(client, run_id) == "COMPLETED"
        summary = client.get(f"/api/v1/analyses/{run_id}/summary").json()
        assert summary["total_submitted_records"] == 2
        assert summary["verified_affected_records"] == 1
        assert summary["verified_unaffected_records"] == 1
        assert summary["proposed_migration_count"] == 1
        source, = (tmp_path / "datasets" / dataset["dataset_id"]).glob("source-*")
        assert source.read_bytes() == DEMO_CSV


@pytest.mark.parametrize(
    ("extension", "records", "zero_type"),
    [
        ("csv", b"key,body,toxicity,insult\nr1,one,0,0.7\nr2,two,,0\nr3,three,,\n", "float"),
        (
            "jsonl",
            b'{"key":"r1","body":"one","toxicity":0,"insult":0.7}\n'
            b'{"key":"r2","body":"two","toxicity":null,"insult":0}\n'
            b'{"key":"r3","body":"three"}\n',
            "int",
        ),
        (
            "jsonl",
            b'{"key":"r1","body":"one","scores":{"toxicity":0,"insult":0.7}}\n'
            b'{"key":"r2","body":"two","scores":{"toxicity":null,"insult":0}}\n'
            b'{"key":"r3","body":"three","scores":null}\n',
            "int",
        ),
    ],
    ids=("csv", "flat-jsonl", "nested-jsonl"),
)
def test_schema_counts_match_mapped_preview(tmp_path, extension, records, zero_type):
    with TestClient(create_app(tmp_path)) as client:
        dataset = upload(client, f"mapped.{extension}", records, {"record_id": "key", "text": "body"})
        path = f"/api/v1/datasets/{dataset['dataset_id']}"
        schema = client.get(f"{path}/schema").json()
        preview = client.get(f"{path}/preview?limit=3&include_text=true").json()["items"]
        assert [row["record_id"] for row in preview] == ["r1", "r2", "r3"]
        assert [row["text"] for row in preview] == ["one", "two", "three"]
        assert preview[0]["scores"]["toxicity"] == 0
        assert schema["missing_counts"]["key"] == schema["missing_counts"]["body"] == 0
        assert schema["observed_types"]["key"] == schema["observed_types"]["body"] == ["str"]
        for attr, missing in (("toxicity", 2), ("insult", 1)):
            values = [(item.get("scores") or {}).get(attr) for item in preview]
            assert values.count(None) == schema["missing_counts"][attr] == missing
            assert schema["observed_types"][attr] == sorted({
                type(value).__name__ for value in values if value is not None
            })
        assert schema["observed_types"]["toxicity"] == [zero_type]
        assert schema["available_evidence"] == []


def test_existing_schema_statistics_are_rebuilt_without_rewriting_upload(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        dataset = upload(client, "truthlens_demo.csv", DEMO_CSV)
        dataset_id = dataset["dataset_id"]
        database = client.app.state.db
        query = "SELECT schema_json, storage_ref FROM datasets WHERE id=?"
        row = database.one(query, (dataset_id,))
        old_metadata = json.loads(row["schema_json"])
        del old_metadata["statistics_version"]
        old_metadata["observed_types"]["toxicity"] = []
        old_metadata["missing_counts"]["toxicity"] = 2
        old_json = json.dumps(old_metadata)
        database.execute("UPDATE datasets SET schema_json=? WHERE id=?", (old_json, dataset_id))

        response = client.get(f"/api/v1/datasets/{dataset_id}/schema")
        assert response.status_code == 200, response.text
        assert response.json()["observed_types"]["toxicity"] == ["float"]
        assert response.json()["missing_counts"]["toxicity"] == 0
        assert database.one(query, (dataset_id,))["schema_json"] == old_json
        assert (tmp_path / "datasets" / dataset_id / row["storage_ref"]).read_bytes() == DEMO_CSV
