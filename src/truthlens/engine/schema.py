"""Strict dataset and request validation for engine inputs."""
import csv
import json
import math
from pathlib import Path

from truthlens.config import LABELS
from truthlens.guidelines.schema import validate_guideline

RECORD_FIELDS = {"record_id", "text", "scores", "previous_label", "previous_label_guideline_id", "previous_label_guideline_version", "source_split", "source_dataset_id", "source_dataset_revision"}
SCORE_FIELDS = set(LABELS)
MODES = {"AUTO", "EXACT", "ML_SETTING_1", "ML_SETTING_2", "REVIEW_ONLY"}


def validate_guideline_pair(previous, updated):
    expected = {"guideline_id", "version", "target_attribute", "title", "description", "rule_type", "rule", "missing_value_policy", "uncertain_case_policy", "change_rationale", "provenance", "experimental_status"}
    for guideline in (previous, updated):
        if not isinstance(guideline, dict) or set(guideline) != expected:
            raise ValueError("guideline envelope has missing or unauthorized fields")
        for field in ("guideline_id", "version", "target_attribute"):
            if not isinstance(guideline[field], str) or not guideline[field]:
                raise ValueError(f"guideline {field} must be a non-empty string")
    if previous["target_attribute"] != updated["target_attribute"]:
        raise ValueError("previous and updated guidelines must target the same attribute")
    try:
        validate_guideline(previous)
        validate_guideline(updated)
    except ValueError:
        # Preserve a well-formed envelope so unsupported rule semantics can abstain per record.
        return False
    if previous["guideline_id"] == updated["guideline_id"] and previous != updated:
        raise ValueError("one guideline identifier cannot represent different guideline contents")
    return True


def validate_record(raw, max_text_characters=200000):
    if not isinstance(raw, dict):
        raise ValueError("record must be a JSON object")
    unknown = set(raw) - RECORD_FIELDS
    if unknown:
        raise ValueError(f"unauthorized record fields: {sorted(unknown)}")
    if not isinstance(raw.get("record_id"), str) or not raw["record_id"].strip() or len(raw["record_id"]) > 256:
        raise ValueError("record_id must be a non-empty string of at most 256 characters")
    if "text" in raw and (not isinstance(raw["text"], str) or len(raw["text"]) > max_text_characters):
        raise ValueError("text must be a string within the configured character limit")
    if "previous_label" in raw and raw["previous_label"] is not None and (type(raw["previous_label"]) is not int or raw["previous_label"] not in (0, 1)):
        raise ValueError("previous_label must be null, 0, or 1")
    scores = raw.get("scores")
    if scores is not None:
        if not isinstance(scores, dict) or set(scores) - SCORE_FIELDS:
            raise ValueError("scores must be an object containing only supported annotation attributes")
        for name, value in scores.items():
            if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or not 0 <= value <= 1):
                raise ValueError(f"score {name} must be null or finite numeric within [0, 1]")
    for field in ("previous_label_guideline_id", "previous_label_guideline_version", "source_split", "source_dataset_id", "source_dataset_revision"):
        if field in raw and raw[field] is not None and (not isinstance(raw[field], str) or len(raw[field]) > 256):
            raise ValueError(f"{field} must be a short string or null")
    return raw


