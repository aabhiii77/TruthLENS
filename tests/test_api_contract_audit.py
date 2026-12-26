"""Focused regression checks for frontend-consumed API contracts."""

import json
from pathlib import Path

from truthlens.api.main import _export_media_type, app

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = app.openapi()


def resolve_schema(schema):
    while "$ref" in schema:
        name = schema["$ref"].rsplit("/", 1)[-1]
        schema = SCHEMA["components"]["schemas"][name]
    return schema


def test_openapi_identifies_dataprecept():
    assert SCHEMA["info"]["title"] == "DataPrecept API"


def test_review_progress_contract():
    operation = SCHEMA["paths"]["/api/v1/analyses/{run_id}/review-progress"]["get"]
    assert operation["parameters"][0]["name"] == "run_id"
    schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
    counters, nullable = schema["anyOf"]
    assert nullable["type"] == "null"
    resolved = resolve_schema(counters)
    assert set(resolved["required"]) == {"total", "pending", "completed", "approved", "deferred"}
    assert all(value["type"] == "integer" and value["minimum"] == 0
               for value in resolved["properties"].values())
    assert {"404", "409"} <= set(operation["responses"])


def test_batch_one_upload_response_and_constrained_capability_enums():
    paths = SCHEMA["paths"]
    upload = paths["/api/v1/datasets"]["post"]
    upload_response = resolve_schema(
        upload["responses"]["201"]["content"]["application/json"]["schema"]
    )
    assert "dataset_id" in upload_response["required"]
    capabilities = resolve_schema(
        paths["/api/v1/capabilities"]["get"]["responses"]["200"]["content"]["application/json"][
            "schema"
        ]
    )
    assert capabilities["properties"]["analysis_modes"]["items"]["enum"] == [
        "AUTO",
        "EXACT",
        "ML_SETTING_1",
        "ML_SETTING_2",
        "REVIEW_ONLY",
    ]


def test_batch_two_detail_and_schema_types_are_endpoint_specific():
    frontend_types = (ROOT / "frontend/src/types/api.ts").read_text(encoding="utf8")
    frontend_page = (ROOT / "frontend/src/pages/WorkspacePages.tsx").read_text(encoding="utf8")
    assert "DatasetDetail = Omit<Dataset, 'id' | 'dataset_id'> & { id: string }" in frontend_types
    assert "DatasetSchema = {" in frontend_types
    assert "useApiData<DatasetDetail>" in frontend_page
    assert "useApiData<DatasetSchema>" in frontend_page
    detail_response = resolve_schema(
        SCHEMA["paths"]["/api/v1/datasets/{dataset_id}"]["get"]["responses"]["200"]["content"][
            "application/json"
        ]["schema"]
    )
    assert set(detail_response["required"]) >= {
        "id",
        "original_filename",
        "available_fields",
        "available_evidence",
        "warnings",
    }
    dataset_schema = resolve_schema(
        SCHEMA["paths"]["/api/v1/datasets/{dataset_id}/schema"]["get"]["responses"]["200"][
            "content"
        ]["application/json"]["schema"]
    )
    assert set(dataset_schema["properties"]) == {
        "columns",
        "observed_types",
        "missing_counts",
        "available_evidence",
        "text_available",
        "record_id_available",
        "supported_field_mappings",
    }
    supported_mappings = resolve_schema(dataset_schema["properties"]["supported_field_mappings"])
    assert set(supported_mappings["required"]) == {"record_id", "text"}
    detail_parameter = SCHEMA["paths"]["/api/v1/datasets/{dataset_id}"]["get"]["parameters"][0]
    assert (detail_parameter["name"], detail_parameter["in"], detail_parameter["required"]) == (
        "dataset_id",
        "path",
        True,
    )


def test_guideline_registration_requires_wrapper_and_documents_rule_coupling():
    request_body = SCHEMA["paths"]["/api/v1/guidelines"]["post"]["requestBody"]
    body_schema = resolve_schema(request_body["content"]["application/json"]["schema"])
    assert request_body["required"] is True
    assert "guideline" in body_schema["required"]
    # Preserve a regression marker: this dynamic object is the known OpenAPI limit.
    guideline_schema = resolve_schema(body_schema["properties"]["guideline"])
    assert guideline_schema["type"] == "object"
    assert set(guideline_schema["required"]) >= {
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
    }
    assert guideline_schema["properties"]["rule_type"]["enum"] == [
        "numerical_threshold",
        "logical_conjunction",
        "logical_disjunction",
    ]
    assert len(guideline_schema["properties"]["rule"]["oneOf"]) == 2
    assert guideline_schema["properties"]["provenance"]["required"] == ["origin"]
    assert len(guideline_schema["allOf"]) == 2
    response = resolve_schema(
        SCHEMA["paths"]["/api/v1/guidelines"]["post"]["responses"]["201"]["content"][
            "application/json"
        ]["schema"]
    )
    assert set(response["required"]) == {
        "guideline_id",
        "version",
        "sha256",
        "created_at",
        "duplicate",
    }
    report = json.loads((ROOT / "reports/api_contract_audit.json").read_text(encoding="utf8"))
    assert any(
        finding["endpoint"] == "POST /api/v1/guidelines"
        and finding["property"] == "guideline.rule"
        and finding["result"] == "COMPATIBLE"
        for finding in report["properties_compared"]
    )


