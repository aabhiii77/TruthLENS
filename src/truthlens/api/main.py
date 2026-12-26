"""Versioned local REST API; application services delegate analysis to Phase 5."""

from __future__ import annotations

import csv
from datetime import datetime, timedelta, timezone
import hashlib
import io
from itertools import islice
import json
import logging
import math
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
from threading import BoundedSemaphore
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, contextmanager
from typing import Annotated, Any, Literal

from fastapi import FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field, WithJsonSchema, field_validator

from truthlens.api import API_VERSION
from truthlens.api.dataset_records import (
    DEFAULT_RECORD_CHARACTERS,
    UploadTooLarge,
    iter_records,
    open_records,
    stage_upload,
)
from truthlens.api.result_index import (
    APPROVAL_FIELDS, CATALOG, CHUNK_BYTES, IncompatibleRankingGroups,
    IndexIntegrityError, IndexedRun, build_index, verified_download,
)
from truthlens.api.security_controls import ByteBudget, StorageLimit, private_path, tree_bytes
from truthlens.api.streaming_exact import ResultCounts, write_exact
from truthlens.api.streaming_ml import write_ranked
from truthlens.engine.migration import is_mandatory_queue_item
from truthlens.api.persistence.database import Database
from truthlens.api.persistence.jobs import JobQueue, LeaseLost, QueueFull, start_dispatcher
from truthlens.api.policy_presets import (
    PRESETS,
    PolicyPreset,
    PolicyPresetList,
    PresetActivation,
    resolve_preset,
)
from truthlens.capabilities import get_capabilities
from truthlens.config import LABELS
from truthlens.runtime import data_directory, load_api_config, load_engine_config
from truthlens.engine import ENGINE_VERSION
from truthlens.engine.comparison import compare_guidelines
from truthlens.engine.registry import ModelRegistry
from truthlens.engine.schema import SCORE_FIELDS
from truthlens.engine.service import run_analysis
from truthlens.guidelines.schema import validate_guideline
from truthlens.guidelines.registry import canonical_sha256

logger = logging.getLogger("truthlens.api")
ROOT = Path(__file__).resolve().parents[3]


def _load_api_engine_config():
    config = load_engine_config()
    # The unauthenticated API only deserializes models after explicit local opt-in.
    config["trusted_model_artifacts"] = os.environ.get("TRUTHLENS_TRUST_MODEL_ARTIFACTS") == "1"
    return config


ALLOWED_HOSTS = {"127.0.0.1", "localhost", "testserver"}
SUPPORTED_MODES = {"AUTO", "EXACT", "ML_SETTING_1", "ML_SETTING_2", "REVIEW_ONLY"}


class HealthResponse(BaseModel):
    status: Literal["ok"]
    api_version: str
    engine_version: str


class ReadinessResponse(BaseModel):
    status: Literal["READY", "DEGRADED", "NOT_READY"]
    database_ready: bool
    storage_ready: bool
    engine_ready: bool
    model_registry_ready: bool
    unavailable_models: list[str]


class CapabilitiesResponse(BaseModel):
    analysis_modes: list[Literal["AUTO", "EXACT", "ML_SETTING_1", "ML_SETTING_2", "REVIEW_ONLY"]]
    rule_types: list[Literal["numerical_threshold", "logical_conjunction", "logical_disjunction"]]
    guideline_changes: list[
        Literal[
            "UNCHANGED",
            "THRESHOLD_EXPANSION",
            "THRESHOLD_CONTRACTION",
            "LOGICAL_EXPANSION",
            "LOGICAL_CONTRACTION",
            "COMPLEX_CHANGE",
            "UNSUPPORTED_CHANGE",
        ]
    ]
    available_ml_scenarios: list[str]
    unavailable_models: list[dict[str, str]]
    dataset_formats: list[Literal["csv", "jsonl"]]
    upload_limits: dict[str, int]
    score_interpretation: str
    semantic_migration: Literal["UNVALIDATED"]
    automatic_relabelling: Literal["DISABLED"]


class DatasetUploadResponse(BaseModel):
    dataset_id: str
    original_filename: str
    sha256: str
    size_bytes: int
    record_count: int
    validation_status: str
    created_at: str
    available_fields: list[str]
    available_evidence: list[str]
    warnings: list[str]


DECISIONS = {
    "APPROVE_PROPOSAL",
    "REJECT_PROPOSAL",
    "CONFIRM_UNCHANGED",
    "ASSIGN_UPDATED_LABEL",
    "DEFER",
    "NEEDS_CONTEXT",
}


def utcnow():
    return datetime.now(timezone.utc).isoformat()


def canonical(value):
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ThresholdRule(StrictModel):
    field: Literal[
        "toxicity",
        "severe_toxicity",
        "obscene",
        "threat",
        "insult",
        "identity_attack",
        "sexual_explicit",
    ]
    operator: Literal[">=", ">", "<=", "<", "==", "!="]
    threshold: float | int = Field(ge=0, le=1)


class CompositeRule(StrictModel):
    rules: list[ThresholdRule] = Field(min_length=2)


class GuidelineProvenance(BaseModel):
    model_config = ConfigDict(extra="allow")
    origin: str = Field(min_length=1)


class GuidelinePayload(StrictModel):
    guideline_id: str = Field(pattern=r"^[a-z][a-z0-9_-]{2,63}$")
    version: str = Field(pattern=r"^v[1-9][0-9]*$")
    target_attribute: Literal[
        "toxicity",
        "severe_toxicity",
        "obscene",
        "threat",
        "insult",
        "identity_attack",
        "sexual_explicit",
        "composite_moderation",
    ]
    title: str = Field(min_length=1)
    description: str = Field(min_length=1)
    rule_type: Literal["numerical_threshold", "logical_conjunction", "logical_disjunction"]
    rule: ThresholdRule | CompositeRule
    missing_value_policy: Literal["not_evaluable"]
    uncertain_case_policy: Literal["not_evaluable"]
    change_rationale: str = Field(min_length=1)
    provenance: GuidelineProvenance
    experimental_status: Literal["EXPERIMENTAL_NOT_HISTORICAL"]


GUIDELINE_REQUEST_JSON_SCHEMA = {
    "type": "object",
    "required": [
        "guideline_id",
        "version",
        "target_attribute",
        "title",
        "description",
        "rule_type",
        "rule",
        "missing_value_policy",
        "uncertain_case_policy",
        "change_rationale",
        "provenance",
        "experimental_status",
    ],
    "properties": {
        "guideline_id": {"type": "string", "pattern": r"^[a-z][a-z0-9_-]{2,63}$"},
        "version": {"type": "string", "pattern": r"^v[1-9][0-9]*$"},
        "target_attribute": {
            "type": "string",
            "enum": [
                "toxicity",
                "severe_toxicity",
                "obscene",
                "threat",
                "insult",
                "identity_attack",
                "sexual_explicit",
                "composite_moderation",
            ],
        },
        "title": {"type": "string", "minLength": 1},
        "description": {"type": "string", "minLength": 1},
        "rule_type": {
            "type": "string",
            "enum": ["numerical_threshold", "logical_conjunction", "logical_disjunction"],
        },
        "rule": {
            "oneOf": [
                {
                    "type": "object",
                    "required": ["field", "operator", "threshold"],
                    "properties": {
                        "field": {"type": "string", "enum": list(LABELS)},
                        "operator": {"type": "string", "enum": [">=", ">", "<=", "<", "==", "!="]},
                        "threshold": {"type": "number", "minimum": 0, "maximum": 1},
                    },
                    "additionalProperties": False,
                },
                {
                    "type": "object",
                    "required": ["rules"],
                    "properties": {
                        "rules": {
                            "type": "array",
                            "minItems": 2,
                            "items": {
                                "type": "object",
                                "required": ["field", "operator", "threshold"],
                                "properties": {
                                    "field": {"type": "string", "enum": list(LABELS)},
                                    "operator": {
                                        "type": "string",
                                        "enum": [">=", ">", "<=", "<", "==", "!="],
                                    },
                                    "threshold": {"type": "number", "minimum": 0, "maximum": 1},
                                },
                                "additionalProperties": False,
                            },
                        }
                    },
                    "additionalProperties": False,
                },
            ]
        },
        "missing_value_policy": {"const": "not_evaluable", "type": "string"},
        "uncertain_case_policy": {"const": "not_evaluable", "type": "string"},
        "change_rationale": {"type": "string", "minLength": 1},
        "provenance": {
            "type": "object",
            "required": ["origin"],
            "properties": {"origin": {"type": "string", "minLength": 1}},
            "additionalProperties": True,
        },
        "experimental_status": {
            "const": "EXPERIMENTAL_NOT_HISTORICAL",
            "type": "string",
        },
    },
    "allOf": [
        {
            "if": {
                "properties": {"rule_type": {"const": "numerical_threshold"}},
                "required": ["rule_type"],
            },
            "then": {"properties": {"rule": {"not": {"required": ["rules"]}}}},
        },
        {
            "if": {
                "properties": {
                    "rule_type": {"enum": ["logical_conjunction", "logical_disjunction"]}
                },
                "required": ["rule_type"],
            },
            "then": {"properties": {"rule": {"not": {"required": ["field"]}}}},
        },
    ],
    "additionalProperties": False,
}


class GuidelineRequest(StrictModel):
    guideline: Annotated[
        dict[str, Any],
        WithJsonSchema(GUIDELINE_REQUEST_JSON_SCHEMA),
    ]


class GuidelineRegistrationResponse(BaseModel):
    guideline_id: str
    version: str
    sha256: str
    created_at: str
    duplicate: bool


class GuidelineMetaResponse(BaseModel):
    guideline_id: str
    version: str
    sha256: str
    created_at: str


class GuidelineListResponse(BaseModel):
    items: list[GuidelineMetaResponse]


class GuidelineDetailResponse(BaseModel):
    guideline: GuidelinePayload
    sha256: str
    created_at: str


class GuidelineComparisonResult(BaseModel):
    previous_guideline_id: str | None
    previous_guideline_version: str | None
    updated_guideline_id: str | None
    updated_guideline_version: str | None
    previous_checksum: str | None
    updated_checksum: str | None
    direction: Literal["UNKNOWN", "unchanged", "expansion", "contraction"]
    changed_parameters: list[str]
    reason_codes: list[str]
    change_type: Literal[
        "UNCHANGED",
        "THRESHOLD_EXPANSION",
        "THRESHOLD_CONTRACTION",
        "LOGICAL_EXPANSION",
        "LOGICAL_CONTRACTION",
        "COMPLEX_CHANGE",
        "UNSUPPORTED_CHANGE",
    ]


class GuidelineComparisonResponse(BaseModel):
    previous_guideline_id: str
    updated_guideline_id: str
    previous_checksum: str
    updated_checksum: str
    comparison: GuidelineComparisonResult
    compatible_analysis_modes: list[
        Literal["AUTO", "EXACT", "ML_SETTING_1", "ML_SETTING_2", "REVIEW_ONLY"]
    ]
    previous_rule_signature: str
    updated_rule_signature: str
    required_annotation_evidence: list[str]
    compatible_ml_scenario: str | None
    warnings: list[str]


AnalysisStatus = Literal[
    "QUEUED", "VALIDATING", "RUNNING", "COMPLETED", "FAILED", "CANCELLED", "INTERRUPTED"
]
AnalysisModeValue = Literal["AUTO", "EXACT", "ML_SETTING_1", "ML_SETTING_2", "REVIEW_ONLY"]
GuidelineChangeValue = Literal[
    "UNCHANGED",
    "THRESHOLD_EXPANSION",
    "THRESHOLD_CONTRACTION",
    "LOGICAL_EXPANSION",
    "LOGICAL_CONTRACTION",
    "COMPLEX_CHANGE",
    "UNSUPPORTED_CHANGE",
]
ReviewStatusValue = Literal[
    "UNRESOLVED",
    "REQUIRED",
    "NOT_QUEUED",
    "SELECTED",
    "DEFERRED_BY_BUDGET",
    "UNRESOLVED_NOT_SELECTED",
    "NOT_REQUIRED_FOR_REVIEW_QUEUE",
]


class AnalysisListItemResponse(BaseModel):
    dataset_name: str | None = None
    id: str
    status: AnalysisStatus
    mode: Literal["AUTO", "EXACT", "ML_SETTING_1", "ML_SETTING_2", "REVIEW_ONLY"]
    dataset_id: str
    created_at: str
    started_at: str | None
    completed_at: str | None


class AnalysisListResponse(BaseModel):
    items: list[AnalysisListItemResponse]
    total: int
    page: int
    page_size: int


class AnalysisAcceptedResponse(BaseModel):
    run_id: str
    status: str
    created_at: str
    idempotent_replay: bool | None = None
    dataset_id: str | None = None
    previous_guideline_id: str | None = None
    updated_guideline_id: str | None = None
    requested_mode: (
        Literal["AUTO", "EXACT", "ML_SETTING_1", "ML_SETTING_2", "REVIEW_ONLY"] | None
    ) = None


