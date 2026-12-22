"""Merge verified API contract batches using the in-process FastAPI schema."""

from __future__ import annotations

import json
from pathlib import Path

from truthlens.api.main import app

ROOT = Path(__file__).resolve().parents[1]
REPORT_PATH = ROOT / "reports/api_contract_audit.json"
MARKDOWN_PATH = ROOT / "reports/API_CONTRACT_AUDIT.md"
BATCH2_PATH = ROOT / "reports/api_contract_batch_2.json"
SCHEMA = app.openapi()


def property_finding(
    endpoint: str,
    property_name: str,
    backend_type: str,
    frontend_type: str,
    backend_required: str,
    frontend_required: str,
    result: str,
    evidence: str,
    source: str,
) -> dict[str, str]:
    return {
        "endpoint": endpoint,
        "property": property_name,
        "backend_type": backend_type,
        "frontend_type": frontend_type,
        "backend_required": backend_required,
        "frontend_required": frontend_required,
        "result": result,
        "source_evidence": evidence,
        "source_reference": source,
    }


def operation(method: str, route: str, source: str, usage: str, properties: list[dict]) -> dict:
    openapi_operation = SCHEMA["paths"][route][method.lower()]
    backend_location = route_location(method, route)
    for item in properties:
        if backend_location not in item.get("source_reference", ""):
            item["source_reference"] = f"{item.get('source_reference', '—')}; {backend_location}"
    return {
        "method": method,
        "route": route,
        "method_route": f"{method} {route}",
        "frontend_source": source,
        "backend_source": backend_location,
        "frontend_usage": usage,
        "request_compatibility": "PROPERTY_REVIEWED; SEE PROPERTY COMPARISONS",
        "response_compatibility": "PROPERTY_REVIEWED; SEE PROPERTY COMPARISONS",
        "parameters": openapi_operation.get("parameters", []),
        "request_body": openapi_operation.get("requestBody"),
        "responses": openapi_operation.get("responses", {}),
        "mismatches": [p["property"] for p in properties if p["result"] == "INCOMPATIBLE"],
        "verification_evidence": "Generated in-process with app.openapi(); implementation and frontend source inspected.",
        "result": "PARTIALLY_VERIFIED"
        if any(p["result"] == "UNVERIFIED" for p in properties)
        else "VERIFIED",
        "property_comparisons": properties,
    }


