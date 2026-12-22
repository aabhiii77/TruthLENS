import json
import pytest

import truthlens
from truthlens.config import SampleConfig
from truthlens.cli import build_parser, run


def test_config_rejects_bad_sizes_and_seed():
    with pytest.raises(ValueError):
        SampleConfig(0, 1, 1)
    with pytest.raises(ValueError):
        SampleConfig(1, 1, 1, seed=-1)
    assert truthlens.__version__ == "0.1.0"


def test_report_generation_and_cli_failure(monkeypatch, tmp_path):
    def fail(*args, **kwargs):
        raise OSError("offline fixture")
    monkeypatch.setattr("truthlens.cli.load_sample", fail)
    args = build_parser().parse_args(["--train-samples", "1", "--validation-samples", "1", "--test-samples", "1", "--report-dir", str(tmp_path)])
    assert run(args) == 3
    report = json.loads((tmp_path / "phase_01_dataset_audit.json").read_text(encoding="utf-8"))
    assert set(report["errors"]) == {"train", "validation", "test"}
    assert (tmp_path / "PHASE_01_REPORT.md").exists()


def test_report_contains_no_nonstandard_nan_tokens(tmp_path):
    from truthlens.cli import render_markdown
    report = {"generated_at_utc": "t", "environment": {"os": "Windows", "python": "3", "python_executable": "python", "disk_free_bytes": 1, "uv_version": "x", "git_version": "git", "git_available": True, "dataset_provider_network_access": "success"},
              "provenance": {"dataset_id": "id", "license": "CC0", "revision": "sha", "original_publisher": "publisher", "configuration": "default", "usage_restrictions": "note"},
              "sampling": {"seed": 42, "shuffle_buffer": 4, "requested_limits": {}, "cache": {}}, "observed_schema": [], "splits": {},
              "cross_split_unique_text_hash_overlap": {}, "duplicate_text_with_different_annotation_scores": {},
              "suitability": {"evidence": {}, "caveat": "caveat", "general_nlp_training": "SUPPORTED"},
              "secondary_dataset_screening": {"status": "UNVALIDATED", "purpose": "p", "available_annotations": "a", "paired_label_versions": "not verified", "guidelines": "g", "license": "l", "underlying_dataset_restrictions": "unknown", "commercial_relevance": "c"},
              "errors": {}, "verification": {"readiness": "PARTIAL"}}
    text = render_markdown(report)
    assert "NaN" not in text


def test_cli_rejects_invalid_config_before_network():
    args = build_parser().parse_args(["--train-samples", "-1"])
    with pytest.raises(ValueError):
        SampleConfig(args.train_samples, args.validation_samples, args.test_samples, args.seed, args.revision, args.shuffle_buffer)
