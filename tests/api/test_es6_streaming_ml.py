import csv
import io
import json
import time

import pytest

from truthlens.engine.prioritization import group_allocations

from .test_es2_streaming import analysis_request, client_for, run_exact, upload


def test_group_allocations_spill_and_half_up_are_global():
    counts = {("m1", "A01"): 1, ("m2", "A02"): 7, ("m3", "A03"): 9}
    assert group_allocations(counts, {"type": "percent", "value": 0.5}, 19, 2) == {
        ("m1", "A01"): 1,
        ("m2", "A02"): 5,
        ("m3", "A03"): 2,
    }
    assert group_allocations(counts, {"type": "absolute", "value": 1}, 19, 2) == dict.fromkeys(
        counts, 0
    )


@pytest.mark.research_artifacts
@pytest.mark.parametrize("mode", ["ML_SETTING_1", "ML_SETTING_2"])
def test_trusted_a01_batched_global_parity(tmp_path, monkeypatch, mode):
    monkeypatch.setenv("TRUTHLENS_TRUST_MODEL_ARTIFACTS", "1")
    candidates = (
        "Thank you for the update",
        "I think this is a bad idea",
        "I agree",
        "Please explain how you reached that conclusion",
        "That sounds useful",
    )
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(
        (
            "record_id",
            "text",
            "previous_label",
            "previous_label_guideline_id",
            "previous_label_guideline_version",
        )
    )
    for idx in range(1000):
        # Repeated authored inputs create ties across logical batches.
        writer.writerow(
            (
                f"authored-{999 - idx:04}",
                candidates[idx % len(candidates)],
                idx % 2,
                "" if idx % 13 == 0 else "a01_toxicity_v1",
                "v1",
            )
        )
    parity = {}
    metrics = {}
    for streaming in (False, True):
        with client_for(
            tmp_path / str(streaming), streaming, streaming_ml_enabled=streaming
        ) as api:
            up = upload(api, stream.getvalue().encode())
            assert up.status_code == 201, up.text
            body = analysis_request(api, up.json()["dataset_id"])
            body.update(mode=mode, batch_size=73)
            start = time.perf_counter()
            run, state = run_exact(api, body)
            metrics[str(streaming)] = time.perf_counter() - start
            assert state["status"] == "COMPLETED"
            response = api.get(run + "/exports/impact_results.jsonl")
            assert response.status_code == 200
            rows = [json.loads(line) for line in response.content.splitlines()]
            for row in rows:
                row.pop("run_id")
                assert row["calibrated_probability"] is None
                assert not row["impact_status"].startswith("VERIFIED_")
            audit = api.get(run + "/exports/engine_audit.json").json()
            assert audit["model_cache_misses"] == 1
            base = tmp_path / str(streaming) / "runs" / state["run_id"]
            queue = (base / "review_queue.jsonl").read_bytes()
            unresolved = (
                (base / "unresolved_records.jsonl")
                .read_bytes()
                .replace(state["run_id"].encode(), b"RUN")
            )
            assert not (base / "scores.sqlite3").exists()
            assert api.get(run + "/exports/migration_proposals.csv").content.decode(
                "utf-8-sig"
            ).splitlines() == ["record_id"]
            assert (
                len(api.get(run + "/exports/approved_migration_patch.csv").content.splitlines())
                == 1
            )
            parity[streaming] = (rows, queue, unresolved, audit["review_budget"])
    assert parity[False] == parity[True]
    print(json.dumps({"mode": mode, "rows": len(parity[True][0]), "seconds": metrics}))