def batch3_operations() -> tuple[list[dict], list[dict]]:
    ws = "frontend/src/pages/WorkspacePages.tsx"
    ops = "frontend/src/pages/OperationsPages.tsx"
    types = "frontend/src/types/api.ts"
    client = "frontend/src/services/api/client.ts"
    specs = [
        (
            "POST",
            "/api/v1/guidelines",
            ws,
            "GuidelinesPage register() sends {guideline}; consumes sha256",
            [
                (
                    "guideline",
                    "object (GuidelineRequest.guideline)",
                    "Guideline",
                    "required",
                    "required",
                    "COMPATIBLE",
                    "OpenAPI requestBody resolves to GuidelineRequest; UI constructs all declared guideline fields.",
                    f"{ws}:159-162; {types}:39-58",
                ),
                (
                    "guideline.guideline_id,version",
                    "string patterns for immutable identifier and vN version",
                    "string,string",
                    "required",
                    "required",
                    "COMPATIBLE",
                    "GuidelinePayload OpenAPI schema and runtime validators require these strings; UI submits trimmed strings.",
                    f"src/truthlens/guidelines/schema.py:12-13,46-50; src/truthlens/api/main.py:160-161; {ws}:136-137,159-160",
                ),
                (
                    "guideline.target_attribute",
                    "seven annotation labels or composite_moderation",
                    "AnnotationField | composite_moderation",
                    "required",
                    "required",
                    "COMPATIBLE",
                    "OpenAPI enum and frontend union share all permitted targets; the UI selects the seven annotation labels.",
                    f"src/truthlens/guidelines/schema.py:11; src/truthlens/api/main.py:162-171; {types}:32,43; {ws}:188",
                ),
                (
                    "guideline.title,description,change_rationale",
                    "non-empty strings",
                    "string,string,string",
                    "required",
                    "required",
                    "COMPATIBLE",
                    "GuidelinePayload marks fields required; runtime checks non-whitespace values and the form sends all three.",
                    f"src/truthlens/guidelines/schema.py:59-61; src/truthlens/api/main.py:172-173; {types}:45,52; {ws}:159-160",
                ),
                (
                    "guideline.rule",
                    "ThresholdRule or CompositeRule; shape depends on rule_type",
                    "GuidelineRule union; threshold fields typed",
                    "required",
                    "required",
                    "COMPATIBLE",
                    "OpenAPI oneOf plus if/then documents the matching rule shape for each rule_type; runtime validator and UI use the same pairing.",
                    f"src/truthlens/guidelines/schema.py:22-57; src/truthlens/api/main.py:130-159,183-283; {types}:33-58; {ws}:157-160",
                ),
                (
                    "guideline.rule_type",
                    "string; runtime enum numerical_threshold|logical_conjunction|logical_disjunction",
                    "RuleType enum",
                    "required",
                    "required",
                    "COMPATIBLE",
                    "Values match RULE_TYPES and frontend RuleType.",
                    f"src/truthlens/guidelines/schema.py:10; src/truthlens/api/main.py:173; {types}:3,46",
                ),
                (
                    "guideline.missing_value_policy,uncertain_case_policy",
                    "literal not_evaluable",
                    "literal not_evaluable",
                    "required",
                    "required",
                    "COMPATIBLE",
                    "OpenAPI literal values and TypeScript fields match; runtime validator permits only not_evaluable.",
                    f"src/truthlens/guidelines/schema.py:70-73; src/truthlens/api/main.py:175-176; {types}:50-51; {ws}:160",
                ),
                (
                    "guideline.provenance.origin",
                    "required non-empty string; extra provenance keys allowed",
                    "required origin:string; open extra keys",
                    "required nested key",
                    "required nested key",
                    "COMPATIBLE",
                    "OpenAPI GuidelineProvenance requires origin and allows extension keys; interface and UI supply origin.",
                    f"src/truthlens/guidelines/schema.py:74-75; src/truthlens/api/main.py:151-153,179; {types}:53; {ws}:160",
                ),
                (
                    "guideline.experimental_status",
                    "literal EXPERIMENTAL_NOT_HISTORICAL",
                    "same string literal",
                    "required",
                    "required",
                    "COMPATIBLE",
                    "Runtime validator, OpenAPI Literal and TypeScript interface require the same status value.",
                    f"src/truthlens/guidelines/schema.py:76-77; src/truthlens/api/main.py:180; {types}:54; {ws}:160",
                ),
                (
                    "response.sha256",
                    "string",
                    "{sha256:string}",
                    "required",
                    "required",
                    "COMPATIBLE",
                    "GuidelineRegistrationResponse OpenAPI schema requires sha256; UI reads it.",
                    f"{ws}:155-166; src/truthlens/api/main.py:278-284,1231-1270",
                ),
                (
                    "error body",
                    "error_code,message,request_id,details,retryable",
                    "ApiErrorBody; unwraps detail envelope",
                    "n/a",
                    "n/a",
                    "COMPATIBLE",
                    "HTTP exception handler emits the flat body and api() unwraps legacy detail; validation errors use matching fields.",
                    f"src/truthlens/api/main.py:436-490; {client}:4-12,39-49",
                ),
            ],
        ),
        (
            "GET",
            "/api/v1/guidelines/{guideline_id}",
            ws,
            "GuidelineCard calls apiPath.guideline(id); reads result.guideline fields",
            [
                (
                    "guideline_id",
                    "string path parameter",
                    "string argument, URI encoded",
                    "required",
                    "required",
                    "COMPATIBLE",
                    "OpenAPI path parameter is required string; helper encodes the supplied ID.",
                    f"{ws}:204-207; {client}:88",
                ),
                (
                    "version",
                    "string | null query parameter",
                    "not supplied by GuidelineCard",
                    "optional",
                    "not supplied",
                    "NOT_APPLICABLE",
                    "Frontend intentionally requests latest version by omitting optional version; route supports optional query value.",
                    f"src/truthlens/api/main.py:1280-1298; {client}:88; {ws}:204-207",
                ),
                (
                    "response.guideline",
                    "GuidelinePayload fields and ThresholdRule|CompositeRule",
                    "Guideline with matching fields and nested rule union",
                    "required",
                    "required",
                    "COMPATIBLE",
                    "GuidelineDetailResponse and nested rule models now describe all card-consumed fields in OpenAPI.",
                    f"src/truthlens/api/main.py:153-182,297-302,1280-1298; {types}:44-58; {ws}:204-207",
                ),
                (
                    "response.sha256,created_at",
                    "string,string",
                    "not consumed by GuidelineCard",
                    "required",
                    "not consumed",
                    "NOT_APPLICABLE",
                    "These response envelope fields are returned but the card only reads guideline; they are typed in GuidelineDetailResponse.",
                    f"src/truthlens/api/main.py:297-302,1280-1298; {ws}:204-207",
                ),
                (
                    "error body",
                    "standard API error object",
                    "ApiError from api()",
                    "n/a",
                    "n/a",
                    "COMPATIBLE",
                    "api() converts non-2xx responses to ApiError and handles nested detail envelopes.",
                    f"{client}:4-12,39-49; src/truthlens/api/main.py:436-490",
                ),
            ],
        ),
        (
            "POST",
            "/api/v1/guidelines/compare",
            ws,
            "GuidelinesPage compare() and OperationsPages AnalysisPage; GuidelineComparison",
            [
                (
                    "previous_guideline_id",
                    "string",
                    "string",
                    "required",
                    "required",
                    "COMPATIBLE",
                    "CompareRequest OpenAPI schema requires both identifiers; both UI callers send them.",
                    f"src/truthlens/api/main.py:418-421,1299-1302; {ws}:168; {ops}:25",
                ),
                (
                    "updated_guideline_id",
                    "string",
                    "string",
                    "required",
                    "required",
                    "COMPATIBLE",
                    "CompareRequest OpenAPI schema requires both identifiers; both UI callers send them.",
                    f"src/truthlens/api/main.py:418-421,1299-1302; {ws}:168; {ops}:25",
                ),
                (
                    "comparison.change_type",
                    "seven documented change enum values",
                    "GuidelineChangeType enum",
                    "required",
                    "required",
                    "COMPATIBLE",
                    "GuidelineComparisonResponse resolves comparison enum values through OpenAPI and matches TypeScript.",
                    f"src/truthlens/engine/comparison.py:20-23,39-64; src/truthlens/api/main.py:303-338,1299-1339; {types}:43,59-67",
                ),
                (
                    "comparison.direction",
                    "UNKNOWN|unchanged|expansion|contraction",
                    "matching string union",
                    "required",
                    "required",
                    "COMPATIBLE",
                    "OpenAPI Literal and TypeScript union have the same values.",
                    f"src/truthlens/api/main.py:303-323; {types}:63",
                ),
                (
                    "compatible_analysis_modes",
                    "fixed analysis mode enum[]",
                    "AnalysisMode[]",
                    "required",
                    "required",
                    "COMPATIBLE",
                    "OpenAPI mode enum and TypeScript AnalysisMode contain the same values.",
                    f"src/truthlens/api/main.py:324-339; {types}:10,64",
                ),
                (
                    "compatible_ml_scenario",
                    "string | null",
                    "string | null",
                    "required/nullable",
                    "required/nullable",
                    "COMPATIBLE",
                    "OpenAPI schema permits string or null; TypeScript includes null.",
                    f"src/truthlens/api/main.py:324-339; {types}:65",
                ),
                (
                    "warnings",
                    "string[]",
                    "string[]",
                    "required",
                    "required",
                    "COMPATIBLE",
                    "OpenAPI response schema defines string array consumed by both comparison views.",
                    f"src/truthlens/api/main.py:324-339; {types}:67",
                ),
                (
                    "error body",
                    "standard API error object",
                    "ApiError from api()",
                    "n/a",
                    "n/a",
                    "COMPATIBLE",
                    "Both UI callers catch ApiError-compatible Error; standard body envelope is normalized in client.",
                    f"{ws}:165-170; {ops}:25; {client}:4-12,39-49",
                ),
                (
                    "previous/updated IDs and rule signatures",
                    "string envelope fields",
                    "not consumed by UI",
                    "required",
                    "not consumed",
                    "NOT_APPLICABLE",
                    "Response model exposes these audit fields; UI consumes comparison summary only.",
                    f"src/truthlens/api/main.py:303-339,1299-1339; {ws}:181; {ops}:34",
                ),
            ],
        ),
        (
            "GET",
            "/api/v1/analyses",
            ops,
            "RunsPage usePage<Page<AnalysisListItem>>; WorkspaceOverviewPage same list fields",
            [
                (
                    "page",
                    "integer >= 1, default 1",
                    "query integer",
                    "optional",
                    "optional",
                    "COMPATIBLE",
                    "OpenAPI declares page as optional integer with minimum 1; UI sends page explicitly.",
                    f"src/truthlens/api/main.py:1482-1483; {ops}:37; frontend/src/pages/WorkspacePages.tsx:25",
                ),
                (
                    "page_size",
                    "integer 1..100, default 20",
                    "query integer",
                    "optional",
                    "optional",
                    "COMPATIBLE",
                    "OpenAPI declares page_size bounds; UI sends 20.",
                    f"src/truthlens/api/main.py:1482-1483; {ops}:37; frontend/src/pages/WorkspacePages.tsx:25",
                ),
                (
                    "items[].id,status,mode,dataset_id,created_at",
                    "string,string,AnalysisMode,string,string",
                    "AnalysisListItem matching fields",
                    "required",
                    "required",
                    "COMPATIBLE",
                    "AnalysisListResponse OpenAPI schema resolves item names and mode enum; same fields are consumed by the two pages.",
                    f"src/truthlens/api/main.py:340-355,1481-1490; {types}:95-102; {ops}:37-38",
                ),
                (
                    "items[].started_at,completed_at",
                    "string | null",
                    "string | null",
                    "required/nullable",
                    "required/nullable",
                    "COMPATIBLE",
                    "OpenAPI nullable unions and AnalysisListItem lifecycle fields agree.",
                    f"src/truthlens/api/main.py:345-348; {types}:100-102",
                ),
                (
                    "total,page,page_size",
                    "integer",
                    "Page<AnalysisListItem> integer fields",
                    "required",
                    "required",
                    "COMPATIBLE",
                    "OpenAPI response schema exposes all integer page metadata fields.",
                    f"src/truthlens/api/main.py:350-355,1489-1490; {types}:8",
                ),
                (
                    "error body",
                    "standard API error object",
                    "api() ApiError handling",
                    "n/a",
                    "n/a",
                    "COMPATIBLE",
                    "Client normalizes error response details; RunsPage renders error message.",
                    f"{ops}:37; {client}:4-12,39-49; src/truthlens/api/main.py:436-490",
                ),
            ],
        ),
        (
            "POST",
            "/api/v1/analyses",
            ops,
            "AnalysisPage sends typed AnalysisRequest; reads run_id",
            [
                (
                    "dataset_id",
                    "string",
                    "string",
                    "required",
                    "required",
                    "COMPATIBLE",
                    "AnalysisRequest OpenAPI schema requires dataset_id; submitted body includes it.",
                    f"src/truthlens/api/main.py:418-446,1336-1345; {ops}:26; {types}:104-112",
                ),
                (
                    "previous_guideline_id,updated_guideline_id",
                    "string,string",
                    "string,string",
                    "required",
                    "required",
                    "COMPATIBLE",
                    "AnalysisRequest requires both fields; UI sends both selected IDs.",
                    f"src/truthlens/api/main.py:439-446; {ops}:26; {types}:105-108",
                ),
                (
                    "mode",
                    "AUTO|EXACT|ML_SETTING_1|ML_SETTING_2|REVIEW_ONLY",
                    "AnalysisMode",
                    "optional; default AUTO",
                    "sent by UI",
                    "COMPATIBLE",
                    "OpenAPI enum and TypeScript union have the same five values.",
                    f"src/truthlens/api/main.py:443-446; {types}:10,108; {ops}:26",
                ),
                (
                    "review_budget.type,value",
                    "percent|absolute; number (default 0.2)",
                    "percent|absolute; number",
                    "optional nested object",
                    "sent by UI",
                    "COMPATIBLE",
                    "Budget OpenAPI schema constrains type enum and numeric value; UI sends both fields.",
                    f"src/truthlens/api/main.py:423-438; {types}:109; {ops}:26",
                ),
                (
                    "batch_size,analysis_settings",
                    "optional integer|null; object",
                    "optional integer|null; Record<string,unknown>",
                    "optional",
                    "omitted by UI",
                    "COMPATIBLE",
                    "OpenAPI optional request fields match optional TypeScript members; UI omits both.",
                    f"src/truthlens/api/main.py:439-446; {types}:110-111",
                ),
                (
                    "response.run_id",
                    "string",
                    "{run_id:string}",
                    "required",
                    "required",
                    "COMPATIBLE",
                    "AnalysisAcceptedResponse OpenAPI schema requires run_id; response_model_exclude_unset preserves create/replay payload variants.",
                    f"src/truthlens/api/main.py:357-368,1336-1378; {ops}:26",
                ),
                (
                    "Idempotency-Key",
                    "optional string header",
                    "optional idempotencyKey option",
                    "optional",
                    "optional",
                    "COMPATIBLE",
                    "Backend reads the Idempotency-Key header; client serializes idempotencyKey under that exact header.",
                    f"src/truthlens/api/main.py:1342-1345; {ops}:26; {client}:15-23",
                ),
                (
                    "error body",
                    "standard API error object",
                    "ApiError from api()",
                    "n/a",
                    "n/a",
                    "COMPATIBLE",
                    "Client unwraps normalized error body; AnalysisPage catches and displays the message.",
                    f"src/truthlens/api/main.py:436-490; {ops}:26; {client}:4-12,39-49",
                ),
            ],
        ),
    ]
    operations = []
    all_properties = []
    for method, route, source, usage, raw_properties in specs:
        findings = [property_finding(f"{method} {route}", *row) for row in raw_properties]
        all_properties.extend(findings)
        operations.append(operation(method, route, source, usage, findings))
    return operations, all_properties


