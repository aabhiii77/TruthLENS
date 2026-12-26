# DataPrecept

**Dataset Governance & Policy Intelligence**

DataPrecept helps teams identify, review and manage dataset changes when labeling policies evolve. Dataset maintainers, annotation leads and ML engineers can verify supported numerical rule changes, prioritize review and export changes a reviewer approved.

For example, lowering a toxicity cutoff from **0.50 to 0.30** changes the label for a record scored **0.40** from 0 to 1. A record scored **0.80** stays at 1. Try both cases with the [included two-row dataset](examples/sample_dataset.csv) and the [walkthrough](docs/DEMONSTRATION_GUIDE.md).

## What you can do

- Upload and validate CSV or JSONL. Use a policy preset or register a supported rule and its version.
- Run exact threshold and supported AND/OR comparisons using recorded annotation scores. Cases without sufficient evidence can abstain.
- Rank candidates for review with an eligible local model. Rankings are uncalibrated review priorities and provide no proof that a label is wrong.
- Inspect results, save an approval or rejection, and download an approved CSV patch. The original dataset stays intact.
- Use the browser workspace, Python SDK or CLI. The exact SDK and CLI have no third-party runtime dependencies.

## Architecture and stack

```mermaid
flowchart LR
    UI["React / TypeScript"] --> API["FastAPI"]
    API --> Engine["Python analysis engine"]
    SDK["SDK / CLI"] --> Engine
    Engine --> Exact["Exact rule evaluator"]
    Engine --> Rank["Optional local ML ranking"]
    Exact --> Evidence["Results and evidence"]
    Rank --> Evidence
    API <--> Store["SQLite and local artifacts"]
    Evidence --> Review["Human review"]
    Review --> Patch["Approved CSV patch"]
```

Vite builds the frontend. FastAPI and Pydantic validate requests. Standalone and shared modes use indexed results and durable SQLite jobs. The optional NLP path uses scikit-learn. A bounded worker can resume exact jobs from a valid checkpoint. [Architecture](docs/ARCHITECTURE.md) · [Deployment modes](docs/DEPLOYMENT_GUIDE.md)

## ML methodology and verified results

The model study used word unigram and bigram TF-IDF with logistic regression, Complement Naive Bayes and LinearSVC. Vocabulary and estimators were fit on training records. Setting 1 uses text. Setting 2 can also use a previous label tied to the matching policy version. Candidates are compared at the same review budget against baselines with matching inputs. Eligibility is limited to supported rule pairs with separately provisioned trusted artifacts. [Model card](docs/MODEL_CARD.md) · [Dataset card](docs/DATASET_CARD.md)

| Verification | Observed result |
|---|---|
| Exact rule consistency | 5,000 rule outcomes on 1,000 Civil Comments validation records, with zero disagreements against the independent rule reference. |
| A01 Setting 1 validation | Average precision 0.1141 vs. 0.0810 for the length baseline. At 200 reviews, the ranker found 25 of 62 affected records and missed 37. The paired interval for the gain includes zero. |
| A02 Setting 2 validation | Average precision 0.5760 vs. 0.4429 for the previous-label baseline. Both found all 62 affected records at 200 reviews. |
| Historical exact CSV workload | 10 million short rows on one Windows host, with a separate API and worker. Analysis and indexing took 1,551.54 s at 6,445 rows/s. The sampled first and deep pages took 309 ms and 1,224 ms. |
| Historical exact JSONL workload | 1 million rows on one Windows host with independent result verification. |

A01 and A02 share affected records. The scale runs used experimental limits and short engineering fixtures. The CSV run used about 21.3 GB of storage. The default configuration limits uploads to 50,000 rows and 25 MiB. There is no measured distributed capacity or fresh large-load result for the final security revision. [Aggregate validation metrics](reports/STAGE_E_VALIDATION_METRICS.csv)

## Run the exact example from source

From a source checkout with CPython 3.14 and uv, run in PowerShell:

```powershell
uv sync --locked
uv run --locked dataprecept validate examples/sample_dataset.csv
$out = Join-Path $env:TEMP ("dataprecept-demo-" + [guid]::NewGuid())
uv run --locked dataprecept analyze examples/sample_dataset.csv --previous examples/guideline_previous.json --updated examples/guideline_updated.json --mode EXACT --output-dir $out
```

Expect one affected record, one unaffected record and one proposal that requires approval. The example uses authored data and runs without the Civil Comments dataset or trained models. [Python SDK](docs/PYTHON_SDK.md) · [CLI reference](docs/CLI_REFERENCE.md)

## Run the standalone website

Install CPython 3.14, uv, Node.js 24 and npm. From the source root:

```powershell
uv sync --locked --extra api
npm --prefix frontend ci
```

Start the API and frontend in separate terminals from the source root:

```powershell
uv run --no-sync dataprecept serve --host 127.0.0.1 --port 8000
```

```powershell
npm --prefix frontend run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Open the [local website](http://127.0.0.1:5173/) and choose **Open dashboard**. The standalone dashboard is ready to use without an account, token or workspace setup. Upload the authored CSV, choose **Toxicity threshold expansion** and start the analysis. Inspect the 0.40 record in **Review results**, save an approval and download the approved CSV. [Step-by-step demo](docs/DEMONSTRATION_GUIDE.md)

The standalone backend uses streaming upload validation, indexed results and durable jobs with the standard 50,000-row and 25 MiB limits. Larger isolated runs and trusted local ML artifacts can be configured separately. The shared enterprise deployment uses its own authenticated frontend build. [Local setup](docs/LOCAL_DEPLOYMENT.md) · [Enterprise deployment](docs/DEPLOYMENT_GUIDE.md)

## Compatibility with TruthLENS

DataPrecept is the new name for TruthLENS. Existing `truthlens` commands and Python imports, the `truthlens-dataset-impact` distribution, `TRUTHLENS_*` settings and default storage paths keep their established names. Open your existing storage directory as before. New web export filenames start with `dataprecept-`. The API routes and export formats are unchanged. [Architecture and compatibility](docs/ARCHITECTURE.md)

## Security and limitations

The default API is a single-operator loopback service. The separate shared-workspace mode provides expiring credentials, role checks, workspace isolation, storage admission, integrity verification and audit logging. Its local HTTPS workflow and restart recovery were exercised with disposable data. Public deployment still requires site-specific identity, TLS, host protections, backups and operational verification.

Exact analysis covers supported declarative numerical changes. Genuine semantic changes, external model generalization and subgroup fairness remain unvalidated. Some policy pairs have no eligible model. Training data, model binaries and private operational records are excluded from the source tree. [Security policy](SECURITY.md) · [Model limitations](docs/MODEL_CARD.md)

## Tests and license

With the development extras and frontend dependencies installed:

```powershell
uv run --no-sync python -m pytest -q -m "not research_artifacts"
uv run --no-sync python -m ruff check src tests scripts
npm --prefix frontend run typecheck
npm --prefix frontend run lint
npm --prefix frontend test
npm --prefix frontend run build
```

Tests marked `research_artifacts` require separately held evidence. Workflow definitions cover locked dependencies, software and security checks, the frontend build and Python package inspection. [Verification workflow](.github/workflows/ci.yml) · [Security workflow](.github/workflows/security.yml)

The original project, now called DataPrecept, is licensed under the [MIT License](LICENSE), copyright 2026 Abhishek Kumar Pandey. Third-party components keep their own terms. [Third-party notices](THIRD_PARTY_NOTICES.md)
