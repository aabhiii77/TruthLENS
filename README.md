# TruthLENS

TruthLENS shows which dataset labels would change under a revised annotation policy. It gives dataset maintainers, annotation leads and ML engineers a way to verify numerical rule changes, prioritize review when evidence is incomplete, and export changes that a human approved.

For example, lowering a toxicity cutoff from **0.50 to 0.30** changes the label for a record scored **0.40** from 0 to 1. A record scored **0.80** stays at 1. Try both cases with the [included two-row dataset](examples/sample_dataset.csv) and the [four-minute walkthrough](reports/H5_PORTFOLIO_DEMO_GUIDE.md).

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

Vite builds the frontend. FastAPI and Pydantic validate requests, and the shared workspace uses indexed results and durable SQLite jobs. The optional NLP path uses scikit-learn. A bounded worker can resume exact jobs from a valid checkpoint. [Architecture](docs/ARCHITECTURE.md) · [Deployment modes](docs/DEPLOYMENT_GUIDE.md)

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
uv run --locked truthlens validate examples/sample_dataset.csv
$out = Join-Path $env:TEMP ("truthlens-demo-" + [guid]::NewGuid())
uv run --locked truthlens analyze examples/sample_dataset.csv --previous examples/guideline_previous.json --updated examples/guideline_updated.json --mode EXACT --output-dir $out
```

Expect one affected record, one unaffected record and one proposal that requires approval. The example uses authored data and runs without the Civil Comments dataset or trained models. [Python SDK](docs/PYTHON_SDK.md) · [CLI reference](docs/CLI_REFERENCE.md)

## Run the local website

Install Node.js 24 and npm. From the source root:

```powershell
uv sync --locked --extra api --extra dev --extra datasets
npm --prefix frontend ci
```

Start the API and frontend in separate terminals from the source root:

```powershell
$env:TRUTHLENS_API_STORAGE = Join-Path $env:LOCALAPPDATA ("TruthLENS-demo-" + [guid]::NewGuid())
uv run --no-sync truthlens serve --host 127.0.0.1 --port 8000
```

```powershell
npm --prefix frontend run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Open the [local workspace](http://127.0.0.1:5173/workspace), upload the authored CSV, choose **Toxicity threshold expansion** and run **Exact numerical analysis**. Inspect the 0.40 record in **Review this run**, save an approval, then open **Downloads** to get the approved CSV. [Step-by-step demo](docs/DEMONSTRATION_GUIDE.md)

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

The last consolidated local verification passed 175 Python tests and 41 frontend tests. The eight research-artifact cases need separately held evidence. Workflow definitions cover locked dependencies, software and security checks, the frontend build and Python package inspection. [Verification workflow](.github/workflows/ci.yml) · [Security workflow](.github/workflows/security.yml)

Original TruthLENS work is licensed under the [MIT License](LICENSE), copyright 2026 Abhishek Kumar Pandey. Third-party components keep their own terms. [Third-party notices](THIRD_PARTY_NOTICES.md)
