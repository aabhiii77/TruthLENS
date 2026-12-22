import json
from pathlib import Path

from truthlens.engine.comparison import compare_guidelines
from truthlens.guidelines.registry import load_registry


def test_supported_threshold_expansion_and_contraction():
    spec = load_registry("configs/guidelines")["A01"]
    assert compare_guidelines(spec.previous_guideline, spec.updated_guideline)["change_type"] == "THRESHOLD_EXPANSION"
    assert compare_guidelines(spec.updated_guideline, spec.previous_guideline)["change_type"] == "THRESHOLD_CONTRACTION"


def test_identical_effective_semantics_and_logical_expansion():
    previous = json.loads(Path("configs/guidelines/toxicity/A01.json").read_text(encoding="utf-8"))["previous_guideline"]
    same = previous | {"guideline_id": "toxicity_same", "version": "v2"}
    assert compare_guidelines(previous, same)["change_type"] == "UNCHANGED"
    composite = json.loads(Path("configs/guidelines/composite_moderation/A05.json").read_text(encoding="utf-8"))["updated_guideline"]
    assert compare_guidelines(previous, composite)["change_type"] == "UNSUPPORTED_CHANGE"  # target differs


def test_rule_change_without_supported_schema_is_explicitly_unsupported():
    old = json.loads(Path("configs/guidelines/toxicity/A01.json").read_text(encoding="utf-8"))["previous_guideline"]
    new = old | {"guideline_id": "toxicity_semantic_v2", "version": "v2", "rule_type": "semantic_instruction", "rule": {"text": "be fair"}}
    assert compare_guidelines(old, new)["change_type"] == "UNSUPPORTED_CHANGE"


def test_logical_or_rule_expansion_is_proven():
    old = json.loads(Path("configs/guidelines/toxicity/A01.json").read_text(encoding="utf-8"))["previous_guideline"]
    added = {"field": "insult", "operator": ">=", "threshold": 0.8}
    new = old | {"guideline_id": "toxicity_or_v2", "version": "v2", "rule_type": "logical_disjunction", "rule": {"rules": [old["rule"], added]}}
    assert compare_guidelines(old, new)["change_type"] == "LOGICAL_EXPANSION"


def test_logical_contraction_and_nonmonotone_change_are_distinguished():
    spec = load_registry("configs/guidelines")["A01"]
    old = spec.previous_guideline | {"guideline_id": "toxicity_or_v1", "rule_type": "logical_disjunction",
                                     "rule": {"rules": [spec.previous_guideline["rule"], {"field": "insult", "operator": ">=", "threshold": .8}]}}
    assert compare_guidelines(old, spec.previous_guideline)["change_type"] == "LOGICAL_CONTRACTION"
    inverted = spec.previous_guideline | {"guideline_id": "toxicity_inverted_v1", "rule": {"field": "toxicity", "operator": "<", "threshold": .3}}
    assert compare_guidelines(spec.previous_guideline, inverted)["change_type"] == "COMPLEX_CHANGE"
