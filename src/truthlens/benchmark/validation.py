"""Integrity, split, statistics, and leakage checks for built benchmarks."""
import json
from pathlib import Path

from truthlens.config import LABELS
from truthlens.datasets.validation import text_hash
from truthlens.guidelines.evaluator import evaluate_guideline
from truthlens.guidelines.registry import load_registry
from truthlens.benchmark.builder import sha256_file
from truthlens.benchmark.statistics import classify_scenario_support, classify_transition, summarize_split

SPLITS = ("train", "validation", "test")
FORBIDDEN_INPUT_KEYS = set(LABELS) | {
    "updated_label", "impact_classification", "supporting_annotation_scores",
    "reference_rule_evaluation", "ground_truth_provenance", "record_validity_status", "reason_codes",
}


def _read_jsonl(path, errors):
    rows = []
    try:
        with Path(path).open(encoding="utf-8") as stream:
            for index, line in enumerate(stream):
                if not line.strip():
                    errors.append(f"blank JSONL line {index + 1}: {path}")
                    continue
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    errors.append(f"invalid JSONL line {index + 1}: {path}")
    except OSError:
        errors.append(f"missing or unreadable output: {path}")
    return rows


def _contains_forbidden_key(value):
    if isinstance(value, dict):
        if set(value) & FORBIDDEN_INPUT_KEYS:
            return True
        return any(_contains_forbidden_key(child) for child in value.values())
    if isinstance(value, list):
        return any(_contains_forbidden_key(child) for child in value)
    return False


