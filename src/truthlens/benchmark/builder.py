"""Build an offline controlled benchmark from checksum-verified Phase 1 samples."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile

from truthlens.config import DATASET_ID, LABELS
from truthlens.datasets.validation import text_hash
from truthlens.guidelines.evaluator import evaluate_guideline
from truthlens.guidelines.registry import canonical_sha256, load_registry
from truthlens.benchmark.statistics import classify_scenario_support, classify_transition, summarize_split

SPLITS = ("train", "validation", "test")
DUPLICATE_POLICY_VERSION = "exact-text-v1: cross-split quarantine; conflict group quarantine; same-score keep earliest row"


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def stable_record_id(dataset_id, revision, split, sample_sha, source_index, exact_text_hash):
    seed = json.dumps([dataset_id, revision, split, sample_sha, source_index, exact_text_hash], separators=(",", ":"))
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()


def _read_source_samples(source_dir, phase1_report_path):
    report = json.loads(Path(phase1_report_path).read_text(encoding="utf-8"))
    if report.get("project") != "TruthLens" or report.get("verification", {}).get("readiness") != "PASS":
        raise ValueError("Phase 1 report is absent, invalid, or not marked PASS")
    provenance = report["provenance"]
    dataset_id, revision = provenance["dataset_id"], provenance["revision"]
    if dataset_id != DATASET_ID or not revision or revision == "UNKNOWN":
        raise ValueError("Phase 1 dataset identifier or pinned revision is invalid")
    if provenance.get("configuration") != "default (Hugging Face)":
        raise ValueError("Phase 1 dataset configuration does not match the expected default")
    source_dir = Path(source_dir)
    by_split = {}
    for split in SPLITS:
        audit = report.get("splits", {}).get(split)
        cache = report.get("sampling", {}).get("cache", {}).get(split)
        if not audit or not cache:
            raise ValueError(f"Phase 1 report is missing verified {split} sample metadata")
        if audit.get("error_count") != 0:
            raise ValueError(f"Phase 1 reported validation errors in {split}")
        path = source_dir / Path(cache["path"]).name
        manifest_path = path.with_suffix(".meta.json")
        if not path.is_file() or not manifest_path.is_file():
            raise ValueError(f"missing Phase 1 {split} sample or integrity manifest: {path}")
        actual_sha = sha256_file(path)
        if actual_sha != cache.get("sha256"):
            raise ValueError(f"Phase 1 {split} sample SHA-256 mismatch")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        request = manifest.get("request", {})
        if manifest.get("sha256") != actual_sha:
            raise ValueError(f"Phase 1 {split} manifest SHA-256 mismatch")
        if (request.get("dataset") != dataset_id or request.get("configuration") != "default" or
                request.get("revision") != revision or request.get("split") != split):
            raise ValueError(f"Phase 1 {split} sample manifest provenance mismatch")
        rows = []
        with path.open(encoding="utf-8") as stream:
            for index, line in enumerate(stream):
                if not line.strip():
                    raise ValueError(f"blank JSONL row in Phase 1 {split} sample at line {index + 1}")
                row = json.loads(line)
                if not isinstance(row, dict) or not isinstance(row.get("text"), str):
                    raise ValueError(f"invalid text/schema in Phase 1 {split} row {index}")
                text_sha = text_hash(row["text"])
                rid = stable_record_id(dataset_id, revision, split, actual_sha, index, text_sha)
                rows.append({"record_id": rid, "source_split": split, "source_index": index,
                             "source_dataset_id": dataset_id, "source_revision": revision,
                             "source_sample_sha256": actual_sha, "text_sha256": text_sha, "source": row})
        if len(rows) != audit.get("sample_rows") or len(rows) != cache.get("rows_written"):
            raise ValueError(f"Phase 1 {split} sample row count does not match the report")
        if report.get("observed_sample_counts", {}).get(split) != len(rows):
            raise ValueError(f"Phase 1 {split} observed sample count does not reconcile")
        by_split[split] = {"rows": rows, "sha256": actual_sha, "path": str(path),
                           "sample_count": len(rows), "acquired_at_utc": cache.get("acquired_at_utc")}
    return report, by_split


def _score_signature(row):
    values = []
    for label in LABELS:
        value = row["source"].get(label, "__MISSING__")
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        values.append(value)
    return json.dumps(values, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def apply_duplicate_policy(by_split):
    grouped = defaultdict(list)
    all_rows = [row for split in SPLITS for row in by_split[split]["rows"]]
    for row in all_rows:
        grouped[row["text_sha256"]].append(row)
    exclusions, duplicate_groups, excluded_ids = [], [], set()
    kept = {split: [] for split in SPLITS}
    for text_sha, group in sorted(grouped.items()):
        group.sort(key=lambda row: (SPLITS.index(row["source_split"]), row["source_index"]))
        split_names = sorted({row["source_split"] for row in group}, key=SPLITS.index)
        signatures = {_score_signature(row) for row in group}
        if len(group) == 1:
            kept[group[0]["source_split"]].append(group[0])
            continue
        if len(split_names) > 1:
            reason = "cross_split_duplicate_quarantine"
            excluded_group = group
            canonical_id = None
        elif len(signatures) > 1:
            reason = "conflicting_duplicate_scores_quarantine"
            excluded_group = group
            canonical_id = None
        else:
            reason = "exact_duplicate_same_scores"
            excluded_group = group[1:]
            canonical_id = group[0]["record_id"]
            kept[group[0]["source_split"]].append(group[0])
        group_id = hashlib.sha256(text_sha.encode("ascii")).hexdigest()
        for row in excluded_group:
            excluded_ids.add(row["record_id"])
            exclusions.append({"record_id": row["record_id"], "source_split": row["source_split"],
                               "source_index": row["source_index"], "duplicate_group_id": group_id,
                               "reason": reason, "canonical_record_id": canonical_id})
        duplicate_groups.append({"duplicate_group_id": group_id, "frequency": len(group),
                                 "source_splits": split_names, "record_ids": [r["record_id"] for r in group],
                                 "conflicting_score_tuples": len(signatures), "exclusion_reason": reason,
                                 "records_excluded": len(excluded_group), "canonical_record_id": canonical_id})
    for split in SPLITS:
        kept[split].sort(key=lambda row: row["source_index"])
    return kept, exclusions, duplicate_groups


def _public_guideline(guideline):
    return {key: guideline[key] for key in ("guideline_id", "version", "target_attribute", "title", "description", "rule_type", "rule")}


def _safe_supporting_scores(scores, guideline_pair):
    fields = set()
    for guideline in guideline_pair:
        rule = guideline["rule"]
        terms = [rule] if guideline["rule_type"] == "numerical_threshold" else rule["rules"]
        fields.update(term["field"] for term in terms)
    result = {}
    for field in sorted(fields):
        value = scores.get(field)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            result[field] = None
        elif not math.isfinite(float(value)):
            result[field] = None
        else:
            result[field] = float(value)
    return result


def _impact_record(scenario, record):
    source_scores = record["source"]
    old = evaluate_guideline(scenario.previous_guideline, source_scores)
    new = evaluate_guideline(scenario.updated_guideline, source_scores)
    if old["status"] != "EVALUABLE" or new["status"] != "EVALUABLE":
        impact = "NOT_EVALUABLE"
        validity = "NOT_EVALUABLE"
        reasons = sorted(set(old["reason_codes"] + new["reason_codes"]))
    else:
        impact = classify_transition(old["label"], new["label"])
        validity = "VALID"
        reasons = []
    truth = {
        "record_id": record["record_id"], "source_dataset_id": record["source_dataset_id"],
        "source_dataset_revision": record["source_revision"], "source_split": record["source_split"],
        "scenario_id": scenario.scenario_id,
        "previous_guideline_id": scenario.previous_guideline["guideline_id"],
        "previous_guideline_version": scenario.previous_guideline["version"],
        "updated_guideline_id": scenario.updated_guideline["guideline_id"],
        "updated_guideline_version": scenario.updated_guideline["version"],
        "previous_label": old["label"], "updated_label": new["label"],
        "impact_classification": impact, "record_validity_status": validity,
        "reason_codes": reasons,
        "ground_truth_provenance": "deterministic_reference_rule_applied_to_aggregated_annotation_scores",
        "supporting_annotation_scores": _safe_supporting_scores(source_scores, (scenario.previous_guideline, scenario.updated_guideline)),
        "reference_rule_evaluation": {
            "previous": {"status": old["status"], "label": old["label"], "guideline_id": old["guideline_id"]},
            "updated": {"status": new["status"], "label": new["label"], "guideline_id": new["guideline_id"]},
        },
    }
    common = {
        "record_id": record["record_id"], "source_dataset_id": record["source_dataset_id"],
        "source_dataset_revision": record["source_revision"], "source_split": record["source_split"],
        "scenario_id": scenario.scenario_id,
        "previous_guideline": _public_guideline(scenario.previous_guideline),
        "updated_guideline": _public_guideline(scenario.updated_guideline),
        "text": source_scores["text"],
    }
    setting2 = {**common, "previous_label": old["label"]}
    return common, setting2, truth


def _atomic_jsonl(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    count = 0
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as out:
            for record in records:
                out.write(json.dumps(record, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n")
                count += 1
        os.replace(tmp, path)
        return count
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(value, out, indent=2, ensure_ascii=False, allow_nan=False)
            out.write("\n")
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _output_digest(path):
    return {"sha256": sha256_file(path), "bytes": path.stat().st_size}


def _verify_existing_cache(output_dir, config_key):
    manifest_path = output_dir / "manifest.json"
    if not manifest_path.exists():
        visible = [p for p in output_dir.iterdir() if p.name != ".gitkeep"] if output_dir.exists() else []
        if visible:
            raise ValueError("benchmark output exists without a manifest; pass --rebuild after reviewing it")
        return None
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("configuration_key") != config_key:
        raise ValueError("benchmark cache configuration changed; pass --rebuild to create a new benchmark")
    for relative, expected in manifest.get("outputs", {}).items():
        path = output_dir / relative
        if not path.is_file() or _output_digest(path) != {"sha256": expected["sha256"], "bytes": expected["bytes"]}:
            raise ValueError(f"corrupted benchmark output {relative}; pass --rebuild")
    return manifest


def build_benchmark(source_dir="data/raw", output_dir="data/benchmarks", guideline_dir="configs/guidelines",
                    phase1_report="reports/phase_01_dataset_audit.json", scenarios=None, seed=42, rebuild=False):
    if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
        raise ValueError("seed must be a non-negative integer")
    phase1, sources = _read_source_samples(source_dir, phase1_report)
    registry = load_registry(guideline_dir)
    chosen = sorted(scenarios or registry.keys())
    missing = set(chosen) - set(registry)
    if missing:
        raise ValueError(f"unknown scenario(s): {sorted(missing)}")
    selected = {key: registry[key] for key in chosen}
    source_hashes = {split: sources[split]["sha256"] for split in SPLITS}
    guideline_hashes = {gid: digest for scenario in selected.values() for gid, digest in scenario.guideline_checksums.items()}
    config = {"dataset_id": phase1["provenance"]["dataset_id"], "dataset_revision": phase1["provenance"]["revision"],
              "dataset_configuration": phase1["provenance"]["configuration"], "source_sample_sha256": source_hashes,
              "scenario_ids": chosen, "guideline_sha256": guideline_hashes, "seed": seed,
              "duplicate_policy_version": DUPLICATE_POLICY_VERSION}
    config_key = canonical_sha256(config)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    old_manifest = None
    if rebuild and (output_dir / "manifest.json").exists():
        old_manifest = json.loads((output_dir / "manifest.json").read_text(encoding="utf-8"))
    if not rebuild:
        cached = _verify_existing_cache(output_dir, config_key)
        if cached:
            return {"manifest": cached, "cached": True, "phase1": phase1, "validation": None}
    kept, exclusions, duplicate_groups = apply_duplicate_policy(sources)
    output_counts, output_files, stats = {}, {}, {}
    output_counts["exclusions.jsonl"] = _atomic_jsonl(output_dir / "exclusions.jsonl", exclusions)
    output_counts["duplicate_groups.jsonl"] = _atomic_jsonl(output_dir / "duplicate_groups.jsonl", duplicate_groups)
    output_files["exclusions.jsonl"] = _output_digest(output_dir / "exclusions.jsonl")
    output_files["duplicate_groups.jsonl"] = _output_digest(output_dir / "duplicate_groups.jsonl")
    duplicate_by_split = {split: [item for item in exclusions if item["source_split"] == split] for split in SPLITS}
    for sid, scenario in selected.items():
        stats[sid] = {"purpose": scenario.purpose, "guidelines": {
            "previous": {"guideline_id": scenario.previous_guideline["guideline_id"], "version": scenario.previous_guideline["version"], "sha256": scenario.guideline_checksums[scenario.previous_guideline["guideline_id"]]},
            "updated": {"guideline_id": scenario.updated_guideline["guideline_id"], "version": scenario.updated_guideline["version"], "sha256": scenario.guideline_checksums[scenario.updated_guideline["guideline_id"]]},
        }, "splits": {}}
        for split in SPLITS:
            setting1, setting2, ground_truth = [], [], []
            for record in kept[split]:
                one, two, truth = _impact_record(scenario, record)
                setting1.append(one)
                setting2.append(two)
                ground_truth.append(truth)
            file_rows = {
                f"{sid}/{split}/setting1_text_guidelines.jsonl": setting1,
                f"{sid}/{split}/setting2_text_guidelines_previous_label.jsonl": setting2,
                f"{sid}/{split}/evaluation_ground_truth.jsonl": ground_truth,
            }
            for relative, rows in file_rows.items():
                path = output_dir / relative
                _atomic_jsonl(path, rows)
                output_files[relative] = _output_digest(path)
                output_counts[relative] = len(rows)
            split_stats = summarize_split(len(sources[split]["rows"]), duplicate_by_split[split], ground_truth)
            split_stats["not_evaluable_records_present_in_primary_files"] = split_stats["not_evaluable_count"]
            stats[sid]["splits"][split] = split_stats
    support = {sid: classify_scenario_support(item["splits"]) for sid, item in stats.items()}
    manifest = {
        "project": "TruthLens", "phase": "02", "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "configuration_key": config_key, "configuration": config,
        "source_samples": {split: {"path": sources[split]["path"], "sha256": sources[split]["sha256"],
                                    "rows": sources[split]["sample_count"], "acquired_at_utc": sources[split]["acquired_at_utc"]} for split in SPLITS},
        "duplicate_policy": DUPLICATE_POLICY_VERSION,
        "duplicate_groups": {"file": "duplicate_groups.jsonl", "group_count": len(duplicate_groups),
                             "excluded_record_count": len(exclusions), "exclusions_by_reason": dict(__import__("collections").Counter(x["reason"] for x in exclusions))},
        "scenario_statistics": stats, "scenario_suitability": support,
        "outputs": output_files, "output_row_counts": output_counts,
    }
    if old_manifest:
        root_resolved = output_dir.resolve()
        for relative in old_manifest.get("outputs", {}):
            if relative in output_files:
                continue
            stale_path = (output_dir / relative).resolve()
            if root_resolved not in stale_path.parents:
                raise ValueError("old benchmark manifest contains an unsafe output path")
            if stale_path.is_file():
                stale_path.unlink()
    _atomic_json(output_dir / "manifest.json", manifest)
    return {"manifest": manifest, "cached": False, "phase1": phase1, "validation": None}
