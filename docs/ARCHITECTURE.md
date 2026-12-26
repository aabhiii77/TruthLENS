# DataPrecept architecture

DataPrecept accepts structured records, compares two declarative guideline versions, applies exact numerical rules where required aggregate scores exist, and otherwise can prioritize human review using eligible local model artifacts. Proposals include evidence. A reviewer must approve or assign each exported change.

```mermaid
flowchart LR
  User[Local operator] --> SDK[Python SDK]
  User --> CLI[DataPrecept CLI]
  User --> Web[React / Vite UI]
  SDK --> Schema[Record and guideline validation]
  CLI --> Schema
  Web --> API[FastAPI loopback API]
  API --> Engine[Impact orchestration]
  SDK --> Exact[Exact rule evaluator]
  SDK --> Engine
  Engine --> Exact
  Engine --> Router[Evidence and mode router]
  Router --> Unresolved[Abstention for unsupported or incomplete evidence]
  Router --> Models[Trusted local model registry]
  Exact --> Results[Evidence, review queue, proposals]
  Models --> Results
  API --> Store[SQLite and local files]
  Results --> Store
  Unresolved --> Review
  Results --> Review[Human decision workflow]
  Review --> Export[Approved patch export]
```

## Components

- Dataset ingestion/validation: `truthlens.datasets` and `truthlens.engine.schema` accept local JSONL and CSV. Hugging Face access is an optional extra and is only used by the bounded dataset audit.
- Guideline registry/comparison: `truthlens.guidelines` validates JSON rule definitions; `truthlens.engine.comparison` determines supported relationships.
- Exact evaluation: `truthlens.guidelines.evaluator` and `truthlens.engine.detector` evaluate aggregate score evidence deterministically.
- ML inference: `truthlens.engine.registry` verifies a trusted local run manifest and artifact hashes before joblib deserialization; A03 Setting 2 remains withheld.
- Unified impact analysis: `truthlens.engine.service` applies routing, prioritization, evidence generation, and proposal creation.
- Review and export: FastAPI persists human decisions with version history and exports only approved migration patches.
- Persistence/API: SQLite and controlled local files behind FastAPI. The default API is unauthenticated and loopback-only. The separate shared workspace adds authenticated tenant stores, indexed results and durable jobs.
- Python SDK and CLI: SDK functions wrap existing validators/evaluators and delegate model modes to the Phase 5 service; `truthlens.command` is a thin `argparse` interface.
- Frontend: React and TypeScript call the local API through the Vite `/api` proxy.

## Trust and scope boundaries

Package resources contain small rule/config metadata only. Civil Comments samples, SQLite data, model artifacts, predictions, and reviewer records are excluded from package distributions. Model artifact paths must be explicitly trusted; checksums guard file integrity but do not establish that an arbitrary pickle is safe. No models are bundled or downloaded. Controlled numerical transitions do not validate semantic annotation migration.

Review decision and history changes use the API transaction boundary. The engine records missing evidence and unsupported changes as unresolved and can queue mandatory review. Budget allocation keeps ranks from different models separate.

## Compatibility with existing installations

| Surface | Established interface |
|---|---|
| Python and automation | `truthlens-dataset-impact` distribution, `truthlens` import and exception types, `truthlens` command. `dataprecept` runs the same CLI. SDK result filenames and default CLI output directory retain their established names. |
| HTTP | Existing paths, request and response shapes and `X-TruthLENS-Workspace` header. New web export filenames use the DataPrecept name. |
| Configuration and storage | `TRUTHLENS_*` variables, existing default platform directories, original upload bytes, database names and records, existing audit entries and artifact identities. |
| Browser | Established local-storage keys keep saved per-workspace policy preferences available on the same origin. |
| Research and release | Experimental policy provenance, scientific evidence, previously shipped releases, approved manifests and their hashes carry the original names. |