ReviewDecisionValue = Literal[
    "APPROVE_PROPOSAL",
    "REJECT_PROPOSAL",
    "CONFIRM_UNCHANGED",
    "ASSIGN_UPDATED_LABEL",
    "DEFER",
    "NEEDS_CONTEXT",
]
ExportType = Literal[
    "summary.json",
    "impact_results.jsonl",
    "review_queue.csv",
    "migration_proposals.csv",
    "approved_migration_patch.csv",
    "run_manifest.json",
    "human_review_audit.json",
    "engine_audit.json",
]


class ApiErrorResponse(BaseModel):
    error_code: str
    message: str
    request_id: str | None
    details: Any
    retryable: bool


API_ERROR_RESPONSES = {
    status: {"model": ApiErrorResponse, "description": "DataPrecept API error response"}
    for status in (400, 404, 409, 413, 415, 422, 429, 500)
}


class AnalysisProgressResponse(BaseModel):
    stage: str
    processed_records: int | None = None
    total_records: int | None = None
    percent: float | None = None


class AnalysisErrorSummaryResponse(BaseModel):
    error_code: str
    message: str
    request_id: str | None = None
    details: Any = None
    retryable: bool | None = None


class AnalysisDetailResponse(BaseModel):
    run_id: str
    status: AnalysisStatus
    requested_mode: AnalysisModeValue
    dataset_id: str
    previous_guideline_id: str
    updated_guideline_id: str
    created_at: str
    started_at: str | None
    completed_at: str | None
    progress: AnalysisProgressResponse
    can_cancel: bool = False
    can_retry: bool = False
    total_records: int | None
    processed_records: int
    warning_summary: list[str]
    error_summary: AnalysisErrorSummaryResponse | None


class ReviewBudgetResponse(BaseModel):
    type: Literal["percent", "absolute"]
    value: float


class RunSummaryResponse(BaseModel):
    review_candidate_records: int | None = None
    total_submitted_records: int
    structurally_valid_records: int
    invalid_records: int
    exact_evaluation_records: int
    ml_ranked_records: int
    verified_affected_records: int
    verified_unaffected_records: int
    conditional_policy_exclusions: int
    abstained_records: int
    selected_review_records: int
    deferred_mandatory_review_records: int
    unreviewed_records: int
    proposed_migration_count: int
    requested_review_budget: ReviewBudgetResponse
    actual_review_workload: int
    review_workload_reduction: float | None
    affected_record_recall: None
    model_usage_distribution: dict[str, int]
    routing_reason_distribution: dict[str, int]
    warning_count: int
    error_count: int
    guideline_change_classification: GuidelineChangeValue
    processing_duration_seconds: float
    denominator_convention: str


class ImpactResultResponse(BaseModel):
    model_config = ConfigDict(extra="allow")
    record_id: str
    run_id: str
    analysis_mode: AnalysisModeValue
    previous_guideline_id: str
    previous_guideline_version: str
    updated_guideline_id: str
    updated_guideline_version: str
    guideline_change_type: GuidelineChangeValue
    impact_status: Literal[
        "VERIFIED_AFFECTED", "VERIFIED_UNAFFECTED", "ML_RANKED_UNVERIFIED", "ABSTAINED"
    ]
    previous_label: int | None
    computed_previous_label: int | None
    proposed_updated_label: int | None
    verified_transition: str | None
    effective_method: Literal["EXACT_RULES", "ML_RANKING", "ABSTAIN"]
    review_status: ReviewStatusValue
    review_priority: Literal["MANDATORY", "MODEL_RANKED"] | None
    model_id: str | None
    scenario_id: str | None
    ranking_score: float | None
    score_type: str | None
    calibrated_probability: None
    evidence_summary: dict[str, Any] | None
    reason_codes: list[str]
    abstention_reason: str | None
    review_mandatory: bool
    constraint_status: Literal["NOT_APPLICABLE", "CONDITIONAL", "UNSUPPORTED"]
    input_validity: Literal["VALID", "INVALID"]
    routing_reason: str | None


class ImpactResultsResponse(BaseModel):
    items: list[ImpactResultResponse]
    total: int
    page: int
    page_size: int


class ReviewQueueItemResponse(BaseModel):
    model_config = ConfigDict(extra="allow")
    record_id: str
    review_status: ReviewStatusValue
    review_priority: Literal["MANDATORY", "MODEL_RANKED"] | None
    model_id: str | None
    recommendation: str
    proposed_updated_label: int | None
    reason_codes: list[str]
    executed: bool
    decision_status: ReviewDecisionValue | Literal["PENDING"]


class ReviewQueueResponse(BaseModel):
    items: list[ReviewQueueItemResponse]
    total: int
    page: int
    page_size: int


class ReviewProgressResponse(BaseModel):
    total: int = Field(ge=0)
    pending: int = Field(ge=0)
    completed: int = Field(ge=0)
    approved: int = Field(ge=0)
    deferred: int = Field(ge=0)


class ReviewWriteResponse(BaseModel):
    decision_id: str
    record_id: str
    decision: ReviewDecisionValue
    version: int
    duplicate: bool | None = None
    run_id: str | None = None
    updated_label: int | None = None
    supersedes: str | None = None
    created_at: str | None = None


class ReviewHistoryItemResponse(BaseModel):
    id: str
    record_id: str
    decision: ReviewDecisionValue
    approved_label: int | None
    version: int
    supersedes_id: str | None
    note: str | None
    guideline_id: str
    created_at: str


class ReviewHistoryResponse(BaseModel):
    items: list[ReviewHistoryItemResponse]


class ExportListResponse(BaseModel):
    items: list[ExportType]


class RetryAcceptedResponse(BaseModel):
    run_id: str
    parent_run_id: str
    status: Literal["QUEUED"]
    created_at: str


class CancelResponse(BaseModel):
    run_id: str
    status: Literal["CANCELLED"]


class DatasetDetailResponse(BaseModel):
    id: str
    original_filename: str
    sha256: str
    size_bytes: int
    record_count: int
    validation_status: str
    created_at: str
    available_fields: list[str]
    available_evidence: list[str]
    warnings: list[str]


class DatasetListItemResponse(BaseModel):
    id: str
    original_filename: str
    sha256: str
    size_bytes: int
    record_count: int
    validation_status: str
    created_at: str


class DatasetListResponse(BaseModel):
    items: list[DatasetListItemResponse]
    total: int
    page: int
    page_size: int


class SupportedFieldMappings(BaseModel):
    record_id: str
    text: str


class DatasetSchemaResponse(BaseModel):
    columns: list[str]
    observed_types: dict[str, list[str]]
    missing_counts: dict[str, int]
    available_evidence: list[str]
    text_available: bool
    record_id_available: bool
    supported_field_mappings: SupportedFieldMappings


class DatasetPreviewResponse(BaseModel):
    dataset_id: str
    items: list[dict[str, Any]]
    limit: int
    text_included: bool
    warning: str | None


class CompareRequest(StrictModel):
    previous_guideline_id: str
    updated_guideline_id: str


class Budget(StrictModel):
    type: Literal["percent", "absolute"] = "percent"
    value: float | int = 0.2

    @field_validator("value")
    @classmethod
    def budget_valid(cls, v, info):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
            raise ValueError("budget value must be finite and non-negative")
        if info.data.get("type") == "percent" and v > 1:
            raise ValueError("percentage budget must be between 0 and 1")
        if info.data.get("type") == "absolute" and int(v) != v:
            raise ValueError("absolute budget must be an integer")
        return v


class AnalysisRequest(StrictModel):
    dataset_id: str
    previous_guideline_id: str
    updated_guideline_id: str
    mode: Literal["AUTO", "EXACT", "ML_SETTING_1", "ML_SETTING_2", "REVIEW_ONLY"] = "AUTO"
    review_budget: Budget = Field(default_factory=Budget)
    batch_size: int | None = Field(default=None, ge=1, le=1024)
    analysis_settings: dict[str, Any] = Field(default_factory=dict, max_length=20)


class ReviewRequest(StrictModel):
    record_id: str = Field(min_length=1, max_length=256)
    decision: Literal[
        "APPROVE_PROPOSAL",
        "REJECT_PROPOSAL",
        "CONFIRM_UNCHANGED",
        "ASSIGN_UPDATED_LABEL",
        "DEFER",
        "NEEDS_CONTEXT",
    ]
    updated_label: int | None = Field(default=None, ge=0, le=1)
    note: str | None = Field(default=None, max_length=2000)
    expected_version: int | None = Field(default=None, ge=1)


def error(code, message, status=400, details=None):
    raise HTTPException(
        status_code=status,
        detail={"error_code": code, "message": message, "details": details, "retryable": False},
    )


def _safe_storage_path(base: Path, *parts: str) -> Path:
    if base.resolve() != base.absolute():
        raise ValueError("storage root cannot follow a linked directory")
    base = base.absolute()
    candidate = base.joinpath(*parts)
    if any(Path(part).is_absolute() or ".." in Path(part).parts for part in parts):
        raise ValueError("unsafe storage path")
    resolved_parent = candidate.parent.resolve()
    if (resolved_parent != base and base not in resolved_parent.parents) or candidate.is_symlink():
        raise ValueError("unsafe storage path")
    return candidate


def _read_records(path: Path, fmt: str, mapping: dict[str, str], max_records: int, max_text: int):
    columns = {}
    with path.open("r", encoding="utf-8-sig" if fmt == "csv" else "utf-8",
                   newline="" if fmt == "csv" else None) as stream:
        records = list(iter_records(stream, fmt, mapping, max_records, max_text, columns))
    ids = [row["record_id"] for row in records]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate record identifiers")
    return records, list(columns) if fmt == "csv" else sorted(columns)


def _dataset_metadata(records, columns, mapping):
    score_rows = [record.get("scores") or {} for record in records]
    score_fields = {field for scores in score_rows for field in scores}
    schema_fields = list(columns) + sorted(score_fields.difference(columns))
    targets_by_source = {}
    for target, source in mapping.items():
        targets_by_source.setdefault(source, []).append(target)

    observed_types = {}
    missing_counts = {}
    for column in schema_fields:
        if column in SCORE_FIELDS:
            values = (scores.get(column) for scores in score_rows)
        else:
            targets = sorted(targets_by_source.get(column, (column,)))
            values = (
                next((record[target] for target in targets if record.get(target) is not None), None)
                for record in records
            )
        present_types = [type(value).__name__ for value in values if value is not None]
        observed_types[column] = sorted(set(present_types))
        missing_counts[column] = len(records) - len(present_types)

    return {
        "statistics_version": 1,
        "columns": columns,
        "observed_types": observed_types,
        "missing_counts": missing_counts,
        "available_evidence": sorted(
            field for field in score_fields if missing_counts[field] == 0
        ),
        "text_available": all(isinstance(record.get("text"), str) for record in records),
        "record_id_available": True,
    }


