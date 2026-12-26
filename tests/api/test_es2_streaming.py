import hashlib
import json
from pathlib import Path
import sqlite3
from threading import Event
import time

from fastapi.testclient import TestClient
import pytest

from truthlens.api import main
from truthlens.api.streaming_exact import JsonLinesWriter

API = "/api/v1"


def client_for(path, streaming=True, **kwargs):
    return TestClient(
        main.create_app(
            path, config={"streaming_enabled": streaming, "streaming_batch_size": 2, **kwargs}
        )
    )


def upload(client, content, fmt="csv", mapping=None):
    return client.post(
        API + "/datasets",
        files={"file": (f"rows.{fmt}", content)},
        data={"field_mapping": json.dumps(mapping or {})},
    )


def analysis_request(client, dataset_id):
    path = Path("configs/guidelines/toxicity/A01.json")
    spec = json.loads(path.read_bytes())
    body = {
        "dataset_id": dataset_id,
        "mode": "EXACT",
        "review_budget": {"type": "percent", "value": 0.2},
    }
    for key in ("previous_guideline", "updated_guideline"):
        result = client.post(API + "/guidelines", json={"guideline": spec[key]})
        assert result.status_code == 201, result.text
        body[key + "_id"] = spec[key]["guideline_id"]
    return body


def run_exact(client, body):
    result = client.post(API + "/analyses", json=body)
    assert result.status_code == 202, result.text
    run_id = result.json()["run_id"]
    path = API + "/analyses/" + run_id
    counts = []
    for _ in range(700):
        state = client.get(path).json()
        counts.append(state["processed_records"])
        if state["status"] in {"COMPLETED", "FAILED", "INTERRUPTED"}:
            assert counts == sorted(counts)
            return path, state
        assert state["progress"]["percent"] != 100
        time.sleep(0.01)
    pytest.fail("analysis did not finish")


@pytest.mark.parametrize(
    ("fmt", "content"),
    [
        (
            "csv",
            'source_id,note,toxicity,previous_label\r\nz,"text\r\n☃",0.40,0\r\n'
            "a,plain,0.80,1\r\nm,plain,0,1\r\nb,plain,0.30,0\r\n".encode(),
        ),
        (
            "jsonl",
            "\n".join(
                [
                    '{"source_id":"z","note":"☃","scores":{"toxicity":0.4},"previous_label":0}',
                    '{"source_id":"a","note":"plain","toxicity":0.8,"previous_label":1}',
                    '{"source_id":"m","scores":{"toxicity":null},"previous_label":1}',
                    '{"source_id":"b","scores":{"toxicity":0},"previous_label":1}',
                    '{"source_id":"c","scores":{"toxicity":0.3},"previous_label":0}',
                ]
            ).encode(),
        ),
    ],
)
def test_streaming_preserves_legacy_workflow(tmp_path, fmt, content):
    snapshots = []
    for opt_in in (False, True):
        store = tmp_path / str(opt_in)
        with client_for(store, opt_in) as client:
            result = upload(client, content, fmt, {"record_id": "source_id", "text": "note"})
            assert result.status_code == 201, result.text
            dataset = result.json()
            path = API + "/datasets/" + dataset["dataset_id"]
            assert dataset["sha256"] == hashlib.sha256(content).hexdigest()
            caps = client.get(API + "/capabilities").json()["upload_limits"]
            assert caps["max_records"] == 50_000
            assert caps["max_upload_bytes"] == 25 * 1024**2
            preview = client.get(path + "/preview?include_text=true").json()["items"]
            schema = client.get(path + "/schema").json()
            run, status = run_exact(client, analysis_request(client, dataset["dataset_id"]))
            assert status["status"] == "COMPLETED"
            assert status["processed_records"] == dataset["record_count"]
            assert status["progress"]["percent"] == 100
            result_bytes = client.get(run + "/exports/impact_results.jsonl").content
            rows = [json.loads(line) for line in result_bytes.splitlines()]
            assert [row.pop("run_id") for row in rows] == [status["run_id"]] * len(rows)
            assert [row["record_id"] for row in rows] == [row["record_id"] for row in preview]
            if fmt == "jsonl":
                assert rows[2]["abstention_reason"] == "MISSING_REQUIRED_SCORE"
            audit = client.get(run + "/exports/engine_audit.json").json()
            assert audit["review_budget"]["mandatory_overflow"] is (fmt == "jsonl")
            manifest = client.get(run + "/exports/run_manifest.json").json()
            assert manifest["source_dataset_sha256"] == dataset["sha256"]
            artifact_dir = store / "runs" / status["run_id"]
            for name, metadata in manifest["files"].items():
                artifact = (artifact_dir / name).read_bytes()
                assert metadata == {
                    "sha256": hashlib.sha256(artifact).hexdigest(),
                    "size_bytes": len(artifact),
                }
            unresolved = [
                json.loads(line)
                for line in (artifact_dir / "unresolved_records.jsonl").read_bytes().splitlines()
            ]
            for row in unresolved:
                assert row.pop("run_id") == status["run_id"]
            assert (
                client.post(
                    run + "/reviews",
                    json={
                        "record_id": "z",
                        "decision": "APPROVE_PROPOSAL",
                    },
                ).status_code
                == 201
            )
            patch = client.get(run + "/exports/approved_migration_patch.csv").text
            patch_values = patch.splitlines()[1].split(",")[:4]
            assert patch_values[:3] == ["z", "0", "1"]
            assert list((store / "datasets").rglob(f"*.{fmt}"))[0].read_bytes() == content
            summary = client.get(run + "/summary").json()
            summary.pop("processing_duration_seconds")
            assert client.get(run + "/review-queue?mandatory=false").json()["total"] == 0
            snapshots.append(
                (
                    preview,
                    schema,
                    rows,
                    unresolved,
                    summary,
                    audit["review_budget"],
                    audit["routing_counts"],
                    patch_values,
                )
            )
    for legacy, streaming in zip(*snapshots, strict=True):
        assert legacy == streaming