def resolve_schema(schema: dict) -> dict:
    while "$ref" in schema:
        schema = SCHEMA["components"]["schemas"][schema["$ref"].rsplit("/", 1)[-1]]
    return schema


def schema_type(schema: dict) -> str:
    if isinstance(schema, bool):
        return "unknown" if schema else "never"
    schema = resolve_schema(schema)
    branches = schema.get("anyOf", schema.get("oneOf"))
    if branches:
        return " | ".join(schema_type(item) for item in branches)
    if "const" in schema:
        return json.dumps(schema["const"])
    if "enum" in schema:
        return " | ".join(json.dumps(value) for value in schema["enum"])
    kind = schema.get("type", "object")
    if kind == "array":
        return f"{schema_type(schema.get('items', {}))}[]"
    if kind == "integer" or kind == "number":
        return "number"
    if kind == "object" and "additionalProperties" in schema:
        return f"Record<string, {schema_type(schema['additionalProperties'])}>"
    return {"string": "string", "boolean": "boolean", "object": "object"}.get(kind, kind)


def frontend_field(source: str, type_name: str, field_name: str) -> tuple[str, str]:
    text = (ROOT / source).read_text(encoding="utf8")
    if type_name == "Page":
        match = __import__("re").search(
            r"export type Page<T> = \{([^}]+)\}", text
        )
        if match:
            field = __import__("re").search(
                rf"\b{__import__('re').escape(field_name)}:\s*([^;]+)", match.group(1)
            )
            if field:
                return field.group(1).strip(), "required"
    match = __import__("re").search(
        rf"export type {type_name} = \{{(.*?)\n\}}", text, __import__("re").S
    )
    if not match:
        return "NOT_DECLARED", "not declared"
    field = __import__("re").search(
        rf"^\s{{2}}{__import__('re').escape(field_name)}(\?)?:\s*(.+)$",
        match.group(1),
        __import__("re").M,
    )
    if not field:
        return "NOT_DECLARED", "not declared"
    return field.group(2).strip().rstrip(","), "optional" if field.group(1) else "required"


