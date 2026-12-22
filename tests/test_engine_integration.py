import json

import pytest

from truthlens.engine.reporting import write_run
from truthlens.engine.service import run_analysis
from truthlens.guidelines.registry import load_registry


def test_exact_local_flow_creates_non_destructive_outputs(tmp_path):
    spec = load_registry("configs/guidelines")["A01"]
    common = {"record_id": "record-exact", "scores": {"toxicity": .4}, "previous_label": 0,
              "previous_label_guideline_id": spec.previous_guideline["guideline_id"], "previous_label_guideline_version": spec.previous_guideline["version"]}
    exact = run_analysis([common], dataset_id="fixture", previous=spec.previous_guideline, updated=spec.updated_guideline,
                         mode="AUTO", review_budget={"type": "percent", "value": 1})
    assert exact["results"][0]["impact_status"] == "VERIFIED_AFFECTED"
    run_dir, manifest = write_run(tmp_path, exact)
    assert manifest["output_record_count"] == 1
    assert json.loads((run_dir / "migration_proposals.jsonl").read_text(encoding="utf-8"))["proposed_updated_label"] == 1


@pytest.mark.research_artifacts
def test_ml_local_flow_preserves_unverified_status():
    spec = load_registry("configs/guidelines")["A01"]
    ml_record = {"record_id": "record-ml", "text": "A short comment that contains text."}
    ml = run_analysis([ml_record], dataset_id="fixture", previous=spec.previous_guideline, updated=spec.updated_guideline,
                      mode="AUTO", review_budget={"type": "percent", "value": 1})
    assert ml["results"][0]["impact_status"] == "ML_RANKED_UNVERIFIED"
    assert ml["results"][0]["calibrated_probability"] is None
    assert ml["audit"]["model_cache_misses"] == 1


def test_previous_label_inconsistency_is_preserved_and_mandatory():
    spec = load_registry("configs/guidelines")["A01"]
    record = {"record_id": "inconsistent", "scores": {"toxicity": .4}, "previous_label": 1,
              "previous_label_guideline_id": spec.previous_guideline["guideline_id"], "previous_label_guideline_version": spec.previous_guideline["version"]}
    output = run_analysis([record], dataset_id="fixture", previous=spec.previous_guideline, updated=spec.updated_guideline,
                          mode="EXACT", review_budget={"type": "absolute", "value": 0})
    row = output["results"][0]
    assert row["previous_label"] == 1
    assert row["computed_previous_label"] == 0
    assert "PREVIOUS_LABEL_INCONSISTENT" in row["reason_codes"]
    assert output["audit"]["review_budget"]["status"] == "BUDGET_INSUFFICIENT"


@pytest.mark.research_artifacts
def test_review_queue_contains_selected_only_and_deferrals_remain_unresolved():
    spec = load_registry("configs/guidelines")["A01"]
    records = [{"record_id": f"ml-{i}", "text": f"ordinary comment sample {i}"} for i in range(4)]
    output = run_analysis(records, dataset_id="fixture", previous=spec.previous_guideline, updated=spec.updated_guideline,
                          mode="ML_SETTING_1", review_budget={"type": "percent", "value": .25})
    assert len(output["review_queue"]) == 1
    assert len(output["unresolved_records"]) == 3
    assert output["audit"]["review_budget"]["selected_review_count"] == 1
