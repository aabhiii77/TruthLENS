import hashlib
import json
import os
import subprocess
import sys
import time

import pytest

from truthlens.api.persistence.jobs import JobQueue, LeaseLost

from .test_es2_streaming import API, analysis_request, client_for, upload

SETTINGS = {
    "durable_jobs": True,
    "job_lease_seconds": 3,
    "checkpoint_records": 2,
}


def wait(client, route, states):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        reply = client.get(route).json()
        if reply["status"] in states:
            return reply
        time.sleep(0.05)
    pytest.fail("durable job did not reach its terminal state")


def submit(client, data=b"record_id,toxicity\na,0.4\nb,0.9\nc,0.4\nd,0.9\ne,0.4\n"):
    dataset = upload(client, data).json()
    body = analysis_request(client, dataset["dataset_id"])
    result = client.post(API + "/analyses", json=body, headers={"Idempotency-Key": "job-1"})
    assert result.status_code == 202, result.text
    return API + "/analyses/" + result.json()["run_id"], body


def interrupt_child(storage, location):
    code = """
import asyncio, json, os, sys
sys.path.insert(0, 'src')
from truthlens.api.main import create_app
from truthlens.api.persistence.jobs import JobQueue
from truthlens.api.streaming_exact import JsonLinesWriter

settings = json.loads(sys.argv[2])
if sys.argv[3] == "checkpoint":
    original = JobQueue.checkpoint
    def checkpoint_and_stop(self, lease, state):
        original(self, lease, state)
        os._exit(73)
    JobQueue.checkpoint = checkpoint_and_stop
else:
    from pathlib import Path
    promote = Path.rename
    def promote_and_stop(path, target):
        result = promote(path, target)
        if path.name.startswith(".es4-"):
            os._exit(73)
        return result
    Path.rename = promote_and_stop

async def run():
    app = create_app(sys.argv[1], config=settings)
    async with app.router.lifespan_context(app):
        await asyncio.sleep(20)
asyncio.run(run())
"""
    settings = SETTINGS | {"streaming_enabled": True, "streaming_batch_size": 2}
    return subprocess.run(
        [sys.executable, "-IB", "-c", code, str(storage), json.dumps(settings), location],
        env=os.environ.copy(),
        capture_output=True,
        text=True,
        timeout=30,
    )


@pytest.mark.parametrize("location", ["checkpoint", "promote", "corrupt"])
def test_leased_restart_resumes_verified_prefix(tmp_path, location):
    with client_for(tmp_path, workers_enabled=False, **SETTINGS) as api:
        route, _ = submit(api)
    child = interrupt_child(tmp_path, "checkpoint" if location == "corrupt" else location)
    assert child.returncode == 73, child.stderr
    with client_for(tmp_path, workers_enabled=False, **SETTINGS) as api:
        run_id = route.rsplit("/", 1)[1]
        db = api.app.state.db
        row = db.one("SELECT checkpoint FROM analysis_jobs WHERE run_id=?", (run_id,))
        saved = json.loads(row["checkpoint"])
        assert api.get(route + "/results").status_code == 409
        if location == "corrupt":
            path = tmp_path / "runs" / f".es4-{run_id}-{saved['token']}" / "impact_results.jsonl"
            with path.open("r+b") as stream:
                stream.write(b"x")
        db.execute("UPDATE analysis_jobs SET lease_until=0 WHERE run_id=?", (run_id,))
    with client_for(tmp_path, **SETTINGS) as api:
        reply = wait(api, route, {"COMPLETED", "FAILED"})
        if location == "corrupt":
            assert reply["status"] == "FAILED"
            assert api.get(route + "/results").status_code == 409
            return
        assert reply["status"] == "COMPLETED"
        audit = api.get(route + "/exports/engine_audit.json").json()
        assert audit["records_restored_from_checkpoint"] == saved["rows"]
        assert api.get(route + "/summary").json()["proposed_migration_count"] == 3
        download = api.get(route + "/exports/impact_results.jsonl")
        assert [json.loads(row)["record_id"] for row in download.content.splitlines()] == list(
            "abcde"
        )
        assert hashlib.sha256(download.content).hexdigest() == download.headers["X-Content-SHA256"]
        assert not api.get(route + "/reviews").json()["items"]


def test_lease_fencing_idempotency_cancellation_and_queue_cap(tmp_path):
    with client_for(tmp_path, workers_enabled=False, max_queued_jobs=1, **SETTINGS) as api:
        route, body = submit(api)
        again = api.post(API + "/analyses", json=body, headers={"Idempotency-Key": "job-1"})
        assert again.json()["idempotent_replay"] is True
        assert api.post(API + "/analyses", json=body).status_code == 429
        db = api.app.state.db
        queue = JobQueue(db, duration=3, concurrency=1, maximum=1)
        first = queue.claim("worker-one")
        assert queue.claim("worker-two") is None
        db.execute("UPDATE analysis_jobs SET lease_until=0 WHERE run_id=?", (first.run_id,))
        second = queue.claim("worker-two")
        assert second.run_id == first.run_id and second.token != first.token
        with pytest.raises(LeaseLost), queue.fence(first):
            pytest.fail("stale worker acquired fence")
        assert api.post(route + "/cancel").json()["status"] == "CANCELLED"
        with pytest.raises(LeaseLost), queue.fence(second):
            pytest.fail("cancelled worker acquired fence")
        assert api.get(route + "/results").status_code == 409