def _write_atomic(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp-" + uuid.uuid4().hex)
    try:
        with temp.open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def _export_media_type(export_type: str) -> str:
    if export_type.endswith(".csv"):
        return "text/csv; charset=utf-8"
    if export_type.endswith(".json"):
        return "application/json"
    return "application/x-ndjson"


def create_app(storage_dir: str | Path | None = None, *, config: dict | None = None) -> FastAPI:
    cfg = {
        "max_upload_bytes": 25 * 1024 * 1024,
        "max_records": 50000,
        "max_text_characters": 10000,
        "max_page_size": 100,
        "max_preview_size": 50,
        "max_queued_jobs": 8,
        "allowed_origins": ["http://localhost:5173", "http://127.0.0.1:5173"],
    }
    cfg.update(load_api_config())
    cfg.update(config or {})
    cfg.setdefault("streaming_enabled", False)
    cfg.setdefault("streaming_experimental_limits", False)
    cfg.setdefault("streaming_batch_size", 256)
    cfg.setdefault("streaming_max_record_characters", DEFAULT_RECORD_CHARACTERS)
    for key in ("streaming_enabled", "streaming_experimental_limits"):
        if type(cfg[key]) is not bool:
            raise ValueError(f"{key} must be boolean")
    for key, maximum in (("streaming_batch_size", 2048),
                         ("streaming_max_record_characters", DEFAULT_RECORD_CHARACTERS)):
        if type(cfg[key]) is not int or not 1 <= cfg[key] <= maximum:
            raise ValueError(f"{key} must be within 1..{maximum}")
    if cfg["streaming_enabled"] and (cfg["max_records"] > 50_000 or cfg["max_upload_bytes"] > 25 * 1024**2):
        if not cfg["streaming_experimental_limits"] or not (
            storage_dir is not None or os.environ.get("TRUTHLENS_API_STORAGE")
        ):
            raise ValueError("raising streaming limits requires experimental opt-in and dedicated storage")
    if not 1 <= cfg.get("max_active_analysis_jobs", 1) <= 4:
        raise ValueError("max_active_analysis_jobs must be within 1..4")
    for key in ("dataset_delete_retention_days", "run_delete_retention_days"):
        if type(cfg.get(key, 0)) is not int or not 0 <= cfg.get(key, 0) <= 36500:
            raise ValueError(f"{key} must be an integer within 0..36500")
    storage = Path(
        storage_dir or os.environ.get("TRUTHLENS_API_STORAGE") or data_directory() / "api_storage"
    ).resolve()
    storage.mkdir(parents=True, exist_ok=True)
    db = Database(storage / "truthlens.db")
    executor = ThreadPoolExecutor(
        max_workers=cfg.get("max_active_analysis_jobs", 1), thread_name_prefix="truthlens-analysis"
    )
    futures: dict[str, Any] = {}
    durable = cfg.get("durable_jobs", False)
    if type(durable) is not bool or type(cfg.get("workers_enabled", True)) is not bool:
        raise ValueError("durable job and worker flags must be boolean")
    lease_seconds = cfg.get("job_lease_seconds", 15)
    checkpoint_records = cfg.get("checkpoint_records", 4096)
    if type(lease_seconds) is not int or not 3 <= lease_seconds <= 300:
        raise ValueError("job lease must be 3..300 seconds")
    if type(checkpoint_records) is not int or not 1 <= checkpoint_records <= 100_000:
        raise ValueError("checkpoint rows must be 1..100000")
    output_limit = cfg.get("job_output_bytes", 0)
    scratch_limit = cfg.get("export_scratch_bytes", 0)
    scratch_dir = storage / "export-scratch"
    export_slots = BoundedSemaphore(1)
    original_slots = BoundedSemaphore(1)

    def admit_output(active):
        reserved = (active + 1) * output_limit + scratch_limit
        if (tree_bytes(storage) + reserved > cfg["workspace_storage_bytes"]
                or shutil.disk_usage(storage).free <= reserved):
            raise StorageLimit("workspace has insufficient space for reserved output")

    jobs = JobQueue(
        db, duration=lease_seconds, concurrency=cfg.get("max_active_analysis_jobs", 1),
        maximum=cfg["max_queued_jobs"], admit=admit_output if output_limit else None,
    ) if durable else None

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if scratch_limit:
            scratch_dir.mkdir(mode=0o700, exist_ok=True)
            private_path(scratch_dir, file=False)
        db.initialize(durable=durable)
        db.execute("""
            CREATE TABLE IF NOT EXISTS run_quarantine (
                run_id TEXT PRIMARY KEY REFERENCES analysis_runs(id), detected_at TEXT NOT NULL
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS resource_deletions (
                kind TEXT NOT NULL, resource_id TEXT NOT NULL, actor TEXT NOT NULL,
                deleted_at TEXT NOT NULL, request_key TEXT UNIQUE, cleaned_at TEXT,
                PRIMARY KEY (kind, resource_id)
            )
        """)
        db.execute("""
            CREATE TRIGGER IF NOT EXISTS deny_retired_analysis_request BEFORE INSERT ON analysis_runs
            WHEN EXISTS (SELECT 1 FROM resource_deletions WHERE request_key=NEW.idempotency_key)
            BEGIN SELECT RAISE(ABORT, 'analysis request already retired'); END
        """)
        for row in db.all("SELECT kind,resource_id FROM resource_deletions WHERE cleaned_at IS NULL"):
            await run_in_threadpool(clean_deleted, row["kind"], row["resource_id"])
        dispatcher = None
        if jobs:
            db.execute(
                "UPDATE analysis_runs SET status='INTERRUPTED',error_json=? WHERE "
                "status IN ('QUEUED','VALIDATING','RUNNING') AND id NOT IN (SELECT run_id FROM analysis_jobs)",
                (canonical({"error_code": "PROCESS_RESTARTED", "message": "Legacy run interrupted"}),),
            )
            if cfg.get("workers_enabled", True):
                dispatcher = start_dispatcher(
                    jobs, executor, worker, reconcile_staging,
                    lambda exc: logger.error("job dispatcher diagnostic_type=%s", type(exc).__name__),
                )
        else:
            has_jobs = db.one("SELECT 1 FROM sqlite_master WHERE name='analysis_jobs' AND type='table'")
            if has_jobs and db.one(
                "SELECT 1 FROM analysis_runs a JOIN analysis_jobs j ON a.id=j.run_id "
                "WHERE a.status IN ('QUEUED','VALIDATING','RUNNING') LIMIT 1"
            ):
                raise RuntimeError("start this storage in durable mode while leased work is pending")
            interrupted = db.all(
                "SELECT id FROM analysis_runs WHERE status IN ('QUEUED','VALIDATING','RUNNING')"
            )
            db.execute(
                "UPDATE analysis_runs SET status='INTERRUPTED', error_json=? WHERE status IN ('QUEUED','VALIDATING','RUNNING')",
                (canonical({"error_code": "PROCESS_RESTARTED", "message": "Run interrupted by API restart"}),),
            )
            for job in interrupted:
                shutil.rmtree(run_path(".es2-" + job["id"], ""), ignore_errors=True)
        app.state.ready = True
        try:
            yield
        finally:
            if dispatcher is not None:
                stop, thread = dispatcher
                stop.set()
                await run_in_threadpool(thread.join, 5)
            executor.shutdown(wait=False, cancel_futures=True)
            app.state.ready = False

    app = FastAPI(
        title="DataPrecept API",
        version=API_VERSION,
        description="Dataset governance and policy impact analysis API.",
        lifespan=lifespan,
    )
    app.state.db, app.state.storage, app.state.config, app.state.futures = db, storage, cfg, futures
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg["allowed_origins"],
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Content-Type", "Idempotency-Key", "X-Request-ID"],
    )

    @app.middleware("http")
    async def local_boundary(request: Request, call_next):
        supplied = request.headers.get("x-request-id", "")
        request_id = supplied if re.fullmatch(r"[A-Za-z0-9._-]{1,64}", supplied) else uuid.uuid4().hex
        request.state.request_id = request_id
        host = request.headers.get("host", "").split(":", 1)[0].lower()
        if host not in ALLOWED_HOSTS:
            return Response(
                canonical(
                    {
                        "error_code": "HOST_NOT_ALLOWED",
                        "message": "Only local host headers are accepted",
                        "request_id": request_id,
                        "details": None,
                        "retryable": False,
                    }
                ),
                status_code=400,
                media_type="application/json",
            )
        origin = request.headers.get("origin")
        if (
            request.method not in {"GET", "HEAD", "OPTIONS"}
            and origin
            and origin not in cfg["allowed_origins"]
        ):
            return Response(
                canonical(
                    {
                        "error_code": "ORIGIN_NOT_ALLOWED",
                        "message": "Cross-origin state changes are not permitted",
                        "request_id": request_id,
                        "details": None,
                        "retryable": False,
                    }
                ),
                status_code=403,
                media_type="application/json",
            )
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception as exc:
            logger.error(
                "request failed request_id=%s route=%s diagnostic_type=%s",
                request_id,
                getattr(request.scope.get("route"), "path", "<unmatched>"),
                type(exc).__name__,
            )
            response = Response(
                canonical(
                    {
                        "error_code": "INTERNAL_ERROR",
                        "message": "Unexpected server error",
                        "request_id": request_id,
                        "details": None,
                        "retryable": False,
                    }
                ),
                status_code=500,
                media_type="application/json",
            )
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        logger.info(
            "request_id=%s method=%s route=%s status=%s duration_ms=%.2f",
            request_id,
            request.method,
            getattr(request.scope.get("route"), "path", "<unmatched>"),
            response.status_code,
            (time.perf_counter() - started) * 1000,
        )
        return response

    @app.exception_handler(HTTPException)
    async def http_error_handler(request: Request, exc: HTTPException):
        detail = (
            exc.detail
            if isinstance(exc.detail, dict)
            else {
                "error_code": "HTTP_ERROR",
                "message": str(exc.detail),
                "details": None,
                "retryable": False,
            }
        )
        detail["request_id"] = getattr(request.state, "request_id", None)
        return Response(
            canonical(detail), status_code=exc.status_code, media_type="application/json"
        )

    @app.exception_handler(Exception)
    async def generic_error_handler(request: Request, exc: Exception):
        logger.error(
            "unhandled request failure route=%s diagnostic_type=%s",
            getattr(request.scope.get("route"), "path", "<unmatched>"),
            type(exc).__name__,
        )
        return Response(
            canonical(
                {
                    "error_code": "INTERNAL_ERROR",
                    "message": "Unexpected server error",
                    "request_id": getattr(request.state, "request_id", None),
                    "details": None,
                    "retryable": False,
                }
            ),
            status_code=500,
            media_type="application/json",
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError):
        details = [
            {"field": ".".join(str(x) for x in e.get("loc", ())), "type": e.get("type")}
            for e in exc.errors()
        ]
        return Response(
            canonical(
                {
                    "error_code": "REQUEST_VALIDATION_FAILED",
                    "message": "Request did not match the API schema",
                    "request_id": getattr(request.state, "request_id", None),
                    "details": details,
                    "retryable": False,
                }
            ),
            status_code=422,
            media_type="application/json",
        )

    def resource(table, ident):
        if table not in {"analysis_runs", "datasets", "guidelines"}:
            raise ValueError("unknown resource table")
        row = db.one(f"SELECT * FROM {table} WHERE id=?", (ident,))
        if row is None:
            error("RESOURCE_NOT_FOUND", f"{table[:-1].capitalize()} was not found", 404)
        if table == "analysis_runs" and db.one("SELECT 1 FROM run_quarantine WHERE run_id=?", (ident,)):
            error("ARTIFACT_QUARANTINED", "Analysis is isolated pending storage integrity review", 409)
        return row

    def quarantine(run_id):
        db.execute("INSERT OR IGNORE INTO run_quarantine SELECT id,? FROM analysis_runs WHERE id=?",
                   (utcnow(), run_id))
        logger.error("analysis integrity alert run_id=%s", run_id)

    def clean_deleted(kind, ident):
        if db.one("SELECT 1 FROM resource_deletions WHERE kind=? AND resource_id=? AND cleaned_at IS NOT NULL",
                  (kind, ident)):
            return True
        folder = None
        try:
            folder = _safe_storage_path(storage / kind, str(uuid.UUID(ident)))
            shutil.rmtree(folder)
        except FileNotFoundError:
            if folder is not None and folder.exists():
                return False
        except (OSError, ValueError):
            logger.warning("deletion cleanup pending kind=%s resource_id=%s", kind, ident)
            return False
        db.execute("UPDATE resource_deletions SET cleaned_at=? WHERE kind=? AND resource_id=?",
                   (utcnow(), kind, ident))
        return True

    def removal_response(kind, ident):
        return Response(status_code=204) if clean_deleted(kind, ident) else JSONResponse(
            {"cleanup_pending": True}, status_code=202,
        )

    def retain_until(row, timestamp, setting):
        since = datetime.fromisoformat(row[timestamp] or row["created_at"])
        if datetime.now(timezone.utc) < since + timedelta(days=cfg.get(setting, 0)):
            error("RETENTION_ACTIVE", "The workspace retention period has not ended", 409)

    def record_deletion(conn, request, kind, ident, key=None):
        conn.execute("INSERT INTO resource_deletions VALUES (?,?,?,?,?,NULL)",
                     (kind, ident, getattr(request.state, "enterprise_actor", "local-operator"), utcnow(), key))

    def guideline(ident):
        row = resource("guidelines", ident)
        return json.loads(row["content_json"]), row

    def run_path(run_id, name):
        return _safe_storage_path(storage / "runs", run_id, name)

    def file_sha(path):
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()

    def use_streaming(mode):
        return cfg["streaming_enabled"] and (
            mode == "EXACT" or cfg.get("streaming_ml_enabled") is True
            and mode in {"ML_SETTING_1", "ML_SETTING_2"}
        )

    def job_identity(ds, old, new, mode, budget):
        engine = _load_api_engine_config()
        manifest = Path(engine["trusted_run_manifest"])
        registry = Path(engine["model_registry_source"])
        source_identity = {
            "dataset": ds["sha256"], "mapping": json.loads(ds["mapping_json"]),
            "mode": mode, "previous": old, "updated": new, "budget": budget,
            "engine_version": ENGINE_VERSION, "engine": engine,
            "registry": [file_sha(p) if p.is_file() else None for p in (manifest, registry)],
            "streaming": {key: cfg[key] for key in ("streaming_enabled", "streaming_batch_size",
                "streaming_max_record_characters", "max_upload_bytes", "max_records", "max_text_characters")},
            "checkpoint_records": checkpoint_records,
            "streaming_ml_enabled": cfg.get("streaming_ml_enabled", False),
            "pipeline": pipeline_version,
        }
        return hashlib.sha256(canonical(source_identity).encode()).hexdigest()

    pipeline_version = None
    if jobs:
        package = Path(__file__).resolve().parents[1]
        paths = (
            "api/dataset_records.py", "api/streaming_exact.py", "api/streaming_ml.py",
            "api/result_index.py", "engine/service.py", "engine/detector.py", "engine/router.py",
            "engine/prioritization.py", "engine/migration.py", "guidelines/evaluator.py",
            "ml/features.py", "ml/models.py", "ml/policy_constraints.py",
        )
        pipeline_version = hashlib.sha256(canonical(
            {name: file_sha(package / name) for name in paths}
        ).encode()).hexdigest()

    def attempt_path(run_id, token):
        return run_path(f".es4-{uuid.UUID(run_id)}-{uuid.UUID(token).hex}", "")

    def reconcile_staging():
        # Attempt names are generated from UUIDs. An expired owner can still
        # be unwinding. Keep all active-run attempts until the run terminates.
        for folder in (storage / "runs").glob(".es4-*"):
            try:
                name = folder.name.removeprefix(".es4-")
                run_id = str(uuid.UUID(name[:36]))
                if folder != attempt_path(run_id, name[37:]):
                    continue
            except ValueError:
                continue
            row = db.one("SELECT status FROM analysis_runs WHERE id=?", (run_id,))
            if row is None or row["status"] in {"COMPLETED", "FAILED", "CANCELLED", "INTERRUPTED"}:
                shutil.rmtree(folder, ignore_errors=True)

    def job_execute(lease, sql, values):
        if lease is None:
            db.execute(sql, values)
        else:
            with jobs.fence(lease) as conn:
                conn.execute(sql, values)

    def update_progress(run_id, status, stage, processed=0, total=None, extra=None, *, lease=None):
        progress = {
            "stage": stage,
            "processed_records": processed,
            "total_records": total,
            "percent": (round(processed / total * 100, 2) if total else None),
        }
        if extra:
            progress.update(extra)
        job_execute(
            lease, "UPDATE analysis_runs SET status=?, progress_json=?, started_at=COALESCE(started_at, ?) WHERE id=?",
            (
                status,
                canonical(progress),
                utcnow() if status in {"VALIDATING", "RUNNING"} else None,
                run_id,
            ),
        )

    def worker(run_id, lease=None):
        row = resource("analysis_runs", run_id)
        staging = None
        published = None
        output_budget = ByteBudget(output_limit) if output_limit else None
        try:
            restored = lease.checkpoint["rows"] if lease is not None and lease.checkpoint else 0
            update_progress(run_id, "VALIDATING", "INPUT_VALIDATION", restored, lease=lease)
            ds = resource("datasets", row["dataset_id"])
            source = _safe_storage_path(storage / "datasets", ds["id"], ds["storage_ref"])
            if not source.is_file() or source.is_symlink():
                raise ValueError("stored dataset is unavailable")
            old, _ = guideline(row["previous_guideline_id"])
            new, _ = guideline(row["updated_guideline_id"])
            budget_config = json.loads(row["budget_json"])
            if lease is not None and job_identity(ds, old, new, row["mode"], budget_config) != lease.fingerprint:
                raise ValueError("job input or configuration changed")
            engine_cfg = _load_api_engine_config()
            streaming = use_streaming(row["mode"])
            if streaming and row["mode"] == "EXACT":
                engine_cfg["batch_size"] = cfg["streaming_batch_size"]
            if "batch_size" in budget_config:
                engine_cfg["batch_size"] = budget_config.pop("batch_size")
            mapping = json.loads(ds["mapping_json"])
            if lease is not None:
                staging = attempt_path(run_id, lease.token)
                staging.mkdir(parents=True, exist_ok=False)
            if streaming:
                total = ds["record_count"]
                if staging is None:
                    staging = run_path(".es2-" + run_id, "")
                    staging.mkdir(parents=True, exist_ok=False)
                resume = None
                if restored:
                    if file_sha(source) != ds["sha256"]:
                        raise ValueError("checkpoint source checksum changed")
                    prior_stage = attempt_path(run_id, lease.checkpoint["token"])
                    resume = (prior_stage if prior_stage.is_dir() else run_path(run_id, ""), lease.checkpoint)
                update_progress(run_id, "RUNNING", "IMPACT_ANALYSIS", restored, total, lease=lease)
                last_update = time.perf_counter()
                last_processed = restored

                def progress(processed):
                    nonlocal last_update, last_processed
                    now = time.perf_counter()
                    if (processed == total and processed != last_processed) or now - last_update >= 0.25:
                        percent = min(99.99, round(processed / total * 100, 2))
                        update_progress(
                            run_id, "RUNNING", "IMPACT_ANALYSIS", processed, total,
                            {"percent": percent}, lease=lease,
                        )
                        last_update, last_processed = now, processed

                engine_cfg["checkpoint_records"] = checkpoint_records

                def save_checkpoint(state):
                    jobs.checkpoint(lease, state)

                with open_records(source, mapping, cfg, expected_sha=ds["sha256"]) as (records, _):
                    options = dict(
                        stage=staging, dataset=ds, previous=old, updated=new,
                        budget=budget_config, config=engine_cfg, run_id=run_id, progress=progress,
                        output_budget=output_budget,
                    )
                    if row["mode"] == "EXACT":
                        audit, counts, manifest_files = write_exact(
                            records, **options, resume=resume,
                            checkpoint=save_checkpoint if lease is not None else None,
                        )
                    else:
                        audit, counts, manifest_files = write_ranked(records, **options, mode=row["mode"])
                output_dir = staging
                summary_started = audit["api_execution_seconds"]
                output_map = {"engine_audit.json": [audit]}
            else:
                if file_sha(source) != ds["sha256"]:
                    raise ValueError("stored dataset checksum mismatch")
                records, _ = _read_records(
                    source, source.suffix.lstrip("."), mapping, cfg["max_records"],
                    cfg["max_text_characters"],
                )
                total = len(records)
                update_progress(run_id, "RUNNING", "IMPACT_ANALYSIS", 0, total, lease=lease)
                started = time.perf_counter()
                result = run_analysis(
                    records, dataset_id=ds["id"], previous=old, updated=new, mode=row["mode"],
                    review_budget=budget_config, config=engine_cfg, input_checksum=ds["sha256"],
                )
                audit = result["audit"]
                audit["api_execution_seconds"] = time.perf_counter() - started
                counts = ResultCounts()
                for output_row in result["results"]:
                    output_row["run_id"] = run_id
                    counts.add(output_row)
                summary_started = time.perf_counter() - started
                output_dir = staging if staging is not None else run_path(run_id, "")
                output_map = {
                    "impact_results.jsonl": result["results"],
                    "review_queue.jsonl": result["review_queue"],
                    "migration_proposals.jsonl": result["migration_proposals"],
                    "unresolved_records.jsonl": result["unresolved_records"],
                    "engine_audit.json": [audit],
                }
                manifest_files = {}
            update_progress(run_id, "RUNNING", "OUTPUT_VERIFICATION", total, total, {"percent": None}, lease=lease)
            summary = _summary(audit, counts, total, json.loads(row["budget_json"]), summary_started)
            for name, values in output_map.items():
                data = "".join(canonical(x) + "\n" for x in values).encode("utf-8")
                if output_budget is not None:
                    output_budget.use(len(data))
                _write_atomic(output_dir / name, data)
                manifest_files[name] = {
                    "sha256": hashlib.sha256(data).hexdigest(),
                    "size_bytes": len(data),
                }
            if streaming:
                manifest_files[CATALOG] = build_index(
                    output_dir, manifest_files, result_count=total, budget=output_budget,
                )
            summary_data = (canonical(summary) + "\n").encode()
            manifest = {
                "run_id": run_id,
                "engine_run_id": audit["run_id"],
                "files": manifest_files,
                "summary_sha256": hashlib.sha256(summary_data).hexdigest(),
                "source_dataset_sha256": ds["sha256"],
            }
            manifest_data = (canonical(manifest) + "\n").encode()
            if output_budget is not None:
                output_budget.use(len(summary_data) + len(manifest_data))
            _write_atomic(output_dir / "run_summary.json", summary_data)
            _write_atomic(output_dir / "run_manifest.json", manifest_data)
            now = utcnow()
            transaction_context = jobs.fence(lease) if lease is not None else db.transaction()
            with transaction_context as transaction:
                if staging is not None:
                    final_dir = run_path(run_id, "")
                    if lease is not None and final_dir.exists():
                        # An interrupted promotion never committed artifact rows.
                        if transaction.execute(
                            "SELECT 1 FROM analysis_artifacts WHERE run_id=?", (run_id,)
                        ).fetchone():
                            raise ValueError("cannot replace a registered result directory")
                        shutil.rmtree(final_dir)
                    staging.rename(final_dir)
                    published = final_dir
                    staging = None
                for name, info in manifest_files.items():
                    transaction.execute(
                        "INSERT INTO analysis_artifacts VALUES (?,?,?,?,?,?,?)",
                        (
                            str(uuid.uuid4()),
                            run_id,
                            name[:-6],
                            name,
                            info["sha256"],
                            info["size_bytes"],
                            now,
                        ),
                    )
                transaction.execute(
                    "INSERT INTO analysis_artifacts VALUES (?,?,?,?,?,?,?)",
                    (
                        str(uuid.uuid4()),
                        run_id,
                        "run_manifest",
                        "run_manifest.json",
                        hashlib.sha256(manifest_data).hexdigest(),
                        len(manifest_data),
                        now,
                    ),
                )
                transaction.execute(
                    "UPDATE analysis_runs SET status='COMPLETED', summary_json=?, progress_json=?, completed_at=? WHERE id=?",
                    (
                        canonical(summary),
                        canonical(
                            {
                                "stage": "COMPLETED",
                                "processed_records": total,
                                "total_records": total,
                                "percent": 100.0,
                            }
                        ),
                        now,
                        run_id,
                    ),
                )
        except LeaseLost:
            # The next attempt can copy the committed prefix from this stage.
            return
        except Exception as exc:
            try:
                transaction_context = jobs.fence(lease) if lease is not None else db.transaction()
                with transaction_context as transaction:
                    for folder in (staging, published):
                        if folder is not None:
                            shutil.rmtree(folder, ignore_errors=True)
                    logger.error("analysis failed run_id=%s diagnostic_type=%s", run_id, type(exc).__name__)
                    transaction.execute(
                        "UPDATE analysis_runs SET status='FAILED', completed_at=?, error_json=? WHERE id=?",
                        (utcnow(), canonical({
                            "error_code": "ANALYSIS_FAILED",
                            "message": "Analysis failed; inspect local server logs for diagnostic details",
                        }), run_id),
                    )
            except LeaseLost:
                return

    def enqueue(run_id, sql, values, *, identity=None):
        if jobs is not None:
            try:
                jobs.append(sql, values, run_id, identity)
            except QueueFull:
                error("CAPACITY_EXCEEDED", "Configured analysis queue is full", 429)
            except StorageLimit:
                error("STORAGE_CAPACITY_EXCEEDED", "Insufficient reserved space for analysis", 429)
            return
        db.execute(sql, values)
        try:
            future = executor.submit(worker, run_id)
        except Exception:
            db.execute("DELETE FROM analysis_runs WHERE id=?", (run_id,))
            raise
        for key in [key for key, value in futures.items() if value.done()]:
            futures.pop(key, None)
        futures[run_id] = future

    @app.get("/api/v1/health", response_model=HealthResponse)
    def health():
        return {"status": "ok", "api_version": API_VERSION, "engine_version": ENGINE_VERSION}

    @app.get("/api/v1/readiness", response_model=ReadinessResponse)
    def readiness():
        db_ok = storage.exists() and db.path.parent.exists()
        try:
            engine_ok = bool(_load_api_engine_config())
        except (OSError, ValueError, json.JSONDecodeError):
            engine_ok = False
        try:
            registry = ModelRegistry()
            models_ok = (
                sum(
                    x["operational_eligibility"] == "ELIGIBLE"
                    for x in registry.model_entries.values()
                )
                > 0
            )
            unavailable = [
                x["model_id"]
                for x in registry.model_entries.values()
                if x["operational_eligibility"] != "ELIGIBLE"
            ]
        except Exception:
            models_ok, unavailable = False, ["REGISTRY_UNAVAILABLE"]
        status = (
            "READY"
            if db_ok and engine_ok and models_ok
            else "DEGRADED"
            if db_ok and engine_ok
            else "NOT_READY"
        )
        return {
            "status": status,
            "database_ready": db_ok,
            "storage_ready": storage.is_dir(),
            "engine_ready": engine_ok,
            "model_registry_ready": models_ok,
            "unavailable_models": unavailable,
        }

    @app.get("/api/v1/capabilities", response_model=CapabilitiesResponse)
    def capabilities():
        registry = ModelRegistry()
        base_capabilities = get_capabilities()
        return {
            **base_capabilities,
            "analysis_modes": sorted(SUPPORTED_MODES),
            "rule_types": ["numerical_threshold", "logical_conjunction", "logical_disjunction"],
            "guideline_changes": [
                "UNCHANGED",
                "THRESHOLD_EXPANSION",
                "THRESHOLD_CONTRACTION",
                "LOGICAL_EXPANSION",
                "LOGICAL_CONTRACTION",
                "COMPLEX_CHANGE",
                "UNSUPPORTED_CHANGE",
            ],
            "available_ml_scenarios": sorted(
                {
                    e["scenario_id"]
                    for e in registry.model_entries.values()
                    if e["operational_eligibility"] == "ELIGIBLE"
                }
            ),
            "unavailable_models": [
                {"model_id": e["model_id"], "status": e["operational_eligibility"]}
                for e in registry.model_entries.values()
                if e["operational_eligibility"] != "ELIGIBLE"
            ],
            "dataset_formats": ["csv", "jsonl"],
            "upload_limits": {
                k: cfg[k] for k in ("max_upload_bytes", "max_records", "max_text_characters")
            },
            "score_interpretation": "Uncalibrated scenario-specific ranking scores; not probabilities",
            "semantic_migration": "UNVALIDATED",
            "automatic_relabelling": "DISABLED",
        }

    @app.post("/api/v1/datasets", status_code=201, response_model=DatasetUploadResponse)
    async def upload_dataset(
        file: UploadFile = File(...), field_mapping: str | None = Form(default=None)
    ):
        original = Path(file.filename or "upload").name
        suffix = Path(original).suffix.lower()
        if suffix not in {".csv", ".jsonl"}:
            error("UNSUPPORTED_MEDIA_TYPE", "Only CSV and JSONL datasets are accepted", 415)
        folder = None
        created_folder = False
        registered = False
        try:
            mapping = json.loads(field_mapping) if field_mapping else {}
            if not isinstance(mapping, dict) or any(
                not isinstance(k, str) or not isinstance(v, str) for k, v in mapping.items()
            ):
                raise ValueError(
                    "field_mapping must be a JSON object of canonical field to source column"
                )
            dataset_id = str(uuid.uuid4())
            folder = _safe_storage_path(storage / "datasets", dataset_id)
            source_name = f"source-{dataset_id}" + suffix
            source = folder / source_name
            if cfg["streaming_enabled"]:
                folder.mkdir(parents=True, exist_ok=False)
                created_folder = True
                try:
                    size, sha, count, metadata = await run_in_threadpool(
                        stage_upload, file.file, source, mapping, cfg
                    )
                    if not size:
                        error("EMPTY_UPLOAD", "Dataset upload is empty", 422)
                except UploadTooLarge as exc:
                    error("UPLOAD_TOO_LARGE", str(exc), 413)
                except OverflowError as exc:
                    error("RECORD_LIMIT_EXCEEDED", str(exc), 413)
                except (UnicodeError, csv.Error, ValueError) as exc:
                    error("DATASET_VALIDATION_FAILED", str(exc), 422)
            else:
                raw = bytearray()
                while part := await file.read(65536):
                    if len(raw) + len(part) > cfg["max_upload_bytes"]:
                        error("UPLOAD_TOO_LARGE", "Upload exceeds configured size limit", 413)
                    raw.extend(part)
                if not raw:
                    error("EMPTY_UPLOAD", "Dataset upload is empty", 422)
                try:
                    raw.decode("utf-8-sig")
                    folder.mkdir(parents=True, exist_ok=False)
                    created_folder = True
                    _write_atomic(source, bytes(raw))
                    records, columns = _read_records(
                        source, suffix[1:], mapping, cfg["max_records"], cfg["max_text_characters"]
                    )
                except OverflowError as exc:
                    error("RECORD_LIMIT_EXCEEDED", str(exc), 413)
                except (UnicodeError, csv.Error, ValueError) as exc:
                    error("DATASET_VALIDATION_FAILED", str(exc), 422)
                size, sha, count = len(raw), hashlib.sha256(raw).hexdigest(), len(records)
                metadata = _dataset_metadata(records, columns, mapping)
            columns = metadata["columns"]
            now = utcnow()
            db.execute(
                "INSERT INTO datasets VALUES (?,?,?,?,?,?,?,?,?,?)",
                (dataset_id, source_name, original[:255], sha, size, count, "VALID",
                 canonical(metadata), canonical(mapping), now),
            )
            registered = True
            return {
                "dataset_id": dataset_id,
                "original_filename": original[:255],
                "created_at": now,
                "size_bytes": size,
                "record_count": count,
                "sha256": sha,
                "validation_status": "VALID",
                "available_fields": columns,
                "available_evidence": metadata["available_evidence"],
                "warnings": [],
            }
        finally:
            if created_folder and not registered:
                shutil.rmtree(folder, ignore_errors=True)
            await file.close()

    @app.get("/api/v1/datasets", response_model=DatasetListResponse)
    def list_datasets(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
                      q: str = Query("", max_length=255), validation: Literal["", "valid", "other"] = ""):
        if page_size > cfg["max_page_size"]:
            error("PAGE_SIZE_LIMIT", "Requested page size exceeds the configured maximum", 422)
        filters = (q.strip(), validation, validation)
        predicate = (" WHERE instr(lower(original_filename), lower(?)) > 0"
                     " AND (?!='valid' OR validation_status='VALID')"
                     " AND (?!='other' OR validation_status!='VALID')")
        with db.transaction() as conn:
            conn.execute("BEGIN")
            rows = [dict(row) for row in conn.execute(
                "SELECT id,original_filename,sha256,size_bytes,record_count,validation_status,created_at FROM datasets"
                + predicate + " ORDER BY created_at DESC,id LIMIT ? OFFSET ?",
                (*filters, page_size, page_size * (page - 1)),
            )]
            total = conn.execute("SELECT COUNT(*) FROM datasets" + predicate, filters).fetchone()[0]
        return {"items": rows, "total": total, "page": page, "page_size": page_size}

    @app.get("/api/v1/datasets/{dataset_id}", response_model=DatasetDetailResponse)
    def get_dataset(dataset_id: str):
        row = resource("datasets", dataset_id)
        meta = json.loads(row["schema_json"])
        return {
            k: row[k]
            for k in (
                "id",
                "original_filename",
                "sha256",
                "size_bytes",
                "record_count",
                "validation_status",
                "created_at",
            )
        } | {
            "available_fields": meta["columns"],
            "available_evidence": meta["available_evidence"],
            "warnings": [],
        }

    @app.get("/api/v1/datasets/{dataset_id}/schema", response_model=DatasetSchemaResponse)
    def dataset_schema(dataset_id: str):
        row = resource("datasets", dataset_id)
        metadata = json.loads(row["schema_json"])
        if "statistics_version" not in metadata:
            # Recompute older statistics from the original bytes without rewriting user data.
            source = _safe_storage_path(storage / "datasets", dataset_id, row["storage_ref"])
            mapping = json.loads(row["mapping_json"])
            records, columns = _read_records(
                source, source.suffix.lstrip("."), mapping, cfg["max_records"], cfg["max_text_characters"]
            )
            metadata = _dataset_metadata(records, columns, mapping)
        columns = metadata["columns"]
        return metadata | {
            "columns": columns + sorted(metadata["observed_types"].keys() - set(columns)),
            "supported_field_mappings": {
                "record_id": "explicit source column mapping permitted",
                "text": "explicit source column mapping permitted",
            }
        }

    @app.get("/api/v1/datasets/{dataset_id}/preview", response_model=DatasetPreviewResponse)
    def dataset_preview(
        dataset_id: str, limit: int = Query(10, ge=1, le=50), include_text: bool = False
    ):
        if limit > cfg["max_preview_size"]:
            error("PREVIEW_SIZE_LIMIT", "Requested preview exceeds the configured maximum", 422)
        row = resource("datasets", dataset_id)
        source = _safe_storage_path(storage / "datasets", dataset_id, row["storage_ref"])
        mapping = json.loads(row["mapping_json"])
        if cfg["streaming_enabled"]:
            with open_records(source, mapping, cfg) as (records, _):
                preview = list(islice(records, limit))
        else:
            rows, _ = _read_records(
                source, source.suffix.lstrip("."), mapping, cfg["max_records"],
                cfg["max_text_characters"],
            )
            preview = rows[:limit]
        if not include_text:
            for item in preview:
                item.pop("text", None)
        return {
            "dataset_id": dataset_id,
            "items": preview,
            "limit": limit,
            "text_included": include_text,
            "warning": "Source comments may contain offensive or sensitive material."
            if include_text
            else None,
        }

    @app.delete("/api/v1/datasets/{dataset_id}", status_code=204)
    def delete_dataset(dataset_id: str, request: Request):
        with db.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM datasets WHERE id=?", (dataset_id,)).fetchone()
            if row:
                retain_until(row, "created_at", "dataset_delete_retention_days")
                if conn.execute("SELECT 1 FROM analysis_runs WHERE dataset_id=? AND status IN "
                                "('QUEUED','VALIDATING','RUNNING')", (dataset_id,)).fetchone():
                    error("ACTIVE_ANALYSIS_CONFLICT", "Dataset is used by an active analysis", 409)
                if conn.execute("SELECT 1 FROM analysis_runs WHERE dataset_id=?", (dataset_id,)).fetchone():
                    error("ANALYSIS_HISTORY_EXISTS", "Remove eligible analyses before deleting this dataset", 409)
                record_deletion(conn, request, "datasets", dataset_id)
                conn.execute("DELETE FROM datasets WHERE id=?", (dataset_id,))
            elif not conn.execute("SELECT 1 FROM resource_deletions WHERE kind='datasets' AND resource_id=?",
                                  (dataset_id,)).fetchone():
                error("RESOURCE_NOT_FOUND", "Dataset was not found", 404)
        return removal_response("datasets", dataset_id)

    @app.get("/api/v1/policy-presets", response_model=PolicyPresetList)
    def list_policy_presets():
        creation = db.one("SELECT applied_at FROM schema_migrations WHERE version=1")
        instance_id = canonical_sha256([os.path.normcase(str(db.path)), creation["applied_at"]])
        registry = ModelRegistry()
        rows = db.all("SELECT id, content_json FROM guidelines ORDER BY created_at, id")
        trusted = os.environ.get("TRUTHLENS_TRUST_MODEL_ARTIFACTS") == "1"
        return PolicyPresetList(
            instance_id=instance_id,
            items=[resolve_preset(key, registry, rows, trusted)[0] for key in PRESETS],
        )

    @app.post("/api/v1/policy-presets/{preset_id}/activate", response_model=PolicyPreset)
    def activate_policy_preset(preset_id: str, body: PresetActivation):
        if preset_id not in PRESETS:
            error("RESOURCE_NOT_FOUND", "Policy preset was not found", 404)
        registry = ModelRegistry()
        trusted = os.environ.get("TRUTHLENS_TRUST_MODEL_ARTIFACTS") == "1"
        select_sql = "SELECT id, content_json FROM guidelines ORDER BY created_at, id"
        with db.transaction() as transaction:
            transaction.execute("BEGIN IMMEDIATE")
            rows = [dict(row) for row in transaction.execute(select_sql)]
            preset, missing = resolve_preset(preset_id, registry, rows, trusted)
            if preset.status == "CONFLICT":
                error(
                    "POLICY_PRESET_CONFLICT",
                    "An existing immutable version has a different rule. Inspect it in Guidelines.",
                    409,
                )
            for definition in missing:
                transaction.execute(
                    "INSERT INTO guidelines VALUES (?,?,?,?,?)",
                    (
                        definition["guideline_id"], definition["version"], canonical(definition),
                        canonical_sha256(definition), utcnow(),
                    ),
                )
            rows = [dict(row) for row in transaction.execute(select_sql)]
            return resolve_preset(preset_id, registry, rows, trusted)[0]

    @app.post("/api/v1/guidelines", status_code=201, response_model=GuidelineRegistrationResponse)
    def register_guideline(body: GuidelineRequest):
        guideline_payload = body.guideline
        try:
            validate_guideline(guideline_payload)
        except (ValueError, TypeError) as exc:
            error("INVALID_GUIDELINE", str(exc), 422)
        guideline_id = guideline_payload["guideline_id"]
        version = guideline_payload["version"]
        content = canonical(guideline_payload)
        digest = canonical_sha256(guideline_payload)
        prior = db.one("SELECT * FROM guidelines WHERE id=? AND version=?", (guideline_id, version))
        if prior:
            if prior["sha256"] != digest:
                error("GUIDELINE_IMMUTABLE", "Registered guideline versions cannot be changed", 409)
            return {
                "guideline_id": guideline_id,
                "version": version,
                "sha256": digest,
                "created_at": prior["created_at"],
                "duplicate": True,
            }
        prior_id = db.one("SELECT * FROM guidelines WHERE id=?", (guideline_id,))
        if prior_id:
            error(
                "GUIDELINE_VERSION_CONFLICT",
                "Each immutable guideline version requires its own guideline_id in this API",
                409,
            )
        now = utcnow()
        db.execute(
            "INSERT INTO guidelines VALUES (?,?,?,?,?)",
            (guideline_id, version, content, digest, now),
        )
        return {
            "guideline_id": guideline_id,
            "version": version,
            "sha256": digest,
            "created_at": now,
            "duplicate": False,
        }

    @app.get("/api/v1/guidelines", response_model=GuidelineListResponse)
    def list_guidelines():
        rows = db.all(
            "SELECT id AS guideline_id,version,sha256,created_at FROM guidelines ORDER BY id,version"
        )
        return {"items": rows}

    @app.get("/api/v1/guidelines/{guideline_id}", response_model=GuidelineDetailResponse)
    def get_guideline(guideline_id: str, version: str | None = None):
        if version:
            row = db.one(
                "SELECT * FROM guidelines WHERE id=? AND version=?", (guideline_id, version)
            )
        else:
            row = db.one(
                "SELECT * FROM guidelines WHERE id=? ORDER BY CAST(substr(version,2) AS INTEGER) DESC LIMIT 1",
                (guideline_id,),
            )
        if not row:
            error("RESOURCE_NOT_FOUND", "Guideline was not found", 404)
        return {
            "guideline": json.loads(row["content_json"]),
            "sha256": row["sha256"],
            "created_at": row["created_at"],
        }

    @app.post("/api/v1/guidelines/compare", response_model=GuidelineComparisonResponse)
    def compare_guideline_route(body: CompareRequest):
        old, oldrow = guideline(body.previous_guideline_id)
        new, newrow = guideline(body.updated_guideline_id)
        comparison = compare_guidelines(old, new)
        mode_set = (
            ["EXACT", "AUTO", "REVIEW_ONLY"]
            if comparison["change_type"] not in {"UNSUPPORTED_CHANGE", "COMPLEX_CHANGE"}
            else ["REVIEW_ONLY", "AUTO"]
        )
        registry = ModelRegistry()
        scenario = registry.scenario_for(old, new)
        if scenario and _load_api_engine_config()["trusted_model_artifacts"]:
            for setting in ("SETTING_1", "SETTING_2"):
                entry, _ = registry.compatible(old, new, setting)
                if entry:
                    mode_set.append(f"ML_{setting}")
        rule_fields = set()
        for item in (old, new):
            terms = (
                [item["rule"]]
                if item["rule_type"] == "numerical_threshold"
                else item["rule"].get("rules", [])
            )
            rule_fields.update(term["field"] for term in terms)
        return {
            "previous_guideline_id": oldrow["id"],
            "updated_guideline_id": newrow["id"],
            "previous_checksum": oldrow["sha256"],
            "updated_checksum": newrow["sha256"],
            "comparison": comparison,
            "compatible_analysis_modes": mode_set,
            "previous_rule_signature": canonical_sha256(old),
            "updated_rule_signature": canonical_sha256(new),
            "required_annotation_evidence": sorted(rule_fields),
            "compatible_ml_scenario": scenario,
            "warnings": []
            if scenario
            else ["No exact registered model scenario matches this guideline pair"],
        }

    @app.post(
        "/api/v1/analyses",
        status_code=202,
        response_model=AnalysisAcceptedResponse,
        response_model_exclude_unset=True,
    )
    def create_analysis(
        body: AnalysisRequest,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ):
        if body.analysis_settings:
            error(
                "UNSUPPORTED_ANALYSIS_SETTINGS",
                "No additional analysis settings are currently supported",
                422,
            )
        ds = resource("datasets", body.dataset_id)
        if ds["validation_status"] != "VALID":
            error("DATASET_NOT_READY", "Dataset has not passed validation", 409)
        old, _ = guideline(body.previous_guideline_id)
        new, _ = guideline(body.updated_guideline_id)
        if idempotency_key:
            if db.one("SELECT 1 FROM resource_deletions WHERE request_key=?", (idempotency_key,)):
                error("ANALYSIS_DELETED", "This request previously created a deleted analysis", 409)
            existing = db.one(
                "SELECT * FROM analysis_runs WHERE idempotency_key=?", (idempotency_key,)
            )
            if existing:
                expected_budget = body.review_budget.model_dump()
                if body.batch_size is not None:
                    expected_budget["batch_size"] = body.batch_size
                if (
                    existing["dataset_id"] != body.dataset_id
                    or existing["previous_guideline_id"] != body.previous_guideline_id
                    or existing["updated_guideline_id"] != body.updated_guideline_id
                    or existing["mode"] != body.mode
                    or json.loads(existing["budget_json"]) != expected_budget
                ):
                    error(
                        "IDEMPOTENCY_KEY_CONFLICT",
                        "This idempotency key belongs to a different analysis request",
                        409,
                    )
                return {
                    "run_id": existing["id"],
                    "status": existing["status"],
                    "created_at": existing["created_at"],
                    "idempotent_replay": True,
                }
        try:
            streaming = use_streaming(body.mode)
            engine_cfg = _load_api_engine_config()
            if streaming:
                if body.mode == "EXACT":
                    engine_cfg["batch_size"] = cfg["streaming_batch_size"]
                records = ()
            else:
                records, _ = _read_records(
                    _safe_storage_path(storage / "datasets", ds["id"], ds["storage_ref"]),
                    Path(ds["storage_ref"]).suffix.lstrip("."),
                    json.loads(ds["mapping_json"]), cfg["max_records"], cfg["max_text_characters"],
                )
            if body.batch_size:
                if body.batch_size > engine_cfg["max_batch_size"]:
                    error(
                        "INVALID_BATCH_SIZE", "Requested batch size exceeds the engine limit", 422
                    )
                engine_cfg["batch_size"] = body.batch_size
            from truthlens.engine.schema import validate_request

            validate_request(
                ds["id"], old, new, body.mode, body.review_budget.model_dump(), engine_cfg, records
            )
            # Explicit requests may not silently fall back. Verify compatible model/evidence now.
            if body.mode in {"ML_SETTING_1", "ML_SETTING_2"}:
                setting = body.mode.replace("ML_", "")
                if streaming:
                    metadata = json.loads(ds["schema_json"])
                    text_available = metadata.get("text_available")
                    if text_available is None:
                        source = _safe_storage_path(storage / "datasets", ds["id"], ds["storage_ref"])
                        with open_records(source, json.loads(ds["mapping_json"]), cfg) as (items, _):
                            text_available = all(isinstance(r.get("text"), str) for r in items)
                else:
                    text_available = all(isinstance(r.get("text"), str) for r in records)
                if not text_available:
                    error(
                        "TEXT_REQUIRED", "Explicit ML analysis requires text on every record", 422
                    )
                if not ModelRegistry().compatible(old, new, setting)[0]:
                    error(
                        "MODEL_UNAVAILABLE",
                        "No eligible model is compatible with this guideline pair and setting",
                        422,
                    )
            if body.mode == "EXACT":
                attr = old["target_attribute"]
                def has_score_keys(rows):
                    return all(attr in (record.get("scores") or {}) for record in rows)

                if streaming:
                    metadata = json.loads(ds["schema_json"])
                    fields = metadata.get("streaming_exact_fields")
                    if fields is None:
                        source = _safe_storage_path(storage / "datasets", ds["id"], ds["storage_ref"])
                        with open_records(source, json.loads(ds["mapping_json"]), cfg) as (rows, _):
                            eligible = has_score_keys(rows)
                    else:
                        eligible = attr in fields
                else:
                    eligible = has_score_keys(records)
                if not eligible:
                    error(
                        "SCORES_REQUIRED",
                        "EXACT mode requires the target annotation score for every record",
                        422,
                    )
            if body.mode == "AUTO" and not all(
                "text" in r or old["rule"].get("field") in r.get("scores", {}) for r in records
            ):
                error(
                    "EVIDENCE_INCOMPATIBLE",
                    "Records need text or required annotation evidence",
                    422,
                )
        except HTTPException:
            raise
        except (ValueError, OSError, KeyError, OverflowError, csv.Error) as exc:
            error("ANALYSIS_VALIDATION_FAILED", str(exc), 422)
        queue_count = db.one(
            "SELECT COUNT(*) n FROM analysis_runs WHERE status IN ('QUEUED','VALIDATING','RUNNING')"
        )["n"]
        if queue_count >= cfg["max_queued_jobs"]:
            error("CAPACITY_EXCEEDED", "Configured analysis queue is full", 429)
        run_id, now = str(uuid.uuid4()), utcnow()
        budget = body.review_budget.model_dump()
        if body.batch_size is not None:
            budget["batch_size"] = body.batch_size
        initial = {
            "stage": "QUEUED",
            "processed_records": 0,
            "total_records": ds["record_count"],
            "percent": 0.0,
        }
        try:
            enqueue(
                run_id,
                "INSERT INTO analysis_runs(id,dataset_id,previous_guideline_id,updated_guideline_id,mode,budget_json,status,progress_json,created_at,idempotency_key) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    run_id,
                    body.dataset_id,
                    body.previous_guideline_id,
                    body.updated_guideline_id,
                    body.mode,
                    canonical(budget),
                    "QUEUED",
                    canonical(initial),
                    now,
                    idempotency_key,
                ),
                identity=job_identity(ds, old, new, body.mode, budget) if jobs else None,
            )
        except sqlite3.IntegrityError:
            if not db.one("SELECT 1 FROM datasets WHERE id=?", (body.dataset_id,)):
                error("RESOURCE_NOT_FOUND", "Dataset was not found", 404)
            if idempotency_key and db.one("SELECT 1 FROM resource_deletions WHERE request_key=?", (idempotency_key,)):
                error("ANALYSIS_DELETED", "This request previously created a deleted analysis", 409)
            if idempotency_key and db.one(
                "SELECT 1 FROM analysis_runs WHERE idempotency_key=?", (idempotency_key,)
            ):
                return create_analysis(body, idempotency_key)
            raise
        return {
            "run_id": run_id,
            "status": "QUEUED",
            "created_at": now,
            "dataset_id": body.dataset_id,
            "previous_guideline_id": body.previous_guideline_id,
            "updated_guideline_id": body.updated_guideline_id,
            "requested_mode": body.mode,
        }

    @app.get("/api/v1/analyses", response_model=AnalysisListResponse)
    def list_analyses(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)):
        if page_size > cfg["max_page_size"]:
            error("PAGE_SIZE_LIMIT", "Requested page size exceeds the configured maximum", 422)
        rows = db.all(
            "SELECT a.id,a.status,a.mode,a.dataset_id,a.created_at,a.started_at,a.completed_at,"
            "d.original_filename AS dataset_name FROM analysis_runs a JOIN datasets d ON a.dataset_id=d.id "
            "ORDER BY a.created_at DESC,a.id LIMIT ? OFFSET ?",
            (page_size, page_size * (page - 1)),
        )
        total = db.one("SELECT COUNT(*) AS n FROM analysis_runs")["n"]
        return {"items": rows, "total": total, "page": page, "page_size": page_size}

    @app.get(
        "/api/v1/analyses/{run_id}",
        response_model=AnalysisDetailResponse,
        response_model_exclude_unset=True,
        responses=API_ERROR_RESPONSES,
    )
    def get_analysis(run_id: str, request: Request):
        row = resource("analysis_runs", run_id)
        can_manage = getattr(request.state, "enterprise_role", "admin") in {"admin", "maintainer"}
        return {
            "run_id": row["id"],
            "status": row["status"],
            "requested_mode": row["mode"],
            "dataset_id": row["dataset_id"],
            "previous_guideline_id": row["previous_guideline_id"],
            "updated_guideline_id": row["updated_guideline_id"],
            "created_at": row["created_at"],
            "started_at": row["started_at"],
            "completed_at": row["completed_at"],
            "progress": json.loads(row["progress_json"]),
            "total_records": ds_count(row["dataset_id"]),
            "processed_records": json.loads(row["progress_json"]).get("processed_records", 0),
            "can_cancel": can_manage and (row["status"] == "QUEUED" or bool(
                jobs and row["status"] in {"VALIDATING", "RUNNING"}
            )),
            "can_retry": can_manage and row["status"] in {"FAILED", "INTERRUPTED"},
            "warning_summary": [],
            "error_summary": json.loads(row["error_json"]) if row["error_json"] else None,
        }

    def ds_count(dataset_id):
        dsrow = db.one("SELECT record_count FROM datasets WHERE id=?", (dataset_id,))
        return dsrow["record_count"] if dsrow else None

    @app.delete("/api/v1/analyses/{run_id}", status_code=204, responses=API_ERROR_RESPONSES)
    def delete_analysis(run_id: str, request: Request):
        with db.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            run = conn.execute("SELECT * FROM analysis_runs WHERE id=?", (run_id,)).fetchone()
            if run:
                if run["status"] != "COMPLETED":
                    error("ANALYSIS_NOT_COMPLETED", "Only completed analyses can be deleted here", 409)
                retain_until(run, "completed_at", "run_delete_retention_days")
                if conn.execute("SELECT 1 FROM run_quarantine WHERE run_id=?", (run_id,)).fetchone():
                    error("ARTIFACT_QUARANTINED", "An isolated analysis is retained for integrity review", 409)
                if conn.execute("SELECT 1 FROM review_decisions WHERE run_id=?", (run_id,)).fetchone():
                    error("REVIEW_HISTORY_EXISTS", "This analysis is retained because it contains review decisions", 409)
                if conn.execute("SELECT 1 FROM analysis_runs WHERE parent_run_id=?", (run_id,)).fetchone():
                    error("ANALYSIS_DEPENDENCY_EXISTS", "A retry references this analysis", 409)
                record_deletion(conn, request, "runs", run_id, run["idempotency_key"])
                if conn.execute("SELECT 1 FROM sqlite_master WHERE name='analysis_jobs'").fetchone():
                    conn.execute("DELETE FROM analysis_jobs WHERE run_id=?", (run_id,))
                conn.execute("DELETE FROM analysis_artifacts WHERE run_id=?", (run_id,))
                conn.execute("DELETE FROM analysis_runs WHERE id=?", (run_id,))
            elif not conn.execute("SELECT 1 FROM resource_deletions WHERE kind='runs' AND resource_id=?",
                                  (run_id,)).fetchone():
                error("RESOURCE_NOT_FOUND", "Analysis was not found", 404)
        return removal_response("runs", run_id)

    @app.get("/api/v1/analyses/{run_id}/original-record", responses=API_ERROR_RESPONSES)
    def original_record(run_id: str, record_id: str = Query(..., min_length=1, max_length=256)) -> dict[str, str | None]:
        run = resource("analysis_runs", run_id)
        if run["status"] != "COMPLETED":
            error("ANALYSIS_NOT_COMPLETED", "Source content is available after completion", 409)
        dataset = resource("datasets", run["dataset_id"])
        source = _safe_storage_path(storage / "datasets", dataset["id"], dataset["storage_ref"])
        mapping = json.loads(dataset["mapping_json"])
        if not original_slots.acquire(blocking=False):
            error("WORKSPACE_BUSY", "Another source lookup is in progress. Try again shortly", 429)
        try:
            if file_sha(source) != dataset["sha256"]:
                error("SOURCE_INTEGRITY_FAILURE", "The source file could not be verified", 409)
            # The checksum anchors the already validated upload. For CSV, skip
            # row normalization until its source ID matches the requested ID.
            with open_records(source, mapping, cfg, record_id=record_id) as (records, _):
                for record in records:
                    if record["record_id"] == record_id:
                        return {"text": record.get("text"), "record_id": record_id}
        except FileNotFoundError:
            error("RESOURCE_NOT_FOUND", "The source file was not found", 404)
        finally:
            original_slots.release()
        error("RECORD_NOT_FOUND", "Record was not found in the source dataset", 404)

    @app.get(
        "/api/v1/analyses/{run_id}/summary",
        response_model=RunSummaryResponse,
        responses=API_ERROR_RESPONSES,
    )
    def analysis_summary(run_id: str):
        row = resource("analysis_runs", run_id)
        if row["status"] != "COMPLETED":
            error("ANALYSIS_NOT_COMPLETED", "Summary is available after successful completion", 409)
        summary = json.loads(row["summary_json"])
        if "review_candidate_records" not in summary:
            audit = json.loads(read_verified_artifact(run_id, "engine_audit.json"))
            if "review_queue_count" in audit:
                summary["review_candidate_records"] = summary["proposed_migration_count"] + audit["review_queue_count"]
        return summary

    def read_verified_artifact(run_id, name):
        row = resource("analysis_runs", run_id)
        if row["status"] != "COMPLETED":
            error(
                "ANALYSIS_NOT_COMPLETED", "Results are available after successful completion", 409
            )
        path = run_path(run_id, name)
        artifact = db.one(
            "SELECT sha256 FROM analysis_artifacts WHERE run_id=? AND storage_ref=?", (run_id, name)
        )
        content = None
        if artifact is not None and path.is_file() and not path.is_symlink():
            try:
                content = path.read_bytes()
            except OSError:
                pass
        if content is None or hashlib.sha256(content).hexdigest() != artifact["sha256"]:
            quarantine(run_id)
            error(
                "ARTIFACT_INTEGRITY_FAILURE", "Analysis artifact failed integrity validation", 500
            )
        return content

    def read_jsonl_artifact(run_id, name):
        content = read_verified_artifact(run_id, name).decode("utf-8")
        return [json.loads(line) for line in content.split("\n") if line.strip()]

    @contextmanager
    def indexed(run_id):
        try:
            registered = db.one(
                "SELECT 1 FROM analysis_artifacts WHERE run_id=? AND storage_ref=?", (run_id, CATALOG)
            )
            yield IndexedRun(
                run_path(run_id, ""), read_verified_artifact(run_id, CATALOG), db.path,
            ) if registered else None
        except IncompatibleRankingGroups:
            error("INCOMPATIBLE_RANKING_GROUPS", "Score ordering is restricted to one compatible model group", 400)
        except StorageLimit:
            error("STORAGE_CAPACITY_EXCEEDED", "Export exceeds available workspace scratch space", 429)
        except (IndexIntegrityError, sqlite3.DatabaseError, FileNotFoundError, ValueError, KeyError, TypeError):
            quarantine(run_id)
            error("ARTIFACT_INTEGRITY_FAILURE", "Analysis artifact failed integrity validation", 500)

    @app.get(
        "/api/v1/analyses/{run_id}/review-progress",
        response_model=ReviewProgressResponse | None,
        responses=API_ERROR_RESPONSES,
    )
    def review_progress(run_id: str):
        if resource("analysis_runs", run_id)["status"] != "COMPLETED":
            error("ANALYSIS_NOT_COMPLETED", "Review progress is available after completion", 409)
        with indexed(run_id) as store:
            return store.review_progress(run_id) if store else None

    @app.get(
        "/api/v1/analyses/{run_id}/results",
        response_model=ImpactResultsResponse,
        responses=API_ERROR_RESPONSES,
    )
    def results(
        run_id: str,
        page: int = Query(1, ge=1),
        page_size: int = Query(20, ge=1, le=100),
        impact_status: str | None = None,
        effective_method: str | None = None,
        review_status: str | None = None,
        change_type: str | None = None,
        abstention_reason: str | None = None,
        previous_label_inconsistency: bool | None = None,
        model_id: str | None = None,
        order_by: Literal["record_id", "ranking_score"] = "record_id",
        record_id: str | None = Query(None, max_length=256),
    ):
        if page_size > cfg["max_page_size"]:
            error("PAGE_SIZE_LIMIT", "Requested page size exceeds the configured maximum", 422)
        filters = {
            key: value for key, value in (
                ("impact_status", impact_status), ("effective_method", effective_method),
                ("review_status", review_status), ("abstention_reason", abstention_reason),
                ("model_id", model_id), ("record_id", record_id),
                ("previous_label_inconsistent", previous_label_inconsistency),
            ) if value is not None
        }
        with indexed(run_id) as store:
            if store:
                items, total = store.page(filters, change_type, order_by, (page-1)*page_size, page_size)
                for item in items:
                    item["calibrated_probability"] = None
                return {"items": items, "total": total, "page": page, "page_size": page_size}
        rows = read_jsonl_artifact(run_id, "impact_results.jsonl")
        filters.pop("previous_label_inconsistent", None)
        for key, value in filters.items():
            if value is not None:
                rows = [r for r in rows if r.get(key) == value]
        if change_type:
            rows = [
                r
                for r in rows
                if r.get("guideline_change_type") == change_type
                or r.get("change_type") == change_type
            ]
        if previous_label_inconsistency is not None:
            rows = [
                r
                for r in rows
                if bool(r.get("previous_label_inconsistent")) == previous_label_inconsistency
            ]
        if order_by == "ranking_score":
            groups = {
                (r.get("model_id"), r.get("scenario_id"))
                for r in rows
                if r.get("ranking_score") is not None
            }
            if len(groups) > 1:
                error(
                    "INCOMPATIBLE_RANKING_GROUPS",
                    "Score ordering is restricted to one compatible model group",
                    400,
                )
            rows.sort(
                key=lambda r: (
                    r.get("ranking_score") is None,
                    -(r.get("ranking_score") or 0),
                    r["record_id"],
                )
            )
        else:
            rows.sort(key=lambda r: r["record_id"])
        total = len(rows)
        selected = rows[(page - 1) * page_size : page * page_size]
        for item in selected:
            item["calibrated_probability"] = None
        return {"items": selected, "total": total, "page": page, "page_size": page_size}

    @app.get(
        "/api/v1/analyses/{run_id}/review-queue",
        response_model=ReviewQueueResponse,
        responses=API_ERROR_RESPONSES,
    )
    def review_queue(
        run_id: str,
        status: str | None = None,
        mandatory: bool | None = None,
        page: int = Query(1, ge=1),
        page_size: int = Query(20, ge=1, le=100),
    ):
        if page_size > cfg["max_page_size"]:
            error("PAGE_SIZE_LIMIT", "Requested page size exceeds the configured maximum", 422)
        with indexed(run_id) as store:
            if store:
                items, total = store.queue(run_id, mandatory, status, (page-1)*page_size, page_size)
                return {"items": items, "total": total, "page": page, "page_size": page_size}
        rows = read_jsonl_artifact(run_id, "review_queue.jsonl")
        decisions = db.all(
            "SELECT d.record_id,d.decision,d.version FROM review_decisions d WHERE d.run_id=? AND d.version=(SELECT MAX(d2.version) FROM review_decisions d2 WHERE d2.run_id=d.run_id AND d2.record_id=d.record_id)",
            (run_id,),
        )
        latest = {r["record_id"]: r for r in decisions}
        for item in rows:
            item["decision_status"] = latest.get(item["record_id"], {}).get("decision", "PENDING")
        if status:
            rows = [r for r in rows if r.get("decision_status") == status]
        if mandatory is not None:
            rows = [r for r in rows if is_mandatory_queue_item(r) == mandatory]
        rows.sort(key=lambda r: (not is_mandatory_queue_item(r), r.get("record_id", "")))
        return {
            "items": rows[(page - 1) * page_size : page * page_size],
            "total": len(rows),
            "page": page,
            "page_size": page_size,
        }

    @app.post(
        "/api/v1/analyses/{run_id}/reviews",
        status_code=201,
        response_model=ReviewWriteResponse,
        response_model_exclude_unset=True,
        responses=API_ERROR_RESPONSES,
    )
    def add_review(
        run_id: str,
        body: ReviewRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ):
        run = resource("analysis_runs", run_id)
        if run["status"] != "COMPLETED":
            error("ANALYSIS_NOT_COMPLETED", "Review decisions require a completed run", 409)
        if idempotency_key:
            prior_request = db.one(
                "SELECT * FROM review_decisions WHERE idempotency_key=?", (idempotency_key,)
            )
            if prior_request:
                label_mismatch = (
                    body.decision == "ASSIGN_UPDATED_LABEL"
                    and prior_request["approved_label"] != body.updated_label
                )
                if (
                    prior_request["run_id"] != run_id
                    or prior_request["record_id"] != body.record_id
                    or prior_request["decision"] != body.decision
                    or prior_request["note"] != body.note
                    or label_mismatch
                ):
                    error(
                        "IDEMPOTENCY_KEY_CONFLICT",
                        "This idempotency key belongs to a different review decision",
                        409,
                    )
                return {
                    "decision_id": prior_request["id"],
                    "record_id": prior_request["record_id"],
                    "decision": prior_request["decision"],
                    "version": prior_request["version"],
                    "duplicate": True,
                }
        with indexed(run_id) as store:
            if store:
                found, proposal = store.lookup(body.record_id)
            else:
                result_rows = read_jsonl_artifact(run_id, "impact_results.jsonl")
                found = next((item for item in result_rows if item["record_id"] == body.record_id), None)
                proposal_rows = read_jsonl_artifact(run_id, "migration_proposals.jsonl")
                proposal = next((r for r in proposal_rows if r["record_id"] == body.record_id), None)
        if found is None:
            error("RECORD_NOT_FOUND", "Record is not part of this analysis", 404)
        if body.decision == "APPROVE_PROPOSAL" and (
            not proposal or proposal.get("proposed_updated_label") not in (0, 1)
        ):
            error(
                "PROPOSAL_NOT_APPROVABLE",
                "Only a valid exact migration proposal can be approved",
                409,
            )
        if body.decision == "ASSIGN_UPDATED_LABEL" and body.updated_label not in (0, 1):
            error(
                "LABEL_REQUIRED",
                "ASSIGN_UPDATED_LABEL requires an explicit binary updated_label",
                422,
            )
        if body.decision != "ASSIGN_UPDATED_LABEL" and body.updated_label is not None:
            error("UNEXPECTED_LABEL", "updated_label is only valid with ASSIGN_UPDATED_LABEL", 422)
        current = db.one(
            "SELECT * FROM review_decisions WHERE run_id=? AND record_id=? ORDER BY version DESC LIMIT 1",
            (run_id, body.record_id),
        )
        expected = current["version"] if current else None
        if body.expected_version != expected:
            error(
                "REVIEW_VERSION_CONFLICT",
                "Review version changed; reload the current decision before updating",
                409,
            )
        version = (expected or 0) + 1
        decision_id, now = str(uuid.uuid4()), utcnow()
        _, gl = guideline(run["updated_guideline_id"])
        try:
            sql = "INSERT INTO review_decisions VALUES (?,?,?,?,?,?,?,?,?,?,?)"
            values = (
                decision_id, run_id, body.record_id, body.decision,
                body.updated_label if body.decision == "ASSIGN_UPDATED_LABEL"
                else proposal.get("proposed_updated_label") if body.decision == "APPROVE_PROPOSAL"
                else None,
                version, current["id"] if current else None, body.note, gl["id"], now, idempotency_key,
            )
            actor = getattr(request.state, "enterprise_actor", None)
            if actor is None:
                db.execute(sql, values)
            else:
                with db.transaction() as transaction:
                    transaction.execute(sql, values)
                    transaction.execute("INSERT INTO review_attribution VALUES (?,?)", (decision_id, actor))
        except Exception:
            error("REVIEW_CONFLICT", "Review decision conflicted with another update", 409)
        return {
            "decision_id": decision_id,
            "run_id": run_id,
            "record_id": body.record_id,
            "decision": body.decision,
            "updated_label": body.updated_label,
            "version": version,
            "supersedes": current["id"] if current else None,
            "created_at": now,
        }

    @app.get(
        "/api/v1/analyses/{run_id}/reviews",
        response_model=ReviewHistoryResponse,
        responses=API_ERROR_RESPONSES,
    )
    def review_history(run_id: str, record_id: str | None = None):
        resource("analysis_runs", run_id)
        if record_id:
            rows = db.all(
                "SELECT * FROM review_decisions WHERE run_id=? AND record_id=? ORDER BY version",
                (run_id, record_id),
            )
        else:
            rows = db.all(
                "SELECT * FROM review_decisions WHERE run_id=? ORDER BY created_at,id", (run_id,)
            )
        return {
            "items": [
                {
                    k: r[k]
                    for k in (
                        "id",
                        "record_id",
                        "decision",
                        "approved_label",
                        "version",
                        "supersedes_id",
                        "note",
                        "guideline_id",
                        "created_at",
                    )
                }
                for r in rows
            ]
        }

    @app.get(
        "/api/v1/analyses/{run_id}/exports",
        response_model=ExportListResponse,
        responses=API_ERROR_RESPONSES,
    )
    def export_list(run_id: str):
        row = resource("analysis_runs", run_id)
        if row["status"] != "COMPLETED":
            error("ANALYSIS_NOT_COMPLETED", "Exports are available after completion", 409)
        return {
            "items": [
                "summary.json",
                "impact_results.jsonl",
                "review_queue.csv",
                "migration_proposals.csv",
                "approved_migration_patch.csv",
                "run_manifest.json",
                "human_review_audit.json",
                "engine_audit.json",
            ]
        }

    def write_csv(output, rows, fields):
        writer = csv.DictWriter(output, fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            safe = {}
            for key in fields:
                value = row.get(key)
                if isinstance(value, (dict, list)):
                    value = canonical(value)
                if isinstance(value, str) and (
                    value.startswith(("\t", "\r", "\n"))
                    or value.lstrip().startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠"))
                ):
                    value = "'" + value
                safe[key] = value
            writer.writerow(safe)
    def safe_csv(rows, fields):
        output = io.StringIO(newline="")
        write_csv(output, rows, fields)
        return output.getvalue().encode("utf-8-sig")

    def staged_csv(rows, fields):
        output = tempfile.TemporaryFile("w+b", dir=scratch_dir if scratch_limit else None)
        try:
            with closing_text(output) as writer:
                write_csv(writer, rows, fields)
            size = output.tell()
            output.seek(0)
            sha = hashlib.file_digest(output, "sha256").hexdigest()
            output.seek(0)
            return output, size, sha
        except BaseException:
            output.close()
            raise

    @contextmanager
    def closing_text(stream):
        text = io.TextIOWrapper(stream, encoding="utf-8-sig", newline="")
        class BoundedWriter:
            def write(self, value):
                remaining.use(len(value.encode("utf-8")))
                return text.write(value)

        remaining = ByteBudget(max(0, scratch_limit - 3))
        try:
            yield BoundedWriter() if scratch_limit else text
        finally:
            text.detach()

    def export_response(run_id, export_type, download, release=None):
        stream, size, sha = download

        class VerifiedExportResponse(StreamingResponse):
            async def __call__(self, scope, receive, send):
                try:
                    await super().__call__(scope, receive, send)
                finally:
                    try:
                        stream.close()
                    finally:
                        if release is not None:
                            release()

        def blocks():
            while part := stream.read(CHUNK_BYTES):
                yield part
        name = "results.jsonl" if export_type == "impact_results.jsonl" else export_type
        return VerifiedExportResponse(
            blocks(), media_type=_export_media_type(export_type),
            headers={"Content-Disposition": f'attachment; filename="dataprecept-{run_id}-{name}"',
                     "Content-Length": str(size), "X-Content-SHA256": sha},
        )

    @app.get(
        "/api/v1/analyses/{run_id}/exports/{export_type}",
        response_class=Response,
        responses={
            **API_ERROR_RESPONSES,
            200: {
                "description": "Export stream; media type depends on export type.",
                "content": {
                    "application/json": {"schema": {"type": "string", "format": "binary"}},
                    "application/x-ndjson": {"schema": {"type": "string", "format": "binary"}},
                    "text/csv": {"schema": {"type": "string", "format": "binary"}},
                },
            },
        },
    )
    def export(run_id: str, export_type: str):
        run = resource("analysis_runs", run_id)
        allowed = {
            "summary.json",
            "impact_results.jsonl",
            "review_queue.csv",
            "migration_proposals.csv",
            "approved_migration_patch.csv",
            "run_manifest.json",
            "human_review_audit.json",
            "engine_audit.json",
        }
        if export_type not in allowed:
            error("EXPORT_NOT_SUPPORTED", "Requested export type is not supported", 404)
        if export_type in {"impact_results.jsonl", "review_queue.csv", "migration_proposals.csv",
                           "approved_migration_patch.csv"}:
            with indexed(run_id) as store:
                if store:
                    release = None
                    if scratch_limit:
                        if not export_slots.acquire(blocking=False):
                            error("WORKSPACE_BUSY", "Another export is in progress", 429)
                        release = export_slots.release
                    try:
                        if export_type == "impact_results.jsonl":
                            part = store.catalog["tables"]["impact"]
                            download = verified_download(
                                run_path(run_id, export_type), part,
                                maximum=scratch_limit or None, directory=scratch_dir if scratch_limit else None,
                            )
                        elif export_type == "approved_migration_patch.csv":
                            download = staged_csv(store.approvals(run_id), APPROVAL_FIELDS)
                        else:
                            table = "queue" if export_type == "review_queue.csv" else "proposal"
                            fields = store.catalog["tables"][table]["fields"] or ["record_id"]
                            download = staged_csv(store.iter_export(table), fields)
                        return export_response(run_id, export_type, download, release)
                    except BaseException:
                        if release is not None:
                            release()
                        raise
        if export_type == "summary.json":
            if run["status"] != "COMPLETED" or run["summary_json"] is None:
                error("ANALYSIS_NOT_COMPLETED", "Summary is available after successful completion", 409)
            content = (run["summary_json"] + "\n").encode("utf-8")
        elif export_type in {"run_manifest.json", "engine_audit.json"}:
            content = read_verified_artifact(run_id, export_type)
        elif export_type == "impact_results.jsonl":
            content = read_verified_artifact(run_id, export_type)
        elif export_type in {"review_queue.csv", "migration_proposals.csv"}:
            srcname = (
                "review_queue.jsonl"
                if export_type == "review_queue.csv"
                else "migration_proposals.jsonl"
            )
            rows = read_jsonl_artifact(run_id, srcname)
            fields = sorted(set().union(*(r.keys() for r in rows))) if rows else ["record_id"]
            content = safe_csv(rows, fields)
        elif export_type == "approved_migration_patch.csv":
            decisions = db.all(
                "SELECT d.* FROM review_decisions d WHERE d.run_id=? AND d.decision IN ('APPROVE_PROPOSAL','ASSIGN_UPDATED_LABEL') AND d.version=(SELECT MAX(d2.version) FROM review_decisions d2 WHERE d2.run_id=d.run_id AND d2.record_id=d.record_id)",
                (run_id,),
            )
            results_data = {
                r["record_id"]: r for r in read_jsonl_artifact(run_id, "impact_results.jsonl")
            }
            content_rows = []
            for d in decisions:
                source = results_data[d["record_id"]]
                content_rows.append(
                    {
                        "record_id": d["record_id"],
                        "previous_label": source.get(
                            "computed_previous_label", source.get("previous_label")
                        ),
                        "updated_label": d["approved_label"],
                        "guideline_id": d["guideline_id"],
                        "decision_id": d["id"],
                        "provenance": "human_operator_decision",
                        "approved_at": d["created_at"],
                    }
                )
            fields = [
                "record_id",
                "previous_label",
                "updated_label",
                "guideline_id",
                "decision_id",
                "provenance",
                "approved_at",
            ]
            content = safe_csv(content_rows, fields)
        else:
            rows = db.all(
                "SELECT id,record_id,decision,approved_label,version,supersedes_id,note,guideline_id,created_at FROM review_decisions WHERE run_id=? ORDER BY created_at,id",
                (run_id,),
            )
            content = (canonical(rows) + "\n").encode()
        if scratch_limit and len(content) > scratch_limit:
            error("STORAGE_CAPACITY_EXCEEDED", "Export exceeds available workspace scratch space", 429)
        return Response(
            content,
            media_type=_export_media_type(export_type),
            headers={
                "Content-Disposition": (
                    f'attachment; filename="dataprecept-{run_id}-'
                    f'{"results.jsonl" if export_type == "impact_results.jsonl" else export_type}"'
                )
            },
        )

    @app.post(
        "/api/v1/analyses/{run_id}/cancel",
        response_model=CancelResponse,
        responses=API_ERROR_RESPONSES,
    )
    def cancel_analysis(run_id: str):
        row = resource("analysis_runs", run_id)
        if jobs and jobs.cancel(run_id, utcnow()):
            return {"run_id": run_id, "status": "CANCELLED"}
        if row["status"] == "QUEUED":
            future = futures.get(run_id)
            if future and future.cancel():
                db.execute(
                    "UPDATE analysis_runs SET status='CANCELLED',completed_at=? WHERE id=?",
                    (utcnow(), run_id),
                )
                return {"run_id": run_id, "status": "CANCELLED"}
        if row["status"] == "RUNNING":
            error(
                "CANCELLATION_UNSUPPORTED",
                "Running engine analysis cannot be safely interrupted between engine batches",
                409,
            )
        error("INVALID_STATE_TRANSITION", f"Cannot cancel run in state {row['status']}", 409)

    @app.post(
        "/api/v1/analyses/{run_id}/retry",
        status_code=202,
        response_model=RetryAcceptedResponse,
        responses=API_ERROR_RESPONSES,
    )
    def retry_analysis(run_id: str):
        row = resource("analysis_runs", run_id)
        if row["status"] not in {"FAILED", "INTERRUPTED"}:
            error("INVALID_STATE_TRANSITION", "Only failed or interrupted runs can be retried", 409)
        new_id, now = str(uuid.uuid4()), utcnow()
        progress = {
            "stage": "QUEUED",
            "processed_records": 0,
            "total_records": ds_count(row["dataset_id"]),
            "percent": 0.0,
        }
        enqueue(
            new_id,
            "INSERT INTO analysis_runs(id,dataset_id,previous_guideline_id,updated_guideline_id,mode,budget_json,status,progress_json,created_at,parent_run_id) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                new_id,
                row["dataset_id"],
                row["previous_guideline_id"],
                row["updated_guideline_id"],
                row["mode"],
                row["budget_json"],
                "QUEUED",
                canonical(progress),
                now,
                run_id,
            ),
            identity=job_identity(
                resource("datasets", row["dataset_id"]), guideline(row["previous_guideline_id"])[0],
                guideline(row["updated_guideline_id"])[0], row["mode"], json.loads(row["budget_json"]),
            ) if jobs else None,
        )
        return {"run_id": new_id, "parent_run_id": run_id, "status": "QUEUED", "created_at": now}

    return app