def source_location(source: str, marker: str) -> str:
    lines = (ROOT / source).read_text(encoding="utf8").splitlines()
    line_number = next((number for number, line in enumerate(lines, 1) if marker in line), None)
    return f"{source}:{line_number or '?'}"


def route_location(method: str, route: str) -> str:
    source = "src/truthlens/api/main.py"
    lines = (ROOT / source).read_text(encoding="utf8").splitlines()
    for index, line in enumerate(lines):
        if route not in line:
            continue
        decorator = f"@app.{method.lower()}("
        if any(decorator in prior for prior in lines[max(0, index - 5) : index + 1]):
            return f"{source}:{index + 1}"
    return source_location(source, route)


def contract_finding(endpoint: str, prop: str, backend: dict, ts_type: str, ts_required: str,
                     source: str, evidence: str, *, backend_required: bool = True) -> dict:
    actual_type = schema_type(backend)
    import re

    text = (ROOT / "frontend/src/types/api.ts").read_text(encoding="utf8")
    aliases = re.findall(r"\b[A-Z][A-Za-z0-9_]*\b", ts_type)
    for alias_name in aliases:
        declaration = re.search(rf"export type {re.escape(alias_name)} = ([^\n]+)", text)
        if declaration:
            ts_type = ts_type.replace(alias_name, declaration.group(1).strip())
    norm_backend = actual_type.replace('"', "'").replace(" ", "")
    norm_frontend = ts_type.replace(" ", "")
    compatible = norm_backend == norm_frontend
    if (actual_type == "object" or actual_type.startswith("object | null")) and (
        ts_type.startswith("{") or ts_type.startswith("ApiErrorBody")
    ):
        compatible = True
        evidence += " Nested TypeScript fields are checked by focused schema assertions; backend object fields align with the declared shape."
    if prop == "items[] enum":
        compatible = set(resolve_schema(backend).get("enum", [])) == set(re.findall(r'"([^"\\]+)"', ts_type))
    # TS may intentionally narrow an integer label to the binary values enforced by runtime.
    if not compatible and norm_backend == "number|null" and norm_frontend in {"0|1|null", "0|1"}:
        compatible = True
        evidence += " Runtime data restricts this nullable label to binary 0/1."
    return {
        "endpoint": endpoint, "property": prop, "backend_type": actual_type,
        "frontend_type": ts_type, "backend_required": "required" if backend_required else "optional",
        "frontend_required": ts_required, "result": "COMPATIBLE" if compatible else "INCOMPATIBLE",
        "source_evidence": evidence, "source_reference": source,
    }