@pytest.mark.parametrize(
    ("fmt", "content", "settings", "status", "code"),
    [
        ("csv", b"", {}, 422, "EMPTY_UPLOAD"),
        ("csv", b"record_id,text\n", {}, 422, "DATASET_VALIDATION_FAILED"),
        ("csv", b'record_id,text\na,"unfinished\n', {}, 422, "DATASET_VALIDATION_FAILED"),
        ("csv", b"record_id,text\na,a\nb,b\na,c\n", {}, 422, "DATASET_VALIDATION_FAILED"),
        ("csv", b"record_id,text\na,\xff\n", {}, 422, "DATASET_VALIDATION_FAILED"),
        (
            "jsonl",
            b'{"record_id":"a","scores":{"toxicity":NaN}}\n',
            {},
            422,
            "DATASET_VALIDATION_FAILED",
        ),
        (
            "jsonl",
            b'{"record_id":"a","scores":{"toxicity":1.1}}\n',
            {},
            422,
            "DATASET_VALIDATION_FAILED",
        ),
        ("jsonl", b'{"record_id":\n', {}, 422, "DATASET_VALIDATION_FAILED"),
        (
            "csv",
            b"record_id,text\na,long\n",
            {"max_text_characters": 3},
            422,
            "DATASET_VALIDATION_FAILED",
        ),
        ("csv", b"record_id,text\na,a\nb,b\n", {"max_records": 1}, 413, "RECORD_LIMIT_EXCEEDED"),
        ("csv", b"record_id,text\na,abc\n", {"max_upload_bytes": 5}, 413, "UPLOAD_TOO_LARGE"),
        (
            "csv",
            b'record_id,text\na,"1234567890\n1234567890"\n',
            {"streaming_max_record_characters": 20},
            422,
            "DATASET_VALIDATION_FAILED",
        ),
    ],
)
def test_invalid_streaming_upload_never_registers_or_leaves_partial_source(
    tmp_path, fmt, content, settings, status, code
):
    with client_for(tmp_path, **settings) as client:
        result = upload(client, content, fmt)
        assert (result.status_code, result.json()["error_code"]) == (status, code)
        assert client.get(API + "/datasets").json()["total"] == 0
        assert not list((tmp_path / "datasets").glob("*"))


def test_default_limits_need_experimental_opt_in(tmp_path):
    with pytest.raises(ValueError, match="experimental opt-in"):
        main.create_app(tmp_path, config={"streaming_enabled": True, "max_records": 100_000})


