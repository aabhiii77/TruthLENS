import pytest

from truthlens.engine.comparison import compare_guidelines
from truthlens.engine.registry import ModelRegistry
from truthlens.engine.router import route
from truthlens.guidelines.registry import load_registry


@pytest.mark.research_artifacts
def test_auto_prefers_exact_and_explicit_setting2_rejects_missing_label_provenance():
    spec = load_registry("configs/guidelines")["A01"]
    registry = ModelRegistry()
    change = compare_guidelines(spec.previous_guideline, spec.updated_guideline)
    exact = {"record_id": "r", "scores": {"toxicity": .4}, "text": "sample"}
    assert route(exact, spec.previous_guideline, spec.updated_guideline, change, "AUTO", registry)["method"] == "EXACT"
    no_provenance = {"record_id": "r", "text": "sample", "previous_label": 0}
    selected = route(no_provenance, spec.previous_guideline, spec.updated_guideline, change, "AUTO", registry)
    assert selected["method"] == "SETTING_1"
    explicit = route(no_provenance, spec.previous_guideline, spec.updated_guideline, change, "ML_SETTING_2", registry)
    assert explicit["method"] == "ABSTAIN"


def test_unknown_policy_cannot_route_to_any_scenario_model():
    spec = load_registry("configs/guidelines")["A01"]
    updated = dict(spec.updated_guideline)
    updated.update(rule_type="semantic_instruction", rule={"instruction": "meaning"})
    change = compare_guidelines(spec.previous_guideline, updated)
    result = route({"record_id": "r", "text": "sample"}, spec.previous_guideline, updated, change, "AUTO", ModelRegistry())
    assert result["method"] == "ABSTAIN"
    assert result["reason"] == "UNSUPPORTED_GUIDELINE"

