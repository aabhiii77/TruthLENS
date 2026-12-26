import hashlib
import json

import pytest

from scripts.backfill_result_index import backfill
from truthlens.api.result_index import CATALOG

from .test_es2_streaming import analysis_request, client_for, run_exact, upload


def test_review_progress_counts_only_latest_persisted_decisions(tmp_path):
    rows = b"record_id,toxicity,previous_label\nz,0.4,0\nb,0.8,0\na,0.45,0\ny,0.8,1\n"
    with client_for(tmp_path, True) as client:
        dataset = upload(client, rows).json()["dataset_id"]
        run, state = run_exact(client, analysis_request(client, dataset))
        assert state["status"] == "COMPLETED"
        progress = run + "/review-progress"
        assert client.get(progress).json() == {
            "total": 3, "pending": 3, "completed": 0, "approved": 0, "deferred": 0,
        }
        for record, decision, version, extra in (
            ("b", "NEEDS_CONTEXT", None, {}),
            ("b", "DEFER", 1, {}),
            ("z", "APPROVE_PROPOSAL", None, {}),
            ("a", "REJECT_PROPOSAL", None, {}),
            ("z", "DEFER", 1, {}),
            ("y", "ASSIGN_UPDATED_LABEL", None, {"updated_label": 0}),
        ):
            assert client.post(run + "/reviews", json={
                "record_id": record, "decision": decision, "expected_version": version, **extra,
            }).status_code == 201
        assert client.get(progress).json() == {
            "total": 3, "pending": 0, "completed": 1, "approved": 1, "deferred": 2,
        }
        patch = client.get(run + "/exports/approved_migration_patch.csv")
        assert patch.content.splitlines()[1].startswith(b"y,1,0,")
        assert len(patch.content.splitlines()) == 2


@pytest.mark.parametrize(("fmt", "rows"), [
    ("csv", b'id,body,toxicity\na,earlier,0.8\nlate,"line one\nline two",0.4\n'),
    ("jsonl", b'{"id":"a","body":"earlier","scores":{"toxicity":0.8}}\n'
              b'{"id":"late","body":"line one\\nline two","scores":{"toxicity":0.4}}\n'),
])
def test_original_evidence_preserves_mapped_text_and_checks_source(tmp_path, fmt, rows):
    with client_for(tmp_path, True) as client:
        dataset = upload(client, rows, fmt, {"record_id": "id", "text": "body"}).json()["dataset_id"]
        run, state = run_exact(client, analysis_request(client, dataset))
        assert state["status"] == "COMPLETED"
        endpoint = run + "/original-record"
        assert client.get(endpoint, params={"record_id": "late"}).json() == {
            "record_id": "late", "text": "line one\nline two",
        }
        assert client.get(endpoint, params={"record_id": "missing"}).status_code == 404
        source, = (tmp_path / "datasets" / dataset).glob("*." + fmt)
        source.write_bytes(rows.replace(b"earlier", b"changed"))
        reply = client.get(endpoint, params={"record_id": "late"})
        assert reply.status_code == 409
        assert reply.json()["error_code"] == "SOURCE_INTEGRITY_FAILURE"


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
                assert client.get(run + "/review-progress").json() is None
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