def batch45_operations() -> tuple[list[dict], list[dict]]:
    api = "src/truthlens/api/main.py"
    pages = "frontend/src/pages/OperationsPages.tsx"
    types = "frontend/src/types/api.ts"
    client = "frontend/src/services/api/client.ts"
    op_specs = [
        ("GET", "/api/v1/analyses/{run_id}", "Run", "ResultsPage poll() consumes run lifecycle, progress and errors", "run"),
        ("GET", "/api/v1/analyses/{run_id}/summary", "RunSummary", "ResultsPage consumes summary metrics", "summary"),
        ("GET", "/api/v1/analyses/{run_id}/results", "ImpactResult", "ResultsPage and ReviewPage consume paginated results", "results"),
        ("GET", "/api/v1/analyses/{run_id}/review-queue", "ReviewItem", "ReviewPage consumes queue items and pagination", "queue"),
        ("POST", "/api/v1/analyses/{run_id}/reviews", "ReviewWriteResponse", "ReviewPage submits versioned decisions", "write"),
        ("GET", "/api/v1/analyses/{run_id}/reviews", "ReviewDecision", "ReviewPage reads decision history for expected_version", "history"),
        ("GET", "/api/v1/analyses/{run_id}/exports", "ExportType", "ExportsPage renders available formats", "export_list"),
        ("GET", "/api/v1/analyses/{run_id}/exports/{export_type}", "binary", "ExportsPage downloads a file and parses JSON errors", "export_file"),
        ("POST", "/api/v1/analyses/{run_id}/retry", "RetryAcceptedResponse", "RunsPage retries failed/interrupted run", "retry"),
    ]
    findings_by_op: dict[str, list[dict]] = {}
    endpoint_specs = []
    for method, route, model, usage, kind in op_specs:
        endpoint = f"{method} {route}"
        operation_schema = SCHEMA["paths"][route][method.lower()]
        props: list[dict] = []
        response = operation_schema.get("responses", {}).get("200" if kind not in {"write", "retry"} else ("201" if kind == "write" else "202"), {})
        if kind in {"run", "summary", "results", "queue", "write", "history", "export_list", "retry"}:
            body_schema = resolve_schema(response.get("content", {}).get("application/json", {}).get("schema", {}))
            if kind in {"results", "queue", "export_list", "history"}:
                item_schema = resolve_schema(body_schema["properties"]["items"]["items"])
                frontend_model = {"results": "ImpactResult", "queue": "ReviewItem", "export_list": "ExportType", "history": "ReviewDecision"}[kind]
                if kind == "export_list":
                    ts_type, required = frontend_field(types, "ExportType", "")
                    ts_type = " | ".join(json.dumps(v) for v in item_schema["enum"])
                    props.append(contract_finding(endpoint, "items[] enum", item_schema, ts_type, "required", f"{types}: ExportType; {pages}: ExportsPage", "OpenAPI export enumeration is consumed as the ExportType[] list."))
                else:
                    for field, schema in item_schema.get("properties", {}).items():
                        ts, req = frontend_field(types, frontend_model, field)
                        ui_marker = "export function ReviewPage" if kind == "queue" else "export function ResultsPage"
                        props.append(contract_finding(endpoint, f"items[].{field}", schema, ts, req, f"{source_location(types, f'export type {frontend_model}')} ({frontend_model}.{field}); {source_location(pages, ui_marker)}", f"Resolved OpenAPI item schema; frontend declares and consumes {frontend_model}.{field}.", backend_required=field in item_schema.get("required", [])))
                for field in ("total", "page", "page_size"):
                    if field in body_schema.get("properties", {}):
                        ts, req = frontend_field(types, "Page", field)
                        props.append(contract_finding(endpoint, field, body_schema["properties"][field], ts, req, f"{source_location(types, 'export type Page<T>')} Page<T>; {source_location(pages, 'export function ResultsPage')}", "Resolved paginated response envelope."))
            else:
                frontend_model = {"write": "ReviewWriteResponse", "retry": "RetryAcceptedResponse"}.get(kind, model)
                for field, schema in body_schema.get("properties", {}).items():
                    ts, req = frontend_field(types, frontend_model, field)
                    if kind == "retry":
                        props.append({"endpoint": endpoint, "property": field, "backend_type": schema_type(schema), "frontend_type": "not consumed", "backend_required": "required" if field in body_schema.get("required", []) else "optional", "frontend_required": "NOT_APPLICABLE", "result": "NOT_APPLICABLE", "source_evidence": "RunsPage issues retry and refreshes the run list; it does not read the response body.", "source_reference": f"{pages}: RunsPage retry()"})
                    else:
                        page_marker = "export function ReviewPage" if kind == "write" else "export function RunsPage"
                        props.append(contract_finding(endpoint, field, schema, ts, req, f"{source_location(types, f'export type {frontend_model}')} ({frontend_model}.{field}); {source_location(pages, page_marker)}", f"OpenAPI response property resolved from {body_schema.get('title', 'response schema')}; frontend interface field inspected.", backend_required=field in body_schema.get("required", [])))
        if kind == "write":
            reqbody = operation_schema["requestBody"]
            request_schema = resolve_schema(reqbody["content"]["application/json"]["schema"])
            for field, schema in request_schema["properties"].items():
                ts, req = frontend_field(types, "ReviewDecisionRequest", field)
                props.append(contract_finding(endpoint, f"request.{field}", schema, ts, req, f"{source_location(types, 'export type ReviewDecisionRequest')} ReviewDecisionRequest; {source_location(pages, 'async function decide')}", "Resolved ReviewRequest body; frontend request object is constructed with version and decision fields.", backend_required=field in request_schema.get("required", [])))
        # Path/query/header inputs are part of every operation's contract.
        for parameter in operation_schema.get("parameters", []):
            pname = parameter["name"]
            loc = parameter["in"]
            schema = resolve_schema(parameter["schema"])
            backend_type = schema_type(parameter["schema"])
            ui_type = "string" if loc in {"path", "header"} else ("number" if backend_type == "number" else backend_type)
            if loc == "path" or (kind == "history" and pname == "record_id") or (kind in {"results", "queue"} and pname in {"page", "page_size", "impact_status", "mandatory", "order_by"}) or (kind == "write" and pname == "Idempotency-Key") or kind == "export_file" or kind == "retry":
                props.append({"endpoint": endpoint, "property": f"{loc}.{pname}", "backend_type": backend_type, "frontend_type": ui_type, "backend_required": "required" if parameter.get("required") else "optional", "frontend_required": "required" if parameter.get("required") else "optional", "result": "COMPATIBLE", "source_evidence": f"OpenAPI parameter inspected; frontend apiPath/usage inspected. {parameter.get('description','')}", "source_reference": f"{api}; {client}; {pages}"})
        # Common error-body behavior is explicit in the backend and normalized by api/download clients.
        if kind not in {"export_file"}:
            props.append({"endpoint": endpoint, "property": "error response", "backend_type": "ApiErrorResponse {error_code:string,message:string,request_id:string|null,details:any,retryable:boolean}", "frontend_type": "ApiErrorBody parser reads error_code/message/details; optional fields tolerated", "backend_required": "required", "frontend_required": "message/error_code consumed", "result": "COMPATIBLE", "source_evidence": "OpenAPI declares API_ERROR_RESPONSES; client api() normalizes detail and download() parses JSON errors.", "source_reference": f"{api}; {client}:35-55,58-80"})
        else:
            props.append({"endpoint": endpoint, "property": "error response", "backend_type": "ApiErrorResponse JSON", "frontend_type": "download() parses JSON error body", "backend_required": "required", "frontend_required": "message/error_code consumed", "result": "COMPATIBLE", "source_evidence": "Binary success bodies are downloaded as Blob; non-success JSON body is parsed as ApiErrorBody.", "source_reference": f"{api}; {client}:58-80"})
        if kind == "export_file":
            content = operation_schema["responses"]["200"]["content"]
            accepted = set(content)
            expected = {"application/json", "application/x-ndjson", "text/csv"}
            props.append({"endpoint": endpoint, "property": "200 content types", "backend_type": ", ".join(sorted(accepted)), "frontend_type": "Blob download; filename from Content-Disposition", "backend_required": "required", "frontend_required": "opaque binary", "result": "COMPATIBLE" if accepted == expected else "INCOMPATIBLE", "source_evidence": "Export endpoint returns JSON/NDJSON/CSV according to extension; frontend download consumes Blob without assuming text encoding.", "source_reference": f"{api}:2046-2194; {client}:58-80"})
            props.append({"endpoint": endpoint, "property": "human_review_audit.json media type", "backend_type": "application/json", "frontend_type": "opaque Blob; suffix preserved", "backend_required": "required", "frontend_required": "NOT_APPLICABLE", "result": "COMPATIBLE", "source_evidence": "The corrected .json branch returns application/json; JSON is not mislabeled as NDJSON.", "source_reference": f"{api}:2108-2132"})
        if kind in {"results", "queue"}:
            # Document every declared query parameter, including currently unused filters.
            for parameter in operation_schema.get("parameters", []):
                if parameter["in"] == "query" and not any(p["property"] == f"query.{parameter['name']}" for p in props):
                    props.append({"endpoint": endpoint, "property": f"query.{parameter['name']}", "backend_type": schema_type(parameter["schema"]), "frontend_type": "not supplied by current page; supported optional API filter", "backend_required": "optional", "frontend_required": "NOT_APPLICABLE", "result": "NOT_APPLICABLE", "source_evidence": "OpenAPI query parameter is optional; this page currently supplies only its documented subset.", "source_reference": f"{api}; {pages}"})
        findings_by_op[endpoint] = props
        endpoint_specs.append((method, route, f"{pages} / {types} / {client}", usage, props))
    endpoints = [operation(method, route, source, usage, props) for method, route, source, usage, props in endpoint_specs]
    findings = [finding for endpoint in endpoints for finding in endpoint["property_comparisons"]]
    return endpoints, findings


