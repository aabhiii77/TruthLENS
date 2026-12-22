# TruthLENS | Which labels change when the policy changes?

A dataset maintainer lowers the toxicity threshold from 50% to 30%. Rechecking every comment is expensive. Carrying every old label forward would miss changes. **Only scores from 0.30 up to, but excluding, 0.50 switch label under this rule.** TruthLENS shows reviewers the evidence for each switch and keeps the original file intact.

Annotation leads can inspect a proposed change, reviewers can accept or reject individual proposals, and ML engineers can examine how many affected records a limited review queue misses.

## A four-minute demonstration

| Time | What to show | What to explain |
|---|---|---|
| 0:00–0:45 | Open the [two-row example](../examples/sample_dataset.csv). | The score is an aggregate annotation fraction. A label is the decision made by applying one policy to that score. |
| 0:45–1:45 | Compare the [previous](../examples/guideline_previous.json) and [updated](../examples/guideline_updated.json) rules. Run Exact below. | Both rules use “greater than or equal to.” A value right at 0.30 qualifies under the new rule. A value right at 0.50 already qualified. |
| 1:45–2:45 | Inspect the proposal. In the optional workspace, review it and download the approved patch. | A verified rule change still needs a human decision. Exporting a patch leaves the original CSV alone. |
| 2:45–4:00 | Show the review-budget table below. | With only text, the model orders a queue. At 200 reviews, 37 changes were still outside that queue. |

### Read the result

| Record ID | Score | Previous v1 ≥ 0.50 | Updated v2 ≥ 0.30 | Action |
|---|---:|---:|---:|---|
| `synthetic-expand-01` | 0.40 | 0 | 1 | Propose 0 → 1 for review |
| `synthetic-stable-02` | 0.80 | 1 | 1 | No change |

These two authored examples illustrate the rule. They contribute no benchmark evidence. A **1** means the score meets that version’s cutoff. A **0** means it falls below. If required evidence is missing, exact analysis abstains instead of treating an unknown score as zero.

**A01** is shorthand for this experimental threshold expansion. The files pair `a01_toxicity_v1` with version `v1` and `a01_toxicity_v2` with `v2`. A policy ID names a rule and its version identifies the saved revision. Check the thresholds even when a workspace reuses equivalent rules under different IDs. A preset selects a pair of rules. A dataset ID identifies an upload, a record ID identifies a row, and a run ID identifies one analysis. Use the run ID to follow the same result through review and export.

## Run the example locally

Use PowerShell from the source root on Windows with uv and Python 3.14. The source tree supplies the fixture. The core SDK and command line need no third-party runtime packages. In a **fresh checkout**, choose one setup. Skip setup if your development environment already has the required extras.

**Core only**

```powershell
uv sync --locked
```

**Local workspace and software checks** with Node 24 and npm

```powershell
uv sync --locked --extra api --extra dev --extra datasets
npm --prefix frontend ci
```

Installation can contact dependency registries. The example needs no model, external service, downloaded comments or registry publication of TruthLENS.

### Command line

```powershell
$out = Join-Path $env:TEMP ("truthlens-demo-" + [guid]::NewGuid())
.\.venv\Scripts\truthlens.exe validate examples\sample_dataset.csv
.\.venv\Scripts\truthlens.exe analyze examples\sample_dataset.csv --previous examples\guideline_previous.json --updated examples\guideline_updated.json --mode EXACT --output-dir $out
```

Expect two unique records with scores. Analysis reports two records, one proposal and `source_modified` set to false. Open the result JSON at the printed output path. Its proposal names the first record and says `human_approval_required` is true and `executed` is false. The JSON is evidence for review.

### Python alternative

Run this in the project interpreter from the same root. It prints `1 1 1` for affected, unaffected and proposed changes.

```python
from truthlens import analyze_file, load_scenario

old, new = load_scenario("A01")
result = analyze_file("examples/sample_dataset.csv", old, new, mode="EXACT")
print(result.audit["exact_affected_count"], result.audit["exact_unaffected_count"],
      len(result.migration_proposals))
```

### Optional workspace and human approval

Use two fresh PowerShell terminals at the root with the workspace setup above. Check that ports 8000 and 5173 are free. The first terminal selects a separate local demo store. Save its path privately if you need the history later.

