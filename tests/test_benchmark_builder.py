import hashlib
import json
from pathlib import Path

import pytest

from truthlens.benchmark.builder import build_benchmark, stable_record_id
from truthlens.benchmark.reporting import make_audit, write_reports
from truthlens.benchmark.validation import validate_benchmark
from truthlens.config import DATASET_ID, LABELS

ROOT = Path(__file__).resolve().parents[1]
GUIDELINES = ROOT / "configs" / "guidelines"
REVISION = "a" * 40


def _row(text, toxicity=0.0, threat=0.0):
    row = {"text": text, **{label: 0.0 for label in LABELS}}
    row["toxicity"] = toxicity
    row["insult"] = toxicity
    row["identity_attack"] = toxicity
    row["threat"] = threat
    return row


def _write_sources(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir(exist_ok=True)
    contents = {
        "train": [_row("unique train", 0.0), _row("same duplicate", 0.4), _row("same duplicate", 0.4),
                  _row("conflicting duplicate", 0.4), _row("conflicting duplicate", 0.6), _row("cross split", 0.0)],
        "validation": [_row("validation affected", 0.4)],
        "test": [_row("cross split", 0.0), _row("test unchanged positive", 0.8)],
    }
    cache, splits, counts = {}, {}, {}
    for split, rows in contents.items():
        path = data_dir / f"{split}-fixture.jsonl"
        payload = "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows).encode()
        path.write_bytes(payload)
        digest = hashlib.sha256(payload).hexdigest()
        request = {"dataset": DATASET_ID, "split": split, "configuration": "default", "revision": REVISION}
        manifest = {"request": request, "sha256": digest, "rows_written": len(rows), "acquired_at_utc": "fixture-only"}
        path.with_suffix(".meta.json").write_text(json.dumps(manifest), encoding="utf-8")
        cache[split] = {"path": str(path), "sha256": digest, "rows_written": len(rows), "acquired_at_utc": "fixture-only"}
        splits[split] = {"sample_rows": len(rows), "error_count": 0}
        counts[split] = len(rows)
    report = {"project": "TruthLens", "verification": {"readiness": "PASS"},
              "provenance": {"dataset_id": DATASET_ID, "revision": REVISION, "configuration": "default (Hugging Face)"},
              "sampling": {"cache": cache}, "splits": splits, "observed_sample_counts": counts}
    report_path = tmp_path / "phase1.json"
    report_path.write_text(json.dumps(report), encoding="utf-8")
    return data_dir, report_path, contents


def _build(tmp_path, scenarios=None, rebuild=False):
    data_dir, report_path, contents = _write_sources(tmp_path)
    output = tmp_path / "benchmarks"
    result = build_benchmark(data_dir, output, GUIDELINES, report_path, scenarios, 42, rebuild)
    return result, output, contents


def test_stable_identifier_is_deterministic():
    args = (DATASET_ID, REVISION, "train", "b" * 64, 10, "c" * 64)
    assert stable_record_id(*args) == stable_record_id(*args)
    assert stable_record_id(*args) != stable_record_id(DATASET_ID, REVISION, "test", "b" * 64, 10, "c" * 64)


def test_duplicate_quarantine_outputs_separation_and_stats_reconcile(tmp_path):
    result, output, contents = _build(tmp_path, ["A01"])
    manifest = result["manifest"]
    assert result["cached"] is False
    assert manifest["duplicate_groups"]["group_count"] == 3
    assert manifest["duplicate_groups"]["excluded_record_count"] == 5
    assert manifest["scenario_statistics"]["A01"]["splits"]["train"]["total_source_records"] == 6
    assert manifest["scenario_statistics"]["A01"]["splits"]["train"]["eligible_records"] == 2
    assert manifest["scenario_statistics"]["A01"]["splits"]["train"]["negative_to_positive"] == 1
    assert manifest["scenario_suitability"]["A01"]["status"] == "LOW_SUPPORT"
    exclusions = [json.loads(line) for line in (output / "exclusions.jsonl").read_text().splitlines()]
    reasons = {row["reason"] for row in exclusions}
    assert reasons == {"exact_duplicate_same_scores", "conflicting_duplicate_scores_quarantine", "cross_split_duplicate_quarantine"}
    assert all("text" not in row for row in exclusions)
    inp1 = [json.loads(line) for line in (output / "A01/train/setting1_text_guidelines.jsonl").read_text().splitlines()]
    inp2 = [json.loads(line) for line in (output / "A01/train/setting2_text_guidelines_previous_label.jsonl").read_text().splitlines()]
    truth = [json.loads(line) for line in (output / "A01/train/evaluation_ground_truth.jsonl").read_text().splitlines()]
    assert len(inp1) == len(inp2) == len(truth) == 2
    assert "previous_label" not in inp1[0]
    assert "previous_label" in inp2[0]
    assert not ({"toxicity", "updated_label", "impact_classification"} & set(inp1[0]))
    assert "text" not in truth[0] and "supporting_annotation_scores" in truth[0]
    assert validate_benchmark(output, GUIDELINES)["passed"] is True
    source_rows = contents["train"]
    assert len(source_rows) == 6  # fixture rows are not real dataset observations


def test_reproducible_generation_and_cache_reuse(tmp_path):
    first, output, _ = _build(tmp_path, ["A01", "A05"])
    first_hashes = first["manifest"]["outputs"]
    result_cached = build_benchmark(tmp_path / "data", output, GUIDELINES, tmp_path / "phase1.json", ["A01", "A05"], 42, False)
    assert result_cached["cached"] is True
    assert result_cached["manifest"]["outputs"] == first_hashes
    rebuilt = build_benchmark(tmp_path / "data", output, GUIDELINES, tmp_path / "phase1.json", ["A01", "A05"], 42, True)
    assert rebuilt["manifest"]["outputs"] == first_hashes
    assert validate_benchmark(output, GUIDELINES)["passed"]


def test_cache_mismatch_and_corrupted_output_are_rejected(tmp_path):
    _, output, _ = _build(tmp_path, ["A01"])
    data_dir, report_path, _ = _write_sources(tmp_path)
    with pytest.raises(ValueError, match="configuration changed"):
        build_benchmark(data_dir, output, GUIDELINES, report_path, ["A03"], 42, False)
    target = output / "A01/train/setting1_text_guidelines.jsonl"
    target.write_text("tampered\n", encoding="utf-8")
    with pytest.raises(ValueError, match="corrupted benchmark output"):
        build_benchmark(data_dir, output, GUIDELINES, report_path, ["A01"], 42, False)
    assert validate_benchmark(output, GUIDELINES)["passed"] is False


def test_source_checksum_mismatch_fails_closed(tmp_path):
    _, output, _ = _build(tmp_path, ["A01"])
    data_dir, report_path, _ = _write_sources(tmp_path)
    train = next(data_dir.glob("train-*.jsonl"))
    train.write_text(train.read_text(encoding="utf-8") + "{}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        build_benchmark(data_dir, output, GUIDELINES, report_path, ["A01"], 42, True)


def test_reports_are_aggregate_only(tmp_path):
    result, output, contents = _build(tmp_path, ["A01"])
    validation = validate_benchmark(output, GUIDELINES)
    audit = make_audit(result, validation, output)
    report_dir = tmp_path / "reports"
    write_reports(audit, report_dir)
    report_text = (report_dir / "phase_02_benchmark_audit.json").read_text(encoding="utf-8")
    assert "unique train" not in report_text
    assert all(row["text"] not in report_text for rows in contents.values() for row in rows)
    assert "output_file_checksums" in json.loads(report_text)
