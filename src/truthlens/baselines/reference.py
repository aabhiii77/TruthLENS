"""Independent score-aware exact-rule reference, separate from candidates."""
import json
from pathlib import Path

from truthlens.benchmark.builder import sha256_file, stable_record_id
from truthlens.benchmark.statistics import classify_transition
from truthlens.config import DATASET_ID
from truthlens.guidelines.evaluator import evaluate_guideline
from truthlens.datasets.validation import text_hash


def recompute_reference(source_dir, manifest, registry, candidate_ids_by_key):
    """Recompute from checksum-verified Phase 1 scores, without reading GT."""
    result = {}
    for split, source in manifest["source_samples"].items():
        path = Path(source_dir) / Path(source["path"]).name
        if not path.is_file() or sha256_file(path) != source["sha256"]:
            raise ValueError(f"score-aware reference source checksum mismatch for {split}")
        revision = manifest["configuration"]["dataset_revision"]
        if manifest["configuration"]["dataset_id"] != DATASET_ID:
            raise ValueError("unexpected dataset for score-aware reference")
        with path.open(encoding="utf-8") as stream:
            for index, line in enumerate(stream):
                source_row = json.loads(line)
                record_id = stable_record_id(DATASET_ID, revision, split, source["sha256"], index, text_hash(source_row["text"]))
                for sid in manifest["configuration"]["scenario_ids"]:
                    key = (sid, split)
                    if key not in candidate_ids_by_key:
                        continue
                    if record_id not in candidate_ids_by_key[key]:
                        continue
                    scenario = registry[sid]
                    old = evaluate_guideline(scenario.previous_guideline, source_row)
                    new = evaluate_guideline(scenario.updated_guideline, source_row)
                    impact = classify_transition(old["label"], new["label"])
                    result.setdefault(key, []).append({
                        "record_id": record_id,
                        "previous_label": old["label"], "updated_label": new["label"],
                        "impact_classification": impact,
                        "affected": impact in {"NEGATIVE_TO_POSITIVE", "POSITIVE_TO_NEGATIVE"},
                        "status": "NOT_EVALUABLE" if impact == "NOT_EVALUABLE" else "EVALUABLE",
                    })
    return result