```powershell
$env:TRUTHLENS_API_STORAGE = Join-Path $env:LOCALAPPDATA ("TruthLens-demo-" + [guid]::NewGuid())
$env:TRUTHLENS_TRUST_MODEL_ARTIFACTS = '0'
.\.venv\Scripts\truthlens.exe serve --host 127.0.0.1 --port 8000
```

In the second terminal run

```powershell
npm --prefix frontend run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

1. Open the [local workspace](http://127.0.0.1:5173/workspace). Upload `examples/sample_dataset.csv` in Datasets. Check the preview for scores 0.4 and 0.8. The workspace creates its own run independently of the CLI.
2. In Impact Analysis, select that dataset and **Toxicity threshold expansion**. Check the two cutoffs. If asked, confirm registration of the saved versions. Choose Exact, queue analysis and open the completed run.
3. In Review, match the run and inspect **Verified exact proposals**. Verify the first row’s score and transition before choosing **Approve proposal** for this example. Rejection or assigning a label records a different decision.
4. In Exports, choose the same run and download `approved_migration_patch.csv`. With that single approval, expect one data row for `synthetic-expand-01`. Check the original CSV still shows 0. The patch is separate and requires a downstream decision to apply.
5. Stop both services with Ctrl+C. Uploads, SQLite history, results and downloads can persist after shutdown. Keep the store and output directory private. Avoid showing other runs or identifiable records on screen.

## When the scores are missing

Use the [aggregate validation results](STAGE_E_VALIDATION_METRICS.csv) for this part. No model files are included in the source proposal. **Setting 1** uses text alone. **Setting 2** also uses a previous label linked to the right policy version. A local TF-IDF classifier uses weighted word counts to rank candidates for supported changes. Its score indicates order, with no calibrated probability. A queue item can be deferred or flagged for more context. A ranking alone creates no approved label.

On 1,000 Civil Comments development validation records, reviewers with a 20% budget would inspect the first 200. Both scenarios below have 62 affected records.

| Scenario and available evidence | Comparator | Model found / missed | Comparator found / missed | Model / comparator AP |
|---|---|---:|---:|---:|
| A01, text only | B03, comment length | 25 / 37 | 15 / 47 | 0.1141 / 0.0810 |
| A02, text and previous label | B02, previous label | 62 / 0 | 62 / 0 | 0.5760 / 0.4429 |

Average precision (AP) summarizes how early affected records appear across the ranking. In A01 the model found ten additional changes at this budget, but only 25 of the 200 reviewed were affected. The paired 95% bootstrap interval for the AP difference runs from −0.0166 to +0.0911 and includes zero. In A02 the higher AP yielded no extra changes at this budget. A02 reverses A01 and shares its affected rows.

Stage E independently recomputed five numerical comparisons per validation record, with zero disagreements over 5,000 comparisons. This checks rule implementation. The policies are experimental, the sample is bounded and validation informed model selection. These results establish neither human agreement on rewritten instructions nor performance on another population. A03 Setting 2 is withheld following a convergence warning. A05 has only one affected validation case and no eligible model. Savings remain hypothetical. See the [dataset card](../docs/DATASET_CARD.md) and [model card](../docs/MODEL_CARD.md).

## Architecture and verification

The CLI and Python SDK call the analysis engine directly. The optional React and TypeScript workspace sends requests through Vite’s `/api` proxy to FastAPI on loopback. The engine validates records, compares versioned rules and records evidence. SQLite stores review history. The API uses saved decisions to generate approved exports. [Architecture diagram](../docs/ARCHITECTURE.md)

The API has no authentication. Use a single trusted local operator and keep it off public networks. Serialized models can execute code when loaded. Leave model trust disabled for this walkthrough. Use the example only and keep uploads, exports and logs out of source control. [Security guidance](../SECURITY.md)

To run software checks without research artifacts, use the workspace setup and run from the root.

```powershell
.\.venv\Scripts\python.exe -m pytest -q -m "not research_artifacts"
.\.venv\Scripts\python.exe -m ruff check src tests scripts
npm --prefix frontend run typecheck
npm --prefix frontend run lint
npm --prefix frontend run test
npm --prefix frontend run build
```

For more detail see the [README](../README.md), [CLI reference](../docs/CLI_REFERENCE.md) and [SDK reference](../docs/PYTHON_SDK.md). Public distribution remains subject to owner review.
