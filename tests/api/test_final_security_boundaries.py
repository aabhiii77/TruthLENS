import csv
import io

from .test_es2_streaming import API, analysis_request, client_for, run_exact, upload


def test_legacy_worker_refuses_changed_source_bytes(tmp_path):
    with client_for(tmp_path, streaming=False) as client:
        uploaded = upload(client, b"record_id,toxicity\na,0.4\n")
        assert uploaded.status_code == 201
        body = analysis_request(client, uploaded.json()["dataset_id"])
        fixture = next((tmp_path / "datasets").rglob("*.csv"))
        fixture.write_bytes(b"record_id,toxicity\na,0.9\n")
        run, status = run_exact(client, body)
        assert status["status"] == "FAILED"
        assert client.get(run + "/results").status_code == 409


def test_csv_export_treats_special_record_ids_as_text(tmp_path):
    raw = io.StringIO(newline="")
    writer = csv.writer(raw)
    writer.writerow(("record_id", "toxicity"))
    ids = ["  @team", "＋tag", "\nsection"]
    writer.writerows((key, 0.4) for key in ids)
    with client_for(tmp_path) as client:
        uploaded = upload(client, raw.getvalue().encode())
        assert uploaded.status_code == 201, uploaded.text
        dataset = uploaded.json()["dataset_id"]
        run, state = run_exact(client, analysis_request(client, dataset))
        assert state["status"] == "COMPLETED"
        for record_id in ids:
            assert (
                client.post(
                    run + "/reviews",
                    json={
                        "record_id": record_id,
                        "decision": "APPROVE_PROPOSAL",
                    },
                ).status_code
                == 201
            )
        response = client.get(run + "/exports/approved_migration_patch.csv")
        assert response.status_code == 200
        rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
        assert {row["record_id"] for row in rows} == {"'" + key for key in ids}
        original = next((tmp_path / "datasets").rglob("*.csv"))
        assert original.read_bytes() == raw.getvalue().encode()


def test_untrusted_request_id_is_not_reflected(tmp_path, caplog):
    with client_for(tmp_path) as client:
        response = client.get(API + "/health", headers={"X-Request-ID": "private sample value"})
        assert response.status_code == 200
        assert response.headers["X-Request-ID"] != "private sample value"
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert "private sample value" not in caplog.text