def test_guideline_detail_path_and_optional_version_query_are_stable():
    parameters = SCHEMA["paths"]["/api/v1/guidelines/{guideline_id}"]["get"]["parameters"]
    by_name = {parameter["name"]: parameter for parameter in parameters}
    assert by_name["guideline_id"]["in"] == "path"
    assert by_name["guideline_id"]["required"] is True
    assert by_name["version"]["in"] == "query"
    assert by_name["version"]["required"] is False
    response = resolve_schema(
        SCHEMA["paths"]["/api/v1/guidelines/{guideline_id}"]["get"]["responses"]["200"]["content"][
            "application/json"
        ]["schema"]
    )
    assert set(response["required"]) == {"guideline", "sha256", "created_at"}
    client = (ROOT / "frontend/src/services/api/client.ts").read_text(encoding="utf8")
    assert "guideline: (id: string) => `/guidelines/${encodeURIComponent(id)}`" in client


def test_guideline_compare_required_request_properties_and_enum_types():
    request_body = SCHEMA["paths"]["/api/v1/guidelines/compare"]["post"]["requestBody"]
    body_schema = resolve_schema(request_body["content"]["application/json"]["schema"])
    assert set(body_schema["required"]) == {"previous_guideline_id", "updated_guideline_id"}
    response = resolve_schema(
        SCHEMA["paths"]["/api/v1/guidelines/compare"]["post"]["responses"]["200"]["content"][
            "application/json"
        ]["schema"]
    )
    comparison = resolve_schema(response["properties"]["comparison"])
    assert response["properties"]["compatible_analysis_modes"]["items"]["enum"] == [
        "AUTO",
        "EXACT",
        "ML_SETTING_1",
        "ML_SETTING_2",
        "REVIEW_ONLY",
    ]
    assert {"change_type", "direction", "changed_parameters", "reason_codes"}.issubset(
        comparison["properties"]
    )
    source = (ROOT / "frontend/src/types/api.ts").read_text(encoding="utf8")
    assert "compatible_analysis_modes: AnalysisMode[]" in source
    assert "compatible_ml_scenario: string | null" in source
    assert "GuidelineChangeType" in source


def test_analysis_list_pagination_and_optional_lifecycle_values():
    operation = SCHEMA["paths"]["/api/v1/analyses"]["get"]
    parameters = {parameter["name"]: parameter for parameter in operation["parameters"]}
    assert parameters["page"]["required"] is False
    assert parameters["page"]["schema"]["minimum"] == 1
    assert parameters["page_size"]["required"] is False
    assert parameters["page_size"]["schema"]["maximum"] == 100
    response = resolve_schema(
        operation["responses"]["200"]["content"]["application/json"]["schema"]
    )
    assert {"items", "total", "page", "page_size"}.issubset(response["properties"])
    item = resolve_schema(response["properties"]["items"]["items"])
    assert {
        "id",
        "status",
        "mode",
        "dataset_id",
        "created_at",
        "started_at",
        "completed_at",
    }.issubset(item["properties"])
    source = (ROOT / "frontend/src/types/api.ts").read_text(encoding="utf8")
    assert "AnalysisListItem = {" in source
    assert "started_at: string | null" in source
    assert "completed_at: string | null" in source
    assert (
        "previous_guideline_id"
        not in source.split("export type AnalysisListItem", 1)[1].split("}", 1)[0]
    )


