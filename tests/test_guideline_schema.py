import json
from pathlib import Path

import pytest

from truthlens.guidelines.registry import canonical_sha256, load_registry
from truthlens.guidelines.schema import validate_guideline, validate_rule

CONFIGS = Path(__file__).resolve().parents[1] / "configs" / "guidelines"


def test_registry_loads_all_versioned_scenarios_and_stable_checksums():
    first = load_registry(CONFIGS)
    second = load_registry(CONFIGS)
    assert set(first) == {"A01", "A02", "A03", "A04", "A05"}
    assert all(first[sid].guideline_checksums == second[sid].guideline_checksums for sid in first)
    assert first["A05"].updated_guideline["rule_type"] == "logical_disjunction"


def _guideline():
    return {"guideline_id": "test_policy_v1", "version": "v1", "target_attribute": "toxicity",
            "title": "Test", "description": "Fixture only", "rule_type": "numerical_threshold",
            "rule": {"field": "toxicity", "operator": ">=", "threshold": 0.5},
            "missing_value_policy": "not_evaluable", "uncertain_case_policy": "not_evaluable",
            "change_rationale": "Fixture rationale", "provenance": {"origin": "synthetic unit-test fixture"},
            "experimental_status": "EXPERIMENTAL_NOT_HISTORICAL"}


@pytest.mark.parametrize("field,value", [
    ("guideline_id", "bad id"), ("version", "v0"), ("target_attribute", "other"),
    ("missing_value_policy", "negative"), ("uncertain_case_policy", "force_negative"),
    ("experimental_status", "HUMAN_VALIDATED"),
])
def test_rejects_invalid_guideline_metadata(field, value):
    guideline = _guideline()
    guideline[field] = value
    with pytest.raises(ValueError):
        validate_guideline(guideline)


@pytest.mark.parametrize("threshold", [-0.01, 1.01, float("nan"), float("inf"), True, "0.5"])
def test_rejects_invalid_threshold_values(threshold):
    rule = {"field": "toxicity", "operator": ">=", "threshold": threshold}
    with pytest.raises(ValueError):
        validate_rule("numerical_threshold", rule)


def test_rejects_unsupported_fields_operators_and_expressions():
    with pytest.raises(ValueError, match="allowed annotation"):
        validate_rule("numerical_threshold", {"field": "eval", "operator": ">=", "threshold": 0.5})
    with pytest.raises(ValueError, match="unsupported"):
        validate_rule("numerical_threshold", {"field": "toxicity", "operator": "exec", "threshold": 0.5})
    with pytest.raises(ValueError, match="exactly"):
        validate_rule("numerical_threshold", {"expression": "__import__('os').system('whoami')"})


def test_rejects_contradictory_conjunction():
    with pytest.raises(ValueError, match="contradictory"):
        validate_rule("logical_conjunction", {"rules": [
            {"field": "toxicity", "operator": ">=", "threshold": 0.7},
            {"field": "toxicity", "operator": "<", "threshold": 0.7},
        ]})


def test_registry_rejects_duplicate_guideline_ids(tmp_path):
    original = json.loads((CONFIGS / "toxicity" / "A01.json").read_text(encoding="utf-8"))
    (tmp_path / "a.json").write_text(json.dumps(original), encoding="utf-8")
    duplicate = json.loads(json.dumps(original))
    duplicate["scenario_id"] = "A99"
    (tmp_path / "b.json").write_text(json.dumps(duplicate), encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate guideline"):
        load_registry(tmp_path)


def test_canonical_checksum_changes_with_guideline_content():
    guideline = _guideline()
    first = canonical_sha256(guideline)
    guideline["description"] = "changed"
    assert canonical_sha256(guideline) != first
