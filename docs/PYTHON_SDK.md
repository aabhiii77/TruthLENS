# DataPrecept Python SDK

The distribution keeps its existing name, `truthlens-dataset-impact`. Import it as `truthlens`. Use a local installation from this source checkout. Version: `0.1.0` (pre-1.0 local development version). The basic SDK has no runtime third-party dependencies; exact analysis uses supported aggregate scores.

```python
from truthlens import analyze_file, load_scenario, write_result

previous, updated = load_scenario("A01")
result = analyze_file(
    "records.csv", previous, updated,
    dataset_id="my-local-dataset", mode="EXACT",
    review_budget={"type": "percent", "value": 0.20},
)
print(result.audit["exact_affected_count"])
for proposal in result.migration_proposals:
    print(proposal["record_id"], proposal["proposed_updated_label"], proposal["human_approval_required"])
write_result(result, "truthlens-output")
```

`examples/sample_dataset.csv` is synthetic software-fixture data only. Run `python examples/exact_analysis.py` in a source checkout.

## Public functions

- `load_guideline(path) -> dict`: read a UTF-8 JSON guideline, enforce the existing schema and size limit.
- `load_scenario(scenario_id, directory=None) -> tuple[dict, dict]`: load one bundled/local scenario pair.
- `compare_guidelines(previous, updated) -> dict`: existing deterministic comparison result, including `change_type`, `direction`, checksums, and reason codes.
- `validate_dataset(path, *, max_records=100000, max_input_bytes=52428800, max_text_characters=200000) -> dict`: validate JSONL/CSV and return aggregate structure counts only.
- `analyze_records(records, previous, updated, *, dataset_id="local-dataset", mode="EXACT", review_budget=None, model_dir=None, model_results_path=None, guideline_dir=None, trust_model_artifacts=False, engine_config=None) -> AnalysisResult`: exact rule evaluation is standalone. `AUTO`, `ML_SETTING_1`, and `ML_SETTING_2` delegate to the Phase 5 service and require an explicit trusted artifact directory, Phase 4 results report, guideline directory, and engine config.
- `analyze_file(path, previous, updated, **kwargs) -> AnalysisResult`: validated JSONL/CSV version of `analyze_records`.
- `write_result(result, output_dir) -> Path`: atomically create a new JSON result; never modifies the source file.

`AnalysisResult` contains `audit`, `results`, `review_queue`, `migration_proposals`, `unresolved_records`, and `to_dict()`. Unsupported/missing model capability raises `UnsupportedCapabilityError`; invalid data/guidelines raise `ValidationError` (also a `ValueError`). Ranking scores are not calibrated probabilities. No SDK function automatically applies labels. Persistent human review history and approved export remain API operations.

## Optional extras

Install only needed capabilities: `pip install "truthlens-dataset-impact[ml]"`, `[datasets]`, or `[api]`. The API extra also includes the ML runtime libraries because the existing API imports the shared model service. Development/test dependencies are in `[dev]`. The Phase 10 cost calculator is standard-library-only and remains illustrative.

## Input and rule behavior

Use unique record_id values in UTF-8 CSV or JSONL. CSV accepts score columns named for each attribute. JSONL accepts a scores object. Supply finite numeric scores in [0,1] for the compared rules. Text supports ML modes. Setting 2 requires a binary previous label and matching guideline ID and version. Supported rule declarations are numerical_threshold, logical_conjunction and logical_disjunction with >=, >, <=, <, == and !=. Missing scores lead to unresolved results. Unsupported declarations fail schema validation or abstain during routing. Read proposal evidence and obtain human approval before applying any patch.