def test_analysis_submission_required_fields_enums_and_nullability():
    body = SCHEMA["paths"]["/api/v1/analyses"]["post"]["requestBody"]
    body_schema = resolve_schema(body["content"]["application/json"]["schema"])
    assert set(body_schema["required"]) == {
        "dataset_id",
        "previous_guideline_id",
        "updated_guideline_id",
    }
    props = body_schema["properties"]
    assert props["mode"]["default"] == "AUTO"
    assert props["mode"]["enum"] == ["AUTO", "EXACT", "ML_SETTING_1", "ML_SETTING_2", "REVIEW_ONLY"]
    budget = resolve_schema(props["review_budget"])
    assert budget["properties"]["type"]["enum"] == ["percent", "absolute"]
    batch_size = props["batch_size"]
    assert batch_size["anyOf"][1]["type"] == "null"
    frontend = (ROOT / "frontend/src/pages/OperationsPages.tsx").read_text(encoding="utf8")
    response = resolve_schema(
        SCHEMA["paths"]["/api/v1/analyses"]["post"]["responses"]["202"]["content"][
            "application/json"
        ]["schema"]
    )
    assert "run_id" in response["required"]
    assert "const body: AnalysisRequest =" in frontend
    assert "idempotencyKey: crypto.randomUUID()" in frontend


def test_api_client_normalizes_error_bodies_for_batch_three_consumers():
    client = (ROOT / "frontend/src/services/api/client.ts").read_text(encoding="utf8")
    backend = (ROOT / "src/truthlens/api/main.py").read_text(encoding="utf8")
    assert "parsed = decoded.detail ?? decoded" in client
    assert "error_code" in backend and "retryable" in backend


def test_consolidated_audit_preserves_batches_and_marks_untyped_responses():
    report = json.loads((ROOT / "reports/api_contract_audit.json").read_text(encoding="utf8"))
    assert report["batches_inspected"] == [1, 2, 3, 4, 5]
    routes = {(endpoint["method"], endpoint["route"]) for endpoint in report["endpoints"]}
    assert ("POST", "/api/v1/guidelines/compare") in routes
    assert ("GET", "/api/v1/analyses") in routes
    assert report["property_result_counts"]["UNVERIFIED"] == 0
    assert report["property_result_counts"]["INCOMPATIBLE"] == 0


def test_batch_four_run_detail_and_summary_nested_nullable_contracts():
    detail = resolve_schema(
        SCHEMA["paths"]["/api/v1/analyses/{run_id}"]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
    )
    assert detail["properties"]["status"]["enum"] == [
        "QUEUED", "VALIDATING", "RUNNING", "COMPLETED", "FAILED", "CANCELLED", "INTERRUPTED"
    ]
    assert {"run_id", "requested_mode", "progress", "error_summary"}.issubset(detail["required"])
    progress = resolve_schema(detail["properties"]["progress"])
    assert set(progress["required"]) == {"stage"}
    assert progress["properties"]["total_records"]["anyOf"][1]["type"] == "null"
    assert any(branch.get("type") == "null" for branch in progress["properties"]["percent"]["anyOf"])
    error_summary = resolve_schema(detail["properties"]["error_summary"]["anyOf"][0])
    assert {"error_code", "message"}.issubset(error_summary["required"])

    summary = resolve_schema(
        SCHEMA["paths"]["/api/v1/analyses/{run_id}/summary"]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
    )
    assert {"verified_affected_records", "actual_review_workload", "requested_review_budget"}.issubset(summary["required"])
    budget = resolve_schema(summary["properties"]["requested_review_budget"])
    assert budget["properties"]["type"]["enum"] == ["percent", "absolute"]
    recall = summary["properties"]["affected_record_recall"]
    assert recall.get("type") == "null" or any(item.get("type") == "null" for item in recall.get("anyOf", []))


def test_batch_four_results_and_review_queue_filters_and_page_item_schemas():
    results_op = SCHEMA["paths"]["/api/v1/analyses/{run_id}/results"]["get"]
    params = {item["name"]: item for item in results_op["parameters"]}
    assert params["run_id"]["in"] == "path" and params["run_id"]["required"] is True
    assert params["page"]["schema"]["minimum"] == 1
    assert params["page_size"]["schema"]["maximum"] == 100
    assert params["order_by"]["schema"]["enum"] == ["record_id", "ranking_score"]
    result_page = resolve_schema(results_op["responses"]["200"]["content"]["application/json"]["schema"])
    result = resolve_schema(result_page["properties"]["items"]["items"])
    assert {"impact_status", "effective_method", "review_priority", "ranking_score", "calibrated_probability"}.issubset(result["properties"])
    assert result["properties"]["impact_status"]["enum"] == ["VERIFIED_AFFECTED", "VERIFIED_UNAFFECTED", "ML_RANKED_UNVERIFIED", "ABSTAINED"]
    assert result["properties"]["calibrated_probability"]["type"] == "null"

    queue_op = SCHEMA["paths"]["/api/v1/analyses/{run_id}/review-queue"]["get"]
    qparams = {item["name"]: item for item in queue_op["parameters"]}
    assert {"run_id", "status", "mandatory", "page", "page_size"}.issubset(qparams)
    queue = resolve_schema(queue_op["responses"]["200"]["content"]["application/json"]["schema"])
    queue_item = resolve_schema(queue["properties"]["items"]["items"])
    assert {"record_id", "review_status", "review_priority", "decision_status", "executed"}.issubset(queue_item["required"])
    assert "PENDING" in str(queue_item["properties"]["decision_status"])