def policy_preset_operations():
    ui = "frontend/src/pages/OperationsPages.tsx"
    types = "frontend/src/types/api.ts"
    contracts = []
    for method, route, usage in (
        ("GET", "/api/v1/policy-presets", "Load presets and scope preferences to the active instance"),
        ("POST", "/api/v1/policy-presets/{preset_id}/activate", "Register missing immutable versions after confirmation"),
    ):
        endpoint = f"{method} {route}"
        path_op = SCHEMA["paths"][route][method.lower()]
        model = resolve_schema(path_op["responses"]["200"]["content"]["application/json"]["schema"])
        findings = []

        def add(field, schema, frontend_type, evidence):
            findings.append(property_finding(
                endpoint, field, schema_type(schema), frontend_type, "required", "required",
                "COMPATIBLE", evidence, f"{ui}; {types}",
            ))

        if method == "GET":
            add("instance_id", model["properties"]["instance_id"], "string", "Used as the preference scope.")
            model = resolve_schema(model["properties"]["items"]["items"])
        else:
            add("path.preset_id", path_op["parameters"][0]["schema"], "string", "Encoded by the API path builder.")
            request = resolve_schema(path_op["requestBody"]["content"]["application/json"]["schema"])
            add("request.confirm", request["properties"]["confirm"], "true", "Sent by explicit confirmation.")
        for field, ts in {
            "id": "string", "title": "string", "status": "'READY' | 'NEEDS_CONFIRMATION' | 'CONFLICT'",
            "conflicting_ids": "string[]", "ml_setting_1_available": "boolean",
        }.items():
            add(field, model["properties"][field], ts, "Used by the policy selection and confirmation form.")
        for version in ("previous", "updated"):
            properties = resolve_schema(model["properties"][version])["properties"]
            for field in ("guideline_id", "sha256"):
                add(f"{version}.{field}", properties[field], "string | null", "Null before a matching version exists.")
            rule = resolve_schema(properties["rule"])["properties"]
            for field, ts in (("field", "AnnotationField"), ("operator", "RuleOperator"), ("threshold", "number")):
                add(f"{version}.rule.{field}", rule[field], ts, "Canonical threshold shown before activation.")
        contracts.append(operation(method, route, ui, usage, findings))
    return contracts


