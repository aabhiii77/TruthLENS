from pathlib import Path

import pytest

from truthlens import (UnsupportedCapabilityError, ValidationError, analyze_file,
                       analyze_records, load_guideline, load_scenario, validate_dataset,
                       write_result)
from truthlens.command import main

ROOT = Path(__file__).resolve().parents[1]


def test_public_sdk_exact_workflow_and_non_destructive_output(tmp_path):
    old, new = load_scenario("A01")
    source = ROOT / "examples" / "sample_dataset.csv"
    before = source.read_bytes()
    result = analyze_file(source, old, new, mode="EXACT")
    assert result.audit["processing_status"] == "COMPLETED"
    assert result.audit["source_modified"] is False
    assert result.audit["exact_affected_count"] == 1
    path = write_result(result, tmp_path)
    assert path.is_file()
    assert source.read_bytes() == before


def test_sdk_validation_and_auto_missing_evidence():
    old, new = load_scenario("A01")
    summary = validate_dataset(ROOT / "examples" / "sample_dataset.csv")
    assert summary["record_count"] == 2
    with pytest.raises(ValidationError):
        analyze_records([], old, new)
    with pytest.raises(UnsupportedCapabilityError, match="explicit model_dir"):
        analyze_records([{"record_id": "x", "text": "fixture"}], old, new, mode="AUTO")


def test_guideline_fixtures_and_cli(capsys):
    old = load_guideline(ROOT / "examples" / "guideline_previous.json")
    new = load_guideline(ROOT / "examples" / "guideline_updated.json")
    assert old["version"] == "v1" and new["version"] == "v2"
    assert main(["--version"]) == 0
    assert "0.1.0" in capsys.readouterr().out
    assert main(["capabilities"]) == 0
    assert "semantic_guideline_migration" in capsys.readouterr().out