def validate_benchmark(output_dir="data/benchmarks", guideline_dir="configs/guidelines"):
    root = Path(output_dir)
    errors, checked_files, total_inputs = [], 0, 0
    manifest_path = root / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"passed": False, "errors": [f"invalid benchmark manifest: {exc}"], "files_checked": 0}
    registry = load_registry(guideline_dir)
    config = manifest.get("configuration", {})
    for split, source in manifest.get("source_samples", {}).items():
        path = Path(source["path"])
        if not path.is_file() or sha256_file(path) != source.get("sha256"):
            errors.append(f"source sample missing or changed: {split}")
    for relative, expected in manifest.get("outputs", {}).items():
        path = root / relative
        if not path.is_file():
            errors.append(f"benchmark output missing: {relative}")
        elif sha256_file(path) != expected.get("sha256") or path.stat().st_size != expected.get("bytes"):
            errors.append(f"benchmark output checksum mismatch: {relative}")
        else:
            checked_files += 1
    duplicate_path = root / "duplicate_groups.jsonl"
    exclusion_path = root / "exclusions.jsonl"
    duplicate_groups = _read_jsonl(duplicate_path, errors)
    exclusions = _read_jsonl(exclusion_path, errors)
    if len(exclusions) != manifest.get("duplicate_groups", {}).get("excluded_record_count"):
        errors.append("duplicate exclusion count does not match manifest")
    for group in duplicate_groups:
        if "text" in group or "comment_text" in group:
            errors.append("duplicate group manifest contains raw text")
    for item in exclusions:
        if "text" in item or "comment_text" in item:
            errors.append("exclusion manifest contains raw text")
    for gid, expected in manifest.get("configuration", {}).get("guideline_sha256", {}).items():
        actual = [digest for scenario in registry.values() for key, digest in scenario.guideline_checksums.items() if key == gid]
        if len(actual) != 1 or actual[0] != expected:
            errors.append(f"guideline checksum mismatch: {gid}")

    scenario_stats = {}
    for sid in config.get("scenario_ids", []):
        if sid not in registry:
            errors.append(f"scenario missing from current guideline registry: {sid}")
            continue
        scenario = registry[sid]
        scenario_stats[sid] = {}
        hashes_by_split = {split: set() for split in SPLITS}
        excluded_by_split = {split: [item for item in exclusions if item.get("source_split") == split] for split in SPLITS}
        for split in SPLITS:
            directory = root / sid / split
            input_one = _read_jsonl(directory / "setting1_text_guidelines.jsonl", errors)
            input_two = _read_jsonl(directory / "setting2_text_guidelines_previous_label.jsonl", errors)
            truth = _read_jsonl(directory / "evaluation_ground_truth.jsonl", errors)
            total_inputs += len(input_one) + len(input_two)
            if not (len(input_one) == len(input_two) == len(truth)):
                errors.append(f"record count mismatch among settings and truth: {sid}/{split}")
                continue
            ids = [row.get("record_id") for row in truth]
            if len(ids) != len(set(ids)):
                errors.append(f"duplicate record ids in primary benchmark: {sid}/{split}")
            for one, two, gt in zip(input_one, input_two, truth):
                if one.get("record_id") != two.get("record_id") or one.get("record_id") != gt.get("record_id"):
                    errors.append(f"record id mismatch across settings/truth: {sid}/{split}")
                    continue
                if one.get("source_split") != split or two.get("source_split") != split or gt.get("source_split") != split:
                    errors.append(f"official split assignment changed: {sid}/{split}")
                if _contains_forbidden_key(one):
                    errors.append(f"forbidden evaluation field leaked into text-only inputs: {sid}/{split}")
                if _contains_forbidden_key(two):
                    errors.append(f"forbidden evaluation field leaked into previous-label inputs: {sid}/{split}")
                if "previous_label" in one:
                    errors.append(f"setting 1 exposes previous_label: {sid}/{split}")
                if two.get("previous_label") != gt.get("previous_label"):
                    errors.append(f"setting 2 previous label mismatch: {sid}/{split}")
                if one.get("text") != two.get("text") or "text" in gt:
                    errors.append(f"text/ground-truth separation failure: {sid}/{split}")
                digest = text_hash(one["text"])
                if digest in hashes_by_split[split]:
                    errors.append(f"exact duplicate text remains within primary split: {sid}/{split}")
                hashes_by_split[split].add(digest)
                if gt.get("impact_classification") != classify_transition(gt.get("previous_label"), gt.get("updated_label")):
                    errors.append(f"incorrect impact class: {sid}/{split}")
                if gt.get("scenario_id") != sid:
                    errors.append(f"ground-truth scenario mismatch: {sid}/{split}")
                if gt.get("record_validity_status") == "NOT_EVALUABLE" and gt.get("impact_classification") != "NOT_EVALUABLE":
                    errors.append(f"invalid evidence was converted to a label: {sid}/{split}")
                scores = gt.get("supporting_annotation_scores", {})
                old = evaluate_guideline(scenario.previous_guideline, scores)
                new = evaluate_guideline(scenario.updated_guideline, scores)
                if old.get("label") != gt.get("previous_label") or new.get("label") != gt.get("updated_label"):
                    errors.append(f"reference-rule result mismatch: {sid}/{split}")
            if not truth and manifest.get("scenario_statistics", {}).get(sid, {}).get("splits", {}).get(split, {}).get("primary_benchmark_records", 0):
                errors.append(f"empty ground-truth file for non-empty split stats: {sid}/{split}")
            source_count = manifest.get("source_samples", {}).get(split, {}).get("rows")
            if source_count is None:
                errors.append(f"missing source sample row count: {split}")
                continue
            try:
                computed = summarize_split(source_count, excluded_by_split[split], truth)
            except ValueError as exc:
                errors.append(f"statistics reconciliation failed {sid}/{split}: {exc}")
                continue
            expected_stats = manifest.get("scenario_statistics", {}).get(sid, {}).get("splits", {}).get(split)
            if expected_stats is None or any(expected_stats.get(key) != value for key, value in computed.items()):
                errors.append(f"scenario statistics do not reconcile: {sid}/{split}")
            scenario_stats[sid][split] = computed
        combined = set().union(*(hashes_by_split[s] for s in SPLITS))
        if sum(len(hashes_by_split[s]) for s in SPLITS) != len(combined):
            errors.append(f"cross-split exact duplicate was not quarantined: {sid}")
    support = {sid: classify_scenario_support(stats) for sid, stats in scenario_stats.items() if set(stats) == set(SPLITS)}
    if support != manifest.get("scenario_suitability"):
        errors.append("scenario support classifications do not match manifest")
    return {"passed": not errors, "errors": errors, "files_checked": checked_files,
            "duplicate_groups_checked": len(duplicate_groups), "excluded_records_checked": len(exclusions),
            "input_records_checked": total_inputs // 2, "scenario_statistics": scenario_stats,
            "scenario_suitability": support, "configuration_key": config.get("scenario_ids")}
