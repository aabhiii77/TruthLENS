import json
from pathlib import Path

from fastapi.testclient import TestClient

from truthlens.api.main import create_app

LIST = "/api/v1/policy-presets"
ACTIVATE = LIST + "/toxicity-expansion/activate"


def expansion(client):
    response = client.get(LIST)
    assert response.status_code == 200
    result = response.json()
    assert len(result["items"]) == 4
    return result["instance_id"], result["items"][0]


def test_activation_is_confirmed_atomic_and_reused_across_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("TRUTHLENS_TRUST_MODEL_ARTIFACTS", "0")
    store = tmp_path / "one"
    with TestClient(create_app(store)) as client:
        instance, preset = expansion(client)
        assert preset["status"] == "NEEDS_CONFIRMATION"
        assert [preset[key]["rule"]["threshold"] for key in ("previous", "updated")] == [0.5, 0.3]
        assert client.post(ACTIVATE, json={"confirm": False}).status_code == 422
        assert client.get("/api/v1/guidelines").json()["items"] == []
        response = client.post(ACTIVATE, json={"confirm": True})
        assert response.status_code == 200, response.text
        ready = response.json()
        assert ready["status"] == "READY"
        assert ready["ml_setting_1_available"] is False
        assert client.post(ACTIVATE, json={"confirm": True}).json() == ready
        assert len(client.get("/api/v1/guidelines").json()["items"]) == 2
    with TestClient(create_app(store)) as client:
        assert expansion(client) == (instance, ready)
    with TestClient(create_app(tmp_path / "two")) as client:
        assert expansion(client)[0] != instance


def test_conflict_is_preserved_and_equivalent_versions_can_be_reused(tmp_path, monkeypatch):
    monkeypatch.setenv("TRUTHLENS_TRUST_MODEL_ARTIFACTS", "0")
    spec = json.loads(Path("configs/guidelines/toxicity/A01.json").read_bytes())
    old, new = spec["previous_guideline"], spec["updated_guideline"]
    conflict = {**old, "rule": {**old["rule"], "threshold": 0.485}}
    with TestClient(create_app(tmp_path)) as client:
        reg = client.post("/api/v1/guidelines", json={"guideline": conflict})
        assert reg.status_code == 201
        assert expansion(client)[1]["status"] == "CONFLICT"
        assert client.post(ACTIVATE, json={"confirm": True}).status_code == 409
        assert len(client.get("/api/v1/guidelines").json()["items"]) == 1

        for definition, identifier in ((old, "local_previous"), (new, "local_updated")):
            response = client.post("/api/v1/guidelines", json={"guideline": {
                **definition, "guideline_id": identifier,
            }})
            assert response.status_code == 201, response.text
        result = expansion(client)[1]
        assert result["status"] == "READY"
        assert result["conflicting_ids"] == [old["guideline_id"]]
        assert result["previous"]["guideline_id"] == "local_previous"
        assert result["updated"]["guideline_id"] == "local_updated"
        assert client.post(ACTIVATE, json={"confirm": True}).json() == result
        assert len(client.get("/api/v1/guidelines").json()["items"]) == 3
        assert client.get(f"/api/v1/guidelines/{old['guideline_id']}").json()["guideline"] == conflict