def validate_request(dataset_id, previous, updated, mode, review_budget, config, records):
    if not isinstance(dataset_id, str) or not dataset_id.strip() or len(dataset_id) > 512:
        raise ValueError("dataset_id must be a non-empty identifier or local reference")
    validate_guideline_pair(previous, updated)
    if mode not in MODES:
        raise ValueError(f"unsupported analysis mode: {mode}")
    if config.get("schema_version") != "1.0" or config.get("engine_version") != "0.1.0":
        raise ValueError("unsupported engine configuration version")
    if mode not in config.get("supported_modes", []):
        raise ValueError("analysis mode is not enabled by the validated engine configuration")
    if mode in {"AUTO", "ML_SETTING_1", "ML_SETTING_2"}:
        model_root_input = Path(config.get("model_dir", ""))
        if model_root_input.is_symlink():
            raise ValueError("model artifact directory cannot be a symlink")
        root_exists = model_root_input.exists() and model_root_input.is_dir()
        trusted = config.get("trusted_model_artifacts") is True
        if mode in {"ML_SETTING_1", "ML_SETTING_2"} and not trusted:
            raise ValueError("explicit ML mode requires trusted_model_artifacts=true")
        if mode == "AUTO" and root_exists and not trusted:
            raise ValueError("AUTO with available model artifacts requires explicit trusted_model_artifacts=true")
        if not root_exists and mode == "AUTO":
            # Exact-evidence records still run; model-only records abstain via the empty registry.
            pass
        elif not root_exists:
            raise ValueError("configured model artifact directory is unavailable")
        try:
            configured_model_root = model_root_input.resolve(strict=True)
        except OSError as exc:
            if mode != "AUTO":
                raise ValueError("configured model artifact directory is unavailable") from exc
            configured_model_root = model_root_input.resolve()
        if root_exists and not configured_model_root.is_dir():
            raise ValueError("configured model artifact path must be a directory")
    if type(config.get("batch_size")) is not int or not 1 <= config["batch_size"] <= config.get("max_batch_size", 0):
        raise ValueError("invalid configured batch size")
    if type(config.get("max_records")) is not int or config["max_records"] < 1:
        raise ValueError("invalid configured record limit")
    seen = set()
    for record in records:
        validate_record(record, config["max_text_characters"])
        if record["record_id"] in seen:
            raise ValueError("duplicate record_id in input dataset")
        seen.add(record["record_id"])
    kind, value = review_budget["type"], review_budget["value"]
    if kind == "percent":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1:
            raise ValueError("review budget percentage must be between 0 and 1")
    elif kind == "absolute":
        if type(value) is not int or value < 0:
            raise ValueError("absolute review budget must be a non-negative integer")
    else:
        raise ValueError("review budget type must be percent or absolute")
    return len(seen)


def load_records(path, config):
    path = Path(path)
    if path.stat().st_size > config["max_input_bytes"]:
        raise ValueError("input file exceeds configured size limit")
    records = []
    if path.suffix.lower() == ".jsonl":
        with path.open(encoding="utf-8") as stream:
            for line_number, line in enumerate(stream, 1):
                if len(records) >= config["max_records"]:
                    raise ValueError("input exceeds configured record limit")
                if not line.strip():
                    raise ValueError(f"blank JSONL row at line {line_number}")
                try:
                    records.append(validate_record(json.loads(line), config["max_text_characters"]))
                except (json.JSONDecodeError, ValueError) as exc:
                    raise ValueError(f"invalid input record at line {line_number}: {exc}") from exc
    elif path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            for line_number, row in enumerate(reader, 2):
                if len(records) >= config["max_records"]:
                    raise ValueError("input exceeds configured record limit")
                allowed = {"record_id", "text", "previous_label", "previous_label_guideline_id", "previous_label_guideline_version", "source_split", "source_dataset_id", "source_dataset_revision", *SCORE_FIELDS}
                if set(row) - allowed:
                    raise ValueError(f"unauthorized CSV columns: {sorted(set(row)-allowed)}")
                item = {k: v for k, v in row.items() if k in RECORD_FIELDS and v not in (None, "")}
                if "previous_label" in item:
                    try:
                        item["previous_label"] = int(item["previous_label"])
                    except ValueError as exc:
                        raise ValueError(f"invalid previous_label at CSV row {line_number}") from exc
                scores = {name: row[name] for name in SCORE_FIELDS if row.get(name, "") != ""}
                if scores:
                    try:
                        item["scores"] = {key: float(value) for key, value in scores.items()}
                    except ValueError as exc:
                        raise ValueError(f"invalid numeric score at CSV row {line_number}") from exc
                records.append(validate_record(item, config["max_text_characters"]))
    else:
        raise ValueError("input must be UTF-8 JSONL or CSV")
    if len(records) > config["max_records"]:
        raise ValueError("input exceeds configured record limit")
    identifiers = [row["record_id"] for row in records]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("duplicate record_id in input dataset")
    return records
