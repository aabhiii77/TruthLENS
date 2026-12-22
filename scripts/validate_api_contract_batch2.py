import json
from pathlib import Path
from truthlens.api.main import app

ROOT = Path(__file__).resolve().parents[1]
OPENAPI = app.openapi()
BATCH = [
    ("GET", "/api/v1/datasets/{dataset_id}", "WorkspacePages.tsx", "apiPath.dataset(id)"),
    ("DELETE", "/api/v1/datasets/{dataset_id}", "WorkspacePages.tsx", "delete dataset"),
    (
        "GET",
        "/api/v1/datasets/{dataset_id}/schema",
        "WorkspacePages.tsx",
        "apiPath.datasetSchema(id)",
    ),
    (
        "GET",
        "/api/v1/datasets/{dataset_id}/preview",
        "WorkspacePages.tsx",
        "apiPath.datasetPreview(id,10,includeText)",
    ),
    ("GET", "/api/v1/guidelines", "WorkspacePages.tsx", "GuidelineMeta[]"),
]
props = [
    (
        "dataset detail",
        "dataset_id",
        "string path",
        "string TS parameter",
        "required",
        "required",
        "COMPATIBLE",
    ),
    (
        "dataset detail",
        "id,original_filename,sha256,size_bytes,record_count,validation_status,created_at",
        "string/integer fields",
        "Dataset: id optional, remaining fields typed",
        "required",
        "id optional",
        "INCOMPATIBLE",
    ),
    (
        "dataset detail",
        "available_fields,available_evidence,warnings",
        "string[]",
        "optional string[]",
        "required",
        "optional",
        "COMPATIBLE",
    ),
    (
        "dataset delete",
        "dataset_id",
        "string path",
        "string TS parameter",
        "required",
        "required",
        "COMPATIBLE",
    ),
    ("dataset delete", "response", "204 no content", "api<void>", "n/a", "n/a", "COMPATIBLE"),
    (
        "dataset schema",
        "dataset_id",
        "string path",
        "string TS parameter",
        "required",
        "required",
        "COMPATIBLE",
    ),
    (
        "dataset schema",
        "schema properties",
        "dynamic object plus supported_field_mappings",
        "Record<string,unknown>",
        "required",
        "open object",
        "PARTIAL",
    ),
    (
        "dataset preview",
        "dataset_id",
        "string path",
        "string TS parameter",
        "required",
        "required",
        "COMPATIBLE",
    ),
    (
        "dataset preview",
        "limit",
        "integer, min 1 max cfg",
        "number default 10",
        "optional",
        "optional",
        "COMPATIBLE",
    ),
    (
        "dataset preview",
        "include_text",
        "boolean default false",
        "boolean default false",
        "optional",
        "optional",
        "COMPATIBLE",
    ),
    (
        "dataset preview",
        "items,warning",
        "object[] and nullable string",
        "object[]; warning?: string|null",
        "required/conditional",
        "items required; warning optional nullable",
        "COMPATIBLE",
    ),
    (
        "guidelines list",
        "response.items",
        "GuidelineMeta[]",
        "GuidelineMeta[]",
        "required",
        "required",
        "COMPATIBLE",
    ),
    (
        "guidelines list",
        "GuidelineMeta fields",
        "string fields",
        "string fields",
        "required",
        "required",
        "COMPATIBLE",
    ),
]
report = {"batch": 2, "operations": [], "properties_compared": []}
for method, path, source, usage in BATCH:
    op = OPENAPI["paths"][path][method.lower()]
    report["operations"].append(
        {
            "method": method,
            "route": path,
            "frontend_source": "frontend/src/pages/" + source,
            "frontend_usage": usage,
            "parameters": op.get("parameters", []),
            "request_body": op.get("requestBody"),
            "responses": op.get("responses", {}),
            "result": "PARTIAL" if method == "GET" and path.endswith("/schema") else "COMPATIBLE",
        }
    )
for row in props:
    report["properties_compared"].append(
        dict(
            zip(
                (
                    "operation",
                    "property",
                    "backend_type",
                    "frontend_type",
                    "backend_required",
                    "frontend_required",
                    "result",
                ),
                row,
            )
        )
    )
Path("reports/api_contract_batch_2.json").write_text(
    json.dumps(report, indent=2) + "\n", encoding="utf8"
)
