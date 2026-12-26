import hashlib
import json
from pathlib import Path
import sqlite3

from fastapi.testclient import TestClient
import pytest

from truthlens.api.main import create_app
from truthlens.engine.migration import proposals
from truthlens.engine.prioritization import prioritize

from .test_api_integration import wait_complete


@pytest.mark.parametrize("historical", [False, True])
def test_mixed_review_queue_filters_counts_and_mandatory_first(tmp_path, historical):
    candidates = [
        {
            "record_id": key,
            "impact_status": "ABSTAINED" if mandatory else "ML_RANKED_UNVERIFIED",
            "review_mandatory": mandatory,
            "model_id": None if mandatory else "test-model",
            "scenario_id": "A01",
            "ranking_score": 1,
            "reason_codes": [],
        }
        for key, mandatory in (("a", False), ("y", True), ("z", True), ("b", False))
    ]
    budget = prioritize(candidates, {"type": "absolute", "value": 3})
    assert budget["selected_review_count"] == 3
    assert budget["mandatory_review_count"] == 2
    _, queue = proposals(candidates)
    assert {row["record_id"]: row["review_mandatory"] for row in queue} == {
        "a": False,
        "y": True,
        "z": True,
    }
    if historical:
        for row in queue:
            del row["review_mandatory"]
    config = {"streaming_enabled": False, "durable_jobs": False}
    with TestClient(create_app(tmp_path, config=config)) as client:
        api = "/api/v1"
        dataset = client.post(
            api + "/datasets", files={"file": ("test.csv", b"record_id,toxicity\na,0.4\n")}
        )
        assert dataset.status_code == 201
        body = {
            "dataset_id": dataset.json()["dataset_id"],
            "mode": "EXACT",
            "review_budget": {"type": "absolute", "value": 3},
        }
        spec = json.loads(Path("configs/guidelines/toxicity/A01.json").read_bytes())
        for key in ("previous_guideline", "updated_guideline"):
            assert (
                client.post(api + "/guidelines", json={"guideline": spec[key]}).status_code == 201
            )
            body[key + "_id"] = spec[key]["guideline_id"]
        submitted = client.post(api + "/analyses", json=body)
        assert submitted.status_code == 202
        run_id = submitted.json()["run_id"]
        assert wait_complete(client, run_id) == "COMPLETED"
        run = api + "/analyses/" + run_id
        # Represent a previously registered queue in isolated storage without
        # running a model or changing a genuine historical artifact.
        content = "".join(json.dumps(item) + "\n" for item in queue).encode()
        path = tmp_path / "runs" / run_id / "review_queue.jsonl"
        path.write_bytes(content)
        with sqlite3.connect(tmp_path / "truthlens.db") as db:
            db.execute(
                "UPDATE analysis_artifacts SET sha256=?,size_bytes=? WHERE run_id=? AND storage_ref=?",
                (hashlib.sha256(content).hexdigest(), len(content), run_id, path.name),
            )
        for query, expected_total, expected_ids in (
            ("?page_size=2", 3, ["y", "z"]),
            ("?page_size=2&page=2", 3, ["a"]),
            ("?mandatory=true&page_size=1&page=2", 2, ["z"]),
            ("?mandatory=false", 1, ["a"]),
            ("?mandatory=true&status=PENDING", 2, ["y", "z"]),
        ):
            response = client.get(run + "/review-queue" + query)
            assert response.status_code == 200
            assert response.json()["total"] == expected_total
            assert [row["record_id"] for row in response.json()["items"]] == expected_ids
        assert path.read_bytes() == content
