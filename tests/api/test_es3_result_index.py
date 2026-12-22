import hashlib
import json

from scripts.backfill_result_index import backfill
from truthlens.api.result_index import CATALOG

from .test_es2_streaming import analysis_request, client_for, run_exact, upload


def test_index_pages_lookup_snapshot_export_and_legacy_backfill(tmp_path):
    rows = b"record_id,toxicity,previous_label\nz,0.4,0\nb,0.8,0\na,0.45,0\ny,0.8,1\n"
    for streaming in (False, True):
        root = tmp_path / str(streaming)
        with client_for(root, streaming) as client:
            item = upload(client, rows).json()
            run, state = run_exact(client, analysis_request(client, item["dataset_id"]))
            assert state["status"] == "COMPLETED"
            run_dir = root / "runs" / state["run_id"]
            if not streaming:
                legacy = client.get(run + "/results").json()
                artifact = (run_dir / "impact_results.jsonl").read_bytes()
                backfill(root, state["run_id"])
                assert (run_dir / "impact_results.jsonl").read_bytes() == artifact
                assert client.get(run + "/results").json() == legacy
            assert json.loads((run_dir / CATALOG).read_bytes())["tables"]["impact"]["count"] == 4
            page = client.get(
                run + "/results?page=2&page_size=1&impact_status=VERIFIED_AFFECTED"
            ).json()
            assert (page["total"], page["items"][0]["record_id"]) == (2, "z")
            assert client.get(run + "/results?record_id=b").json()["items"][0]["record_id"] == "b"
            queue = client.get(run + "/review-queue?mandatory=true&status=PENDING").json()
            assert queue["total"] == 1 and queue["items"][0]["record_id"] == "b"
            for key in ("z", "a"):
                assert (
                    client.post(
                        run + "/reviews",
                        json={
                            "record_id": key,
                            "decision": "APPROVE_PROPOSAL",
                        },
                    ).status_code
                    == 201
                )
            assert (
                client.post(
                    run + "/reviews",
                    json={
                        "record_id": "a",
                        "decision": "REJECT_PROPOSAL",
                        "expected_version": 1,
                    },
                ).status_code
                == 201
            )
            patch = client.get(run + "/exports/approved_migration_patch.csv")
            assert patch.headers["x-content-sha256"] == hashlib.sha256(patch.content).hexdigest()
            assert patch.content.splitlines()[1].startswith(b"z,0,1,")
            assert len(patch.content.splitlines()) == 2
            if not streaming:
                assert backfill(root, state["run_id"], deactivate=True)["deactivated"]
                assert client.get(run + "/results").json() == legacy
                assert (
                    client.get(run + "/exports/approved_migration_patch.csv").content
                    == patch.content
                )
            else:
                path = run_dir / "impact_results.jsonl"
                original = path.read_bytes()
                path.write_bytes(original.replace(b'"record_id":"z"', b'"record_id":"x"', 1))
                assert client.get(run + "/results?record_id=z").status_code == 500
                blocked = client.get(run + "/exports/approved_migration_patch.csv")
                assert blocked.status_code == 409
                assert blocked.json()["error_code"] == "ARTIFACT_QUARANTINED"
