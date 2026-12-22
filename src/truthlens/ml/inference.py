"""Restricted local inference for trusted TruthLens model artifacts."""
import json
from pathlib import Path

import joblib
import numpy as np

from truthlens.benchmark.builder import sha256_file
from truthlens.ml.features import candidate_texts, matrix_for
from truthlens.ml.models import scores
from truthlens.ml.policy_constraints import apply_constraint


def _load(model_dir, scenario, setting):
    root = Path(model_dir).resolve()
    manifest = json.loads((root / "run_manifest.json").read_text(encoding="utf-8"))
    entry = manifest["models"].get(f"{scenario}|{setting}")
    if not entry:
        raise ValueError("no approved model for scenario and setting")
    path = (root / entry["path"]).resolve()
    if root not in path.parents or path.suffix != ".joblib" or not path.is_file():
        raise ValueError("model path escapes approved artifact directory")
    if sha256_file(path) != entry["sha256"]:
        raise ValueError("model artifact checksum mismatch")
    return joblib.load(path), entry


def predict(model_dir, record_id, text, scenario, setting, previous_label=None):
    if scenario not in {"A01", "A02", "A03", "A04"}:
        raise ValueError("unsupported scenario")
    if setting not in {"SETTING_1", "SETTING_2"}:
        raise ValueError("unsupported setting")
    if not isinstance(record_id, str) or not record_id:
        raise ValueError("record_id must be a non-empty string")
    if setting == "SETTING_2" and (type(previous_label) is not int or previous_label not in (0, 1)):
        raise ValueError("SETTING_2 requires previous_label 0 or 1")
    bundle, entry = _load(model_dir, scenario, setting)
    row = {"record_id": record_id, "source_dataset_id": "local-inference", "source_dataset_revision": "local", "source_split": "inference", "scenario_id": scenario,
           "previous_guideline": bundle.get("previous_guideline", {}), "updated_guideline": bundle.get("updated_guideline", {}), "text": text}
    # Inference requires the frozen guideline definitions to apply policy semantics.
    from truthlens.guidelines.registry import load_registry
    registry = load_registry("configs/guidelines")
    pair = registry[scenario]
    row["previous_guideline"], row["updated_guideline"] = pair.previous_guideline, pair.updated_guideline
    if setting == "SETTING_2":
        row["previous_label"] = previous_label
    candidate_texts([row], setting)
    matrix = matrix_for([row], setting, bundle["vectorizer"])
    score = scores(bundle["model"], matrix)[0]
    reason = "NONE"
    if setting == "SETTING_2":
        constrained_scores, reasons = apply_constraint([score], [row])
        score, reason = constrained_scores[0], reasons[0]
    if not np.isfinite(score):
        raise ValueError("model produced non-finite ranking score")
    return {"record_id": record_id, "model_id": entry["model_id"], "scenario_id": scenario, "setting": setting, "ranking_score": float(score),
            "affected_probability": None, "probability_status": "UNCALIBRATED", "policy_constraint": reason,
            "reason_codes": ["TEXT_MODEL_RANKING"] + ([reason] if reason != "NONE" else []), "review_recommendation": None}