def _summary(audit, counts, total, budget, duration):
    routing = counts.routing
    selected = routing["REVIEW:SELECTED"]
    budget_result = audit.get("review_budget", {})
    return {
        "total_submitted_records": total,
        "structurally_valid_records": total,
        "invalid_records": routing.get("INVALID_INPUT", 0),
        "exact_evaluation_records": routing["METHOD:EXACT_RULES"],
        "ml_ranked_records": routing["METHOD:ML_RANKING"],
        "verified_affected_records": routing.get("VERIFIED_AFFECTED", 0),
        "verified_unaffected_records": routing.get("VERIFIED_UNAFFECTED", 0),
        "conditional_policy_exclusions": routing.get("CONDITIONALLY_EXCLUDED", 0),
        "abstained_records": routing.get("ABSTAINED", 0),
        "selected_review_records": selected,
        "deferred_mandatory_review_records": counts.deferred_mandatory,
        "unreviewed_records": routing["REVIEW:DEFERRED_BY_BUDGET"] + routing["REVIEW:UNRESOLVED_NOT_SELECTED"],
        "proposed_migration_count": audit["proposed_migration_count"],
        # Proposal and review queue artifacts are mutually exclusive by record.
        "review_candidate_records": audit["proposed_migration_count"] + audit["review_queue_count"],
        "requested_review_budget": budget,
        "actual_review_workload": selected,
        "review_workload_reduction": budget_result.get("workload_reduction"),
        "affected_record_recall": None,
        "model_usage_distribution": dict(counts.models),
        "routing_reason_distribution": dict(counts.reasons),
        "warning_count": len(audit.get("warnings", [])),
        "error_count": len(audit.get("errors", [])),
        "guideline_change_classification": audit["guideline_comparison"].get(
            "change_type"
        ),
        "processing_duration_seconds": duration,
        "denominator_convention": "Counts use submitted records as denominator; categories may overlap where noted.",
    }


app = create_app()
