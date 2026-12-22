import pytest

from truthlens.engine.schema import load_records, validate_record


def test_record_scores_are_strict_and_text_optional():
    assert validate_record({"record_id": "r1", "scores": {"toxicity": 0.5}})["record_id"] == "r1"
    with pytest.raises(ValueError, match="finite"):
        validate_record({"record_id": "r2", "scores": {"toxicity": float("inf")}})
    with pytest.raises(ValueError, match="unauthorized"):
        validate_record({"record_id": "r3", "updated_label": 1})


def test_jsonl_duplicate_id_and_csv_numeric_validation(tmp_path):
    path = tmp_path / "records.jsonl"
    path.write_text('{"record_id":"x"}\n{"record_id":"x"}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        rows = load_records(path, {"max_input_bytes": 1000, "max_records": 10, "max_text_characters": 100})
        assert len({r["record_id"] for r in rows}) == len(rows)
    csv_path = tmp_path / "bad.csv"
    csv_path.write_text("record_id,toxicity\nr1,nope\n", encoding="utf-8")
    with pytest.raises(ValueError, match="numeric"):
        load_records(csv_path, {"max_input_bytes": 1000, "max_records": 10, "max_text_characters": 100})


def test_malformed_jsonl_fails_with_line_number(tmp_path):
    path = tmp_path / "x.jsonl"
    path.write_text("not json\n", encoding="utf-8")
    with pytest.raises(ValueError, match="line 1"):
        load_records(path, {"max_input_bytes": 1000, "max_records": 10, "max_text_characters": 100})
