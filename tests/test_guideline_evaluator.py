import math
from pathlib import Path

from truthlens.guidelines.evaluator import evaluate_guideline, evaluate_rule
from truthlens.guidelines.registry import load_registry

CONFIGS = Path(__file__).resolve().parents[1] / "configs" / "guidelines"


def test_threshold_expansion_contraction_and_exact_boundary():
    registry = load_registry(CONFIGS)
    expand_old = registry["A01"].previous_guideline
    expand_new = registry["A01"].updated_guideline
    contract_old = registry["A02"].previous_guideline
    contract_new = registry["A02"].updated_guideline
    scores = {"toxicity": 0.3}
    assert evaluate_guideline(expand_old, scores)["label"] == 0
    assert evaluate_guideline(expand_new, scores)["label"] == 1
    assert evaluate_guideline(contract_old, scores)["label"] == 1
    assert evaluate_guideline(contract_new, scores)["label"] == 0
    assert evaluate_guideline(expand_old, {"toxicity": 0.5})["label"] == 1


def test_logical_conjunction_and_disjunction():
    scores = {"toxicity": 0.2, "threat": 0.4}
    rules = [{"field": "toxicity", "operator": ">=", "threshold": 0.3},
             {"field": "threat", "operator": ">=", "threshold": 0.3}]
    assert evaluate_rule("logical_conjunction", {"rules": rules}, scores)["label"] == 0
    assert evaluate_rule("logical_disjunction", {"rules": rules}, scores)["label"] == 1


def test_missing_null_boolean_non_numeric_nonfinite_and_range_are_not_evaluable():
    rule = {"field": "toxicity", "operator": ">=", "threshold": 0.5}
    cases = [({}, "missing_annotation:toxicity"), ({"toxicity": None}, "null_annotation:toxicity"),
             ({"toxicity": True}, "non_numeric_annotation:toxicity"), ({"toxicity": "0.5"}, "non_numeric_annotation:toxicity"),
             ({"toxicity": math.nan}, "non_finite_annotation:toxicity"), ({"toxicity": math.inf}, "non_finite_annotation:toxicity"),
             ({"toxicity": 1.1}, "out_of_range_annotation:toxicity")]
    for scores, reason in cases:
        result = evaluate_rule("numerical_threshold", rule, scores)
        assert result["status"] == "NOT_EVALUABLE" and result["label"] is None
        assert reason in result["reason_codes"]


def test_logical_rules_are_not_short_circuited_around_missing_evidence():
    rule = {"rules": [{"field": "toxicity", "operator": ">=", "threshold": 0.9},
                      {"field": "threat", "operator": ">=", "threshold": 0.3}]}
    result = evaluate_rule("logical_disjunction", rule, {"toxicity": 1.0})
    assert result["status"] == "NOT_EVALUABLE"
    assert result["reason_codes"] == ["missing_annotation:threat"]