def test_streaming_failure_does_not_publish_or_alter_completed_run(tmp_path, monkeypatch):
    with client_for(tmp_path) as client:
        upload_result = upload(client, b"record_id,toxicity,z_unused\n")  # Empty dataset.
        assert upload_result.status_code == 422
        data = upload(client, b"record_id,toxicity\nz,0.4\na,0.8\n").json()
        body = analysis_request(client, data["dataset_id"])
        run, first = run_exact(client, body)
        assert first["status"] == "COMPLETED"
        assert (
            client.post(
                run + "/reviews",
                json={
                    "record_id": "z",
                    "decision": "APPROVE_PROPOSAL",
                },
            ).status_code
            == 201
        )
        patch_route = run + "/exports/approved_migration_patch.csv"
        patch = client.get(patch_route).content
        atomic_write = main._write_atomic

        def fail_manifest(path, value):
            if path.name == "run_manifest.json":
                raise OSError("simulated finalization failure")
            atomic_write(path, value)

        with monkeypatch.context() as scoped:
            scoped.setattr(main, "_write_atomic", fail_manifest)
            failed, state = run_exact(client, body)
        assert state["status"] == "FAILED"
        assert client.get(failed + "/results").status_code == 409
        assert not (tmp_path / "runs" / state["run_id"]).exists()
        assert not list((tmp_path / "runs").glob(".es2-*"))
        with sqlite3.connect(tmp_path / "truthlens.db") as db:
            assert not db.execute(
                "SELECT 1 FROM analysis_artifacts WHERE run_id=?", (state["run_id"],)
            ).fetchone()
        assert client.get(patch_route).content == patch
        source = next((tmp_path / "datasets").rglob("*.csv"))
        source.write_bytes(source.read_bytes().replace(b"0.8", b"0.9"))
        tampered, state = run_exact(client, body)
        assert state["status"] == "FAILED"
        assert client.get(tampered + "/results").status_code == 409
        assert not list((tmp_path / "runs").glob(".es2-*"))
        assert client.get(patch_route).content == patch
        impact = tmp_path / "runs" / first["run_id"] / "impact_results.jsonl"
        with impact.open("ab") as stream:
            stream.write(b"x")
        failure = client.get(run + "/results")
        assert failure.status_code == 500
        assert failure.json()["error_code"] == "ARTIFACT_INTEGRITY_FAILURE"
        quarantined = client.get(patch_route)
        assert quarantined.status_code == 409
        assert quarantined.json()["error_code"] == "ARTIFACT_QUARANTINED"


def test_streaming_restart_cleans_unpublished_files(tmp_path, monkeypatch):
    stopped = Event()
    original_write = JsonLinesWriter.write
    original_exact = main.write_exact

    def stop_after_first_result(writer, row):
        original_write(writer, row)
        raise SystemExit("simulated interruption")

    def measure_exit(*args, **kwargs):
        try:
            return original_exact(*args, **kwargs)
        finally:
            stopped.set()

    with client_for(tmp_path, durable_jobs=False) as client:
        data = upload(client, b"record_id,toxicity\na,0.4\n").json()
        body = analysis_request(client, data["dataset_id"])
        with monkeypatch.context() as scoped:
            scoped.setattr(JsonLinesWriter, "write", stop_after_first_result)
            scoped.setattr(main, "write_exact", measure_exit)
            response = client.post(API + "/analyses", json=body)
            assert response.status_code == 202
            run_id = response.json()["run_id"]
            assert stopped.wait(10)
        assert client.get(API + "/analyses/" + run_id).json()["status"] == "RUNNING"
    staged = tmp_path / "runs" / f".es2-{run_id}"
    assert (staged / "impact_results.jsonl").stat().st_size > 0
    with client_for(tmp_path, durable_jobs=False) as client:
        route = API + "/analyses/" + run_id
        assert client.get(route).json()["status"] == "INTERRUPTED"
        assert client.get(route + "/results").status_code == 409
        assert not staged.exists()
        retried = client.post(route + "/retry")
        assert retried.status_code == 202
        retry = API + "/analyses/" + retried.json()["run_id"]
        for _ in range(700):
            if client.get(retry).json()["status"] == "COMPLETED":
                break
            time.sleep(0.01)
        else:
            pytest.fail("retry did not finish")
        assert client.get(retry + "/summary").json()["verified_affected_records"] == 1