def test_batch_four_versioned_review_request_and_error_body_contract():
    op = SCHEMA["paths"]["/api/v1/analyses/{run_id}/reviews"]["post"]
    body = resolve_schema(op["requestBody"]["content"]["application/json"]["schema"])
    assert set(body["required"]) == {"record_id", "decision"}
    assert body["properties"]["decision"]["enum"] == [
        "APPROVE_PROPOSAL", "REJECT_PROPOSAL", "CONFIRM_UNCHANGED", "ASSIGN_UPDATED_LABEL", "DEFER", "NEEDS_CONTEXT"
    ]
    assert body["properties"]["expected_version"]["anyOf"][0]["minimum"] == 1
    assert body["properties"]["updated_label"]["anyOf"][0]["maximum"] == 1
    assert any(p["name"] == "Idempotency-Key" and p["in"] == "header" for p in op["parameters"])
    response = resolve_schema(op["responses"]["201"]["content"]["application/json"]["schema"])
    assert {"decision_id", "record_id", "decision", "version"}.issubset(response["required"])
    errors = resolve_schema(op["responses"]["409"]["content"]["application/json"]["schema"])
    assert {"error_code", "message", "request_id", "details", "retryable"}.issubset(errors["properties"])
    # The frontend review request is checked at the fetch boundary by Vitest.


def test_batch_five_review_history_exports_download_and_retry_contracts():
    history = SCHEMA["paths"]["/api/v1/analyses/{run_id}/reviews"]["get"]
    record_id = next(item for item in history["parameters"] if item["name"] == "record_id")
    assert record_id["in"] == "query" and record_id["required"] is False
    history_schema = resolve_schema(history["responses"]["200"]["content"]["application/json"]["schema"])
    item = resolve_schema(history_schema["properties"]["items"]["items"])
    assert {"id", "record_id", "decision", "version", "supersedes_id", "note"}.issubset(item["required"])
    assert "null" in str(item["properties"]["approved_label"])

    export_list = resolve_schema(SCHEMA["paths"]["/api/v1/analyses/{run_id}/exports"]["get"]["responses"]["200"]["content"]["application/json"]["schema"])
    assert export_list["properties"]["items"]["items"]["enum"] == [
        "summary.json", "impact_results.jsonl", "review_queue.csv", "migration_proposals.csv",
        "approved_migration_patch.csv", "run_manifest.json", "human_review_audit.json", "engine_audit.json"
    ]
    download = SCHEMA["paths"]["/api/v1/analyses/{run_id}/exports/{export_type}"]["get"]["responses"]["200"]["content"]
    assert set(download) == {"application/json", "application/x-ndjson", "text/csv"}
    assert _export_media_type("human_review_audit.json") == "application/json"
    assert _export_media_type("impact_results.jsonl") == "application/x-ndjson"
    assert _export_media_type("review_queue.csv") == "text/csv; charset=utf-8"
    retry = resolve_schema(SCHEMA["paths"]["/api/v1/analyses/{run_id}/retry"]["post"]["responses"]["202"]["content"]["application/json"]["schema"])
    assert retry["properties"]["status"]["const"] == "QUEUED"
    assert {"run_id", "parent_run_id", "status", "created_at"}.issubset(retry["required"])
    client = (ROOT / "frontend/src/services/api/client.ts").read_text(encoding="utf8")
    assert "exportFile: (id: string, type: ExportType)" in client
    # The frontend export list and download requests are exercised by Vitest.


def test_final_audit_accounts_for_every_mapped_and_backend_only_operation():
    report = json.loads((ROOT / "reports/api_contract_audit.json").read_text(encoding="utf8"))
    assert report["backend_paths_inspected"] == 22
    assert report["backend_operations_inspected"] == 27
    assert report["frontend_mapped_operations"] == 26
    assert len(report["backend_only_operations"]) == 1
    assert report["backend_only_operations"][0]["route"] == "/api/v1/analyses/{run_id}/cancel"
    assert len(report["endpoints"]) == 26
    assert all(endpoint["property_comparisons"] for endpoint in report["endpoints"])
    assert report["property_result_counts"]["UNVERIFIED"] == 0