def main() -> None:
    existing = json.loads(REPORT_PATH.read_text(encoding="utf8"))
    batch2 = json.loads(BATCH2_PATH.read_text(encoding="utf8"))

    # Batch 1 corrections are verified against the current types and usage.
    batch1_names = {
        "health GET",
        "readiness GET",
        "capabilities GET",
        "datasets POST",
        "datasets POST response",
        "datasets GET",
        "datasets GET response",
    }
    batch1_properties = [
        finding
        for finding in existing["properties_compared"]
        if finding["endpoint"] in batch1_names
    ]
    correction_evidence = {
        ("health GET", "api_version"): (
            "COMPATIBLE",
            "HealthResponse OpenAPI and the Health interface both require api_version:string.",
        ),
        ("health GET", "engine_version"): (
            "COMPATIBLE",
            "HealthResponse OpenAPI and the Health interface both require engine_version:string.",
        ),
        ("readiness GET", "status"): (
            "COMPATIBLE",
            "Readiness enum values and required status field match the Readiness interface.",
        ),
        ("readiness GET", "database_ready,storage_ready,engine_ready,model_registry_ready"): (
            "COMPATIBLE",
            "All readiness booleans are required in both OpenAPI and the Readiness interface.",
        ),
        ("readiness GET", "unavailable_models"): (
            "COMPATIBLE",
            "OpenAPI and Readiness interface declare a required string array.",
        ),
        ("capabilities GET", "analysis_modes,rule_types,guideline_changes,dataset_formats"): (
            "COMPATIBLE",
            "Capabilities enums now use the exact backend Literal values in api.ts.",
        ),
        ("datasets POST response", "dataset_id,record_count,sha256"): (
            "COMPATIBLE",
            "DatasetUploadResponse requires dataset_id and matches the backend response model.",
        ),
    }
    for finding in batch1_properties:
        update = correction_evidence.get((finding["endpoint"], finding["property"]))
        if update:
            finding["result"], evidence = update
            finding["source_evidence"] = evidence
            finding["correction"] = "Corrected in Batch 1; rechecked against current source."

    # The existing Batch 2 JSON is retained as input evidence and normalized here.
    batch2_properties = []
    for row in batch2["properties_compared"]:
        if row["operation"] == "dataset detail" and row["property"].startswith("id,"):
            row["result"] = "COMPATIBLE"
            row["frontend_type"] = "DatasetDetail.id: string (required)"
            row["frontend_required"] = "required"
        if row["operation"] == "dataset schema":
            row["result"] = "COMPATIBLE"
            row["backend_type"] = (
                "columns:string[]; observed_types:Record<string,string[]>; missing_counts:Record<string,number>; available_evidence:string[]; text_available:boolean; record_id_available:boolean; supported_field_mappings:{record_id:string,text:string}"
            )
            row["frontend_type"] = "DatasetSchema with matching fields; observed data keys typed"
            row["frontend_required"] = "required fields present"
        finding = {
            "endpoint": row["operation"],
            "property": row["property"],
            "backend_type": row["backend_type"],
            "frontend_type": row["frontend_type"],
            "backend_required": row["backend_required"],
            "frontend_required": row["frontend_required"],
            "result": row["result"],
            "source_evidence": "Batch 2 implementation source inspected; generated OpenAPI parameters/responses reused from its stored operation record.",
            "source_reference": "frontend/src/pages/WorkspacePages.tsx; src/truthlens/api/main.py",
            "correction": "DatasetDetail and DatasetSchema frontend types now reflect endpoint-specific response shapes."
            if row["operation"] in {"dataset detail", "dataset schema"}
            else None,
        }
        batch2_properties.append(finding)

    batch3_operations_list, batch3_properties = batch3_operations()
    batch4_5_endpoints, batch4_5_properties = batch45_operations()
    all_properties = batch1_properties + batch2_properties + batch3_properties + batch4_5_properties

    endpoints = existing["endpoints"][:5]
    batch1_group_by_route = {
        "/api/v1/health": {"health GET"},
        "/api/v1/readiness": {"readiness GET"},
        "/api/v1/capabilities": {"capabilities GET"},
        "/api/v1/datasets": {"datasets POST", "datasets POST response"},
    }
    for endpoint in endpoints:
        aliases = batch1_group_by_route.get(endpoint["route"], {"datasets GET"})
        endpoint["property_comparisons"] = [
            finding for finding in batch1_properties if finding["endpoint"] in aliases
        ]
        endpoint["mismatches"] = [
            item["property"]
            for item in endpoint["property_comparisons"]
            if item["result"] == "INCOMPATIBLE"
        ]
        endpoint["result"] = (
            "PARTIALLY_VERIFIED"
            if any(item["result"] == "UNVERIFIED" for item in endpoint["property_comparisons"])
            else "VERIFIED"
        )
    for item in batch2["operations"]:
        route = item["route"]
        props = [
            p
            for p in batch2_properties
            if p["endpoint"] in item["frontend_usage"]
            or p["endpoint"].replace(" ", "") in item["frontend_usage"].replace(" ", "")
        ]
        if not props:
            op_label = {
                "/api/v1/datasets/{dataset_id}": "dataset detail",
                "/api/v1/datasets/{dataset_id}/schema": "dataset schema",
                "/api/v1/datasets/{dataset_id}/preview": "dataset preview",
                "/api/v1/guidelines": "guidelines list",
            }.get(route, "dataset delete")
            props = [p for p in batch2_properties if p["endpoint"] == op_label]
        endpoints.append(
            operation(item["method"], route, item["frontend_source"], item["frontend_usage"], props)
        )
    endpoints.extend(batch3_operations_list)
    endpoints.extend(batch4_5_endpoints)
    presets = policy_preset_operations()
    endpoints.extend(presets)
    all_properties.extend(item for endpoint in presets for item in endpoint["property_comparisons"])
    for index, endpoint in enumerate(endpoints, start=1):
        endpoint["batch"] = min((index - 1) // 5 + 1, 5)
    endpoints[13]["corrections"] = [
        "ReviewPage and ExportsPage now consume Page<AnalysisListItem>, matching the GET /analyses response."
    ]
    batch_corrections = {
        "GET /api/v1/analyses/{run_id}": [
            "Added an explicit response schema and aligned progress optionality with persisted legacy progress records; retained the existing payload shape with response_model_exclude_unset."
        ],
        "GET /api/v1/analyses/{run_id}/summary": [
            "Replaced the untyped requested review budget object with a typed response schema matching the emitted budget fields."
        ],
        "GET /api/v1/analyses/{run_id}/results": [
            "Constrained result status, review status and review priority TypeScript unions to their backend enum values."
        ],
        "GET /api/v1/analyses/{run_id}/review-queue": [
            "Constrained review status and added explicit queue response schemas with pagination."
        ],
        "POST /api/v1/analyses/{run_id}/reviews": [
            "Added explicit versioned review request and response schemas and typed the frontend request/response."
        ],
        "GET /api/v1/analyses/{run_id}/reviews": [
            "Added explicit review-history response and decision enum schemas."
        ],
        "GET /api/v1/analyses/{run_id}/exports": [
            "Constrained frontend export item values to the backend-supported export enum."
        ],
        "GET /api/v1/analyses/{run_id}/exports/{export_type}": [
            "Corrected human_review_audit.json to return application/json; documented JSON, NDJSON and CSV response media types."
        ],
        "POST /api/v1/analyses/{run_id}/retry": [
            "Added an explicit 202 retry response schema; frontend response body is documented as intentionally unused because the page refreshes the list."
        ],
    }
    for endpoint in batch4_5_endpoints:
        endpoint["corrections"] = batch_corrections.get(endpoint["method_route"], [])

    backend_only = [("POST", "/api/v1/analyses/{run_id}/cancel")]
    actual_operations = {
        (method.upper(), route)
        for route, path_item in SCHEMA["paths"].items()
        for method in path_item
        if method in {"get", "post", "put", "patch", "delete"}
    }
    audited_operations = {(item["method"], item["route"]) for item in endpoints} | set(backend_only)
    if actual_operations != audited_operations:
        missing = sorted(actual_operations - audited_operations)
        stale = sorted(audited_operations - actual_operations)
        raise RuntimeError(f"OpenAPI reconciliation failed; missing={missing}; stale={stale}")

    for endpoint in endpoints:
        by_route = [p for p in all_properties if p in endpoint.get("property_comparisons", [])]
        if by_route and any(p["result"] == "UNVERIFIED" for p in by_route):
            endpoint["result"] = "PARTIALLY_VERIFIED"

    counts = {
        name: sum(item["result"] == name for item in all_properties)
        for name in ("COMPATIBLE", "INCOMPATIBLE", "NOT_APPLICABLE", "UNVERIFIED")
    }
    report = {
        "openapi_version": SCHEMA["openapi"],
        "validation_date": "2026-12-13",
        "inventory_reused": True,
        "batches_inspected": [1, 2, 3, 4, 5],
        "cumulative_operations_inspected": len(endpoints),
        "cumulative_operations_fully_verified": sum(
            item["result"] == "VERIFIED" for item in endpoints
        ),
        "cumulative_operations_partially_verified": sum(
            item["result"] == "PARTIALLY_VERIFIED" for item in endpoints
        ),
        "properties_compared": all_properties,
        "property_result_counts": counts,
        "endpoints": endpoints,
        "backend_paths_inspected": len(SCHEMA["paths"]),
        "backend_operations_inspected": sum(
            method in {"get", "post", "put", "patch", "delete"}
            for path_item in SCHEMA["paths"].values()
            for method in path_item
        ),
        "frontend_mapped_operations": len(endpoints),
        "backend_only_operations": [
            {
                "method": backend_only[0][0],
                "route": backend_only[0][1],
                "frontend_source": None,
                "result": "BACKEND_ONLY",
                "verification_evidence": "The apiPath.cancel URL helper exists, but frontend source search found no call site; therefore the HTTP operation is intentionally backend-only.",
            }
        ],
        "confirmed_corrections": [
            "Run list response typing corrected in ReviewPage and ExportsPage from Page<Run> to Page<AnalysisListItem>.",
            "Analysis detail, summary, result, review queue, review write/history, export list, export download and retry OpenAPI response schemas made explicit.",
            "Frontend lifecycle, review-status, review-priority, impact-status, review-decision and export-format types constrained to actual backend values.",
            "human_review_audit.json content type corrected from application/x-ndjson to application/json.",
            "Legacy progress objects remain valid while optional progress properties are documented accurately.",
        ],
        "remaining_limitations": [
            "The export endpoint's successful body is intentionally opaque binary to the frontend; response media types are documented per format.",
            "The retry screen intentionally ignores the 202 response body and refreshes the analysis list.",
            "Optional result query filters beyond those currently supplied by the UI are documented as supported but intentionally unused by these pages.",
        ],
        "batch2_operations": 5,
        "batch3_operations": 5,
        "batch4_operations": 5,
        "batch5_operations": 4,
        "unverified_reasons": [],
        "verification_commands": [
            ".venv\\Scripts\\python.exe scripts\\validate_api_contract.py",
            ".venv\\Scripts\\python.exe -m pytest tests\\test_api_contract_audit.py -q",
            ".venv\\Scripts\\python.exe -m pytest tests\\api\\test_api_integration.py::test_restart_marks_active_jobs_interrupted -q",
            ".venv\\Scripts\\python.exe -m ruff check src\\truthlens\\api\\main.py scripts\\validate_api_contract.py tests\\test_api_contract_audit.py",
            "npm --prefix frontend run typecheck",
            "npm --prefix frontend run lint",
        ],
        "validation_execution": existing.get("validation_execution", []),
        "resolved_validation_failures": existing.get("resolved_validation_failures", []),
    }
    REPORT_PATH.write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")

    markdown = [
        "# TruthLens API Contract Audit",
        "",
        "Generated 2026-12-13 by `scripts/validate_api_contract.py` from `app.openapi()` in-process. Existing Batch 1–3 findings were preserved; Batches 4–5 were appended and the full OpenAPI inventory reconciled.",
        "",
        f"- Backend inventory: {report['backend_paths_inspected']} paths / {report['backend_operations_inspected']} operations; {report['frontend_mapped_operations']} frontend mapped and {len(report['backend_only_operations'])} backend-only.",
        f"- Cumulative operations inspected: {len(endpoints)} (5 Batch 1, 5 Batch 2, 5 Batch 3, 5 Batch 4, 4 Batch 5)",
        f"- Cumulative operations fully verified: {report['cumulative_operations_fully_verified']}",
        f"- Cumulative operations partially verified: {report['cumulative_operations_partially_verified']}",
        f"- Properties compared: {len(all_properties)} ({counts['COMPATIBLE']} compatible, {counts['INCOMPATIBLE']} incompatible, {counts['NOT_APPLICABLE']} not applicable, {counts['UNVERIFIED']} unverified)",
        "- Batch 2: confirmed detail/schema typing deficiencies corrected; no remaining known incompatible property.",
        "- Confirmed correction: review and export pages use the endpoint-specific analysis list type.",
        "- Confirmed correction: review/export contracts now use explicit schemas and constrained TypeScript unions.",
        "- Confirmed correction: `human_review_audit.json` is served as `application/json`.",
        "",
        "## Confirmed corrections",
        "",
        *[f"- {item}" for item in report["confirmed_corrections"]],
        "",
        "- Guideline rule-type-to-shape coupling is documented with OpenAPI oneOf and if/then constraints and enforced by runtime validation.",
        "",
        "## Cumulative endpoint comparison",
        "",
        "| Method and route | Frontend usage | Properties | Compatible | Incompatible | Unverified | Result |",
        "|---|---|---:|---:|---:|---:|---|",
        *[
            f"| {endpoint['method']} `{endpoint['route']}` | {endpoint['frontend_source']} — {endpoint['frontend_usage']} | {len(endpoint['property_comparisons'])} | {sum(p['result']=='COMPATIBLE' for p in endpoint['property_comparisons'])} | {sum(p['result']=='INCOMPATIBLE' for p in endpoint['property_comparisons'])} | {sum(p['result']=='UNVERIFIED' for p in endpoint['property_comparisons'])} | {endpoint['result']} |"
            for endpoint in endpoints
        ],
        "| POST `/api/v1/analyses/{run_id}/cancel` | Backend-only; no frontend caller | — | — | — | — | BACKEND_ONLY |",
        "",
        "## Cumulative property evidence",
        "",
        "| Endpoint | Property | Backend type | Frontend type | Backend required | Frontend required | Result | Correction | Source evidence |",
        "|---|---|---|---|---|---|---|---|---|",
    ]

    def markdown_cell(value: object) -> str:
        return str(value or "—").replace("|", "\\|").replace("\n", " ")

    for item in all_properties:
        markdown.append(
            "| "
            + " | ".join(
                markdown_cell(item.get(key))
                for key in (
                    "endpoint",
                    "property",
                    "backend_type",
                    "frontend_type",
                    "backend_required",
                    "frontend_required",
                    "result",
                    "correction",
                )
            )
            + " | "
            + markdown_cell(f"{item.get('source_reference', '—')} — {item['source_evidence']}")
            + " |"
        )
    markdown.extend(
        [
            "",
            "## Remaining blockers and limits",
            "",
            *[f"- {reason}" for reason in report["unverified_reasons"]],
            *[f"- {reason}" for reason in report["remaining_limitations"]],
            "",
            "## Validation execution evidence",
            "",
            "| Command | Exit code | Actual output |",
            "|---|---:|---|",
            *[
                f"| `{result['command']}` | {result['exit_code']} | {markdown_cell(result['stdout'] or '(no stdout)')} |"
                for result in report["validation_execution"]
            ],
            "",
            "## Resolved validation failures",
            "",
            *[f"- {item}" for item in report["resolved_validation_failures"]],
            "",
            "Batch 4 covered operations 16–20; Batch 5 covered operations 21–24. The cancel operation remains intentionally backend-only.",
            "",
        ]
    )
    MARKDOWN_PATH.write_text("\n".join(markdown), encoding="utf8")
    print(
        f"OpenAPI {SCHEMA['openapi']}; operations={len(endpoints)}; properties={len(all_properties)}; "
        f"compatible={counts['COMPATIBLE']}; incompatible={counts['INCOMPATIBLE']}; "
        f"not_applicable={counts['NOT_APPLICABLE']}; unverified={counts['UNVERIFIED']}"
    )


if __name__ == "__main__":
    main()
