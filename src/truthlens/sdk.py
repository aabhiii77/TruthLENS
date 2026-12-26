"""Stable local developer API for DataPrecept.

The SDK orchestrates existing validators and engine functions. Exact analysis
does not require the web API or model files. Model-backed modes require explicit
trusted local Phase 4 artifacts and delegate to the Phase 5 engine.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import tempfile
import uuid
from typing import Any, Literal

from truthlens.engine.comparison import compare_guidelines as _compare
from truthlens.engine.detector import abstain_result, base_result, exact_result
from truthlens.engine.migration import proposals
from truthlens.engine.prioritization import prioritize
from truthlens.engine.router import route
from truthlens.engine.schema import load_records, validate_guideline_pair, validate_record
from truthlens.guidelines.schema import validate_guideline
from truthlens.runtime import guideline_directory


class TruthLensError(Exception):
    """Base class for public SDK errors."""


class ValidationError(TruthLensError, ValueError):
    """Input data or guideline does not satisfy the DataPrecept schema."""


class UnsupportedCapabilityError(TruthLensError, RuntimeError):
    """A requested method is unavailable or lacks required evidence."""


@dataclass(frozen=True)
class AnalysisResult:
    """Structured analysis output. Proposals are suggestions, never applied labels."""

    audit: dict[str, Any]
    results: list[dict[str, Any]]
    review_queue: list[dict[str, Any]]
    migration_proposals: list[dict[str, Any]]
    unresolved_records: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_guideline(path: str | Path) -> dict[str, Any]:
    """Load and validate one guideline JSON file without changing its version."""
    p = Path(path)
    if p.is_symlink() or not p.is_file() or p.stat().st_size > 262_144:
        raise ValidationError("guideline path must be a regular file within the size limit")
    try:
        guideline = json.loads(p.read_text(encoding="utf-8"))
        return validate_guideline(guideline)
    except (OSError, json.JSONDecodeError, TypeError, ValueError) as exc:
        raise ValidationError(f"invalid guideline: {exc}") from exc


def load_scenario(scenario_id: str, directory: str | Path | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """Load one bundled/local scenario's previous and updated guidelines."""
    if not isinstance(scenario_id, str) or scenario_id not in {"A01", "A02", "A03", "A04", "A05"}:
        raise ValidationError("scenario_id must be one of A01..A05")
    root = Path(directory) if directory else guideline_directory()
    files = list(root.rglob(f"{scenario_id}.json"))
    if len(files) != 1:
        raise ValidationError(f"expected one guideline definition for {scenario_id}; found {len(files)}")
    try:
        scenario = json.loads(files[0].read_text(encoding="utf-8"))
        validate_guideline(scenario["previous_guideline"])
        validate_guideline(scenario["updated_guideline"])
        return scenario["previous_guideline"], scenario["updated_guideline"]
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        raise ValidationError(f"invalid scenario definition: {exc}") from exc


def compare_guidelines(previous: dict[str, Any], updated: dict[str, Any]) -> dict[str, Any]:
    """Return the existing deterministic guideline comparison structure."""
    return _compare(previous, updated)


def validate_dataset(path: str | Path, *, max_records: int = 100_000,
                     max_input_bytes: int = 52_428_800,
                     max_text_characters: int = 200_000) -> dict[str, Any]:
    """Validate a local UTF-8 JSONL/CSV dataset and return aggregate schema counts."""
    if any(type(x) is not int or x <= 0 for x in (max_records, max_input_bytes, max_text_characters)):
        raise ValidationError("dataset limits must be positive integers")
    config = {"max_records": max_records, "max_input_bytes": max_input_bytes,
              "max_text_characters": max_text_characters}
    try:
        records = load_records(path, config)
    except (OSError, ValueError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValidationError(f"dataset validation failed: {exc}") from exc
    return {"path": str(Path(path).resolve()), "format": Path(path).suffix.lower().lstrip("."),
            "record_count": len(records), "unique_record_ids": len({r["record_id"] for r in records}),
            "fields_present": sorted({k for r in records for k in r}),
            "text_records": sum(isinstance(r.get("text"), str) for r in records),
            "records_with_scores": sum(bool(r.get("scores")) for r in records)}


def _check_records(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not isinstance(records, list) or not records:
        raise ValidationError("records must be a non-empty list")
    checked, seen = [], set()
    for row in records:
        try:
            clean = validate_record(dict(row))
        except (TypeError, ValueError) as exc:
            raise ValidationError(str(exc)) from exc
        if clean["record_id"] in seen:
            raise ValidationError("duplicate record_id in input dataset")
        seen.add(clean["record_id"])
        checked.append(clean)
    return checked


def analyze_records(records: list[dict[str, Any]], previous: dict[str, Any], updated: dict[str, Any], *,
                    dataset_id: str = "local-dataset", mode: Literal["EXACT", "AUTO", "ML_SETTING_1", "ML_SETTING_2"] = "EXACT",
                    review_budget: dict[str, Any] | None = None, model_dir: str | Path | None = None,
                    model_results_path: str | Path | None = None,
                    guideline_dir: str | Path | None = None,
                    trust_model_artifacts: bool = False,
                    engine_config: dict[str, Any] | None = None) -> AnalysisResult:
    """Run analysis on validated records using the DataPrecept analysis engine.

    EXACT uses supplied aggregate scores and is independently installable.
    AUTO/model modes delegate to the Phase 5 service and require an explicit
    artifact directory, Phase 4 results report, guideline directory, and trust
    opt-in for serialized model files.
    """
    rows = _check_records(records)
    try:
        validate_guideline(previous)
        validate_guideline(updated)
        validate_guideline_pair(previous, updated)
    except (TypeError, ValueError) as exc:
        raise ValidationError(str(exc)) from exc
    if not isinstance(dataset_id, str) or not dataset_id.strip() or len(dataset_id) > 512:
        raise ValidationError("dataset_id must be a non-empty identifier up to 512 characters")
    budget = review_budget or {"type": "percent", "value": 0.2}
    if not isinstance(budget, dict) or set(budget) != {"type", "value"}:
        raise ValidationError("review_budget must contain exactly type and value")
    if budget["type"] == "percent":
        value = budget["value"]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
            raise ValidationError("review budget percentage must be between 0 and 1")
    elif budget["type"] == "absolute":
        if type(budget["value"]) is not int or budget["value"] < 0:
            raise ValidationError("absolute review budget must be a non-negative integer")
    else:
        raise ValidationError("review budget type must be percent or absolute")
    run_id = uuid.uuid4().hex
    rule_fields = {term["field"] for guideline in (previous, updated)
        for term in ([guideline["rule"]] if guideline["rule_type"] == "numerical_threshold" else guideline["rule"].get("rules", []))}
    complete_scores = bool(rule_fields) and all(all(row.get("scores", {}).get(field) is not None for field in rule_fields) for row in rows)
    exact_only = mode == "EXACT" or (mode == "AUTO" and complete_scores)
    if exact_only:
        comparison = _compare(previous, updated)

        class NoModels:
            @staticmethod
            def scenario_for(_old, _new):
                return None

            @staticmethod
            def compatible(_old, _new, _setting):
                return None, "MODEL_ARTIFACTS_UNAVAILABLE"

        out, unresolved = [], []
        for row in rows:
            result = base_result(row, run_id, mode, previous, updated, comparison)
            decision = route(row, previous, updated, comparison, mode, NoModels())
            result["routing_reason"] = decision["reason"]
            if decision["method"] == "EXACT":
                result = exact_result(row, result, previous, updated)
            else:
                result = abstain_result(result, decision["reason"])
            out.append(result)
            if result["impact_status"] == "ABSTAINED":
                unresolved.append(result)
        priority = prioritize(out, budget)
        migrations, review = proposals(out)
        audit = {"engine_version": "0.1.0", "run_id": run_id, "dataset_id": dataset_id,
            "analysis_mode": mode, "input_record_count": len(rows), "output_record_count": len(out),
            "processing_status": "COMPLETED", "guideline_comparison": comparison,
            "review_budget": priority, "exact_affected_count": sum(x["impact_status"] == "VERIFIED_AFFECTED" for x in out),
            "exact_unaffected_count": sum(x["impact_status"] == "VERIFIED_UNAFFECTED" for x in out),
            "abstained_count": len(unresolved), "source_modified": False,
            "model_artifacts": "NOT_REQUIRED_FOR_EXACT" if mode == "EXACT" else "NOT_REQUIRED; AUTO resolved with supplied exact score evidence"}
        return AnalysisResult(audit, out, review, migrations, unresolved)
    if mode not in {"AUTO", "ML_SETTING_1", "ML_SETTING_2"}:
        raise UnsupportedCapabilityError(f"unsupported SDK analysis mode: {mode}")
    if not (model_dir and model_results_path and guideline_dir and trust_model_artifacts is True):
        raise UnsupportedCapabilityError("ML/AUTO requires explicit model_dir, model_results_path, guideline_dir, and trust_model_artifacts=True; no model is downloaded or trusted implicitly")
    from truthlens.engine.service import run_analysis
    config = dict(engine_config or {})
    if not config:
        raise UnsupportedCapabilityError("ML/AUTO also requires a validated engine_config mapping")
    config.update({"model_dir": str(Path(model_dir).resolve()), "trusted_run_manifest": str(Path(model_dir) / "run_manifest.json"),
                   "model_registry_source": str(Path(model_results_path).resolve()), "trusted_model_artifacts": True})
    try:
        result = run_analysis(rows, dataset_id=dataset_id, previous=previous, updated=updated, mode=mode,
            review_budget=budget, config=config, model_dir=model_dir, results_path=model_results_path,
            guideline_dir=guideline_dir)
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        raise UnsupportedCapabilityError(f"model-backed analysis unavailable: {exc}") from exc
    return AnalysisResult(result["audit"], result["results"], result["review_queue"],
                          result["migration_proposals"], result["unresolved_records"])


def analyze_file(path: str | Path, previous: dict[str, Any], updated: dict[str, Any], **kwargs) -> AnalysisResult:
    """Load a validated local JSONL/CSV dataset and analyze it without modifying it."""
    limits = {k: kwargs.pop(k) for k in ("max_records", "max_input_bytes", "max_text_characters") if k in kwargs}
    config = {"max_records": limits.get("max_records", 100_000),
              "max_input_bytes": limits.get("max_input_bytes", 52_428_800),
              "max_text_characters": limits.get("max_text_characters", 200_000)}
    try:
        records = load_records(path, config)
    except (OSError, ValueError) as exc:
        raise ValidationError(f"dataset loading failed: {exc}") from exc
    return analyze_records(records, previous, updated, **kwargs)


def write_result(result: AnalysisResult, output_dir: str | Path) -> Path:
    """Write a new JSON report atomically; existing source and outputs are untouched."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"truthlens-{result.audit['run_id']}.json"
    data = (json.dumps(result.to_dict(), ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()
    fd, name = tempfile.mkstemp(prefix=".truthlens-", suffix=".tmp", dir=out)
    temp = Path(name)
    try:
        with os.fdopen(fd, "wb", closefd=True) as stream:
            stream.write(data)
            stream.flush()
        temp.replace(target)
    except Exception:
        temp.unlink(missing_ok=True)
        raise
    return target


__all__ = ["AnalysisResult", "TruthLensError", "ValidationError", "UnsupportedCapabilityError",
           "load_guideline", "load_scenario", "compare_guidelines", "validate_dataset", "analyze_records", "analyze_file", "write_result"]
