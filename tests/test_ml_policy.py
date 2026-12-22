from truthlens.ml.policy_constraints import apply_constraint


def test_expansion_and_contraction_only_constrain_guaranteed_transitions():
    expansion = {"previous_guideline": {"rule_type": "numerical_threshold", "rule": {"field": "toxicity", "operator": ">=", "threshold": .5}}, "updated_guideline": {"rule_type": "numerical_threshold", "rule": {"field": "toxicity", "operator": ">=", "threshold": .3}}, "previous_label": 1}
    contraction = {"previous_guideline": {"rule_type": "numerical_threshold", "rule": {"field": "toxicity", "operator": ">=", "threshold": .3}}, "updated_guideline": {"rule_type": "numerical_threshold", "rule": {"field": "toxicity", "operator": ">=", "threshold": .5}}, "previous_label": 0}
    scores, reasons = apply_constraint([.2, .3], [expansion, contraction])
    assert scores == [-1e12, -1e12]
    assert reasons == ["POLICY_MONOTONICITY"] * 2


def test_unknown_rule_has_no_constraint():
    row = {"previous_guideline": {}, "updated_guideline": {}, "previous_label": 0}
    assert apply_constraint([.4], [row]) == ([.4], ["NONE"])


def test_supported_composite_expansion_and_missing_label():
    old = {"rule_type": "numerical_threshold", "rule": {"field": "toxicity", "operator": ">=", "threshold": .5}}
    new = {"rule_type": "logical_disjunction", "rule": {"rules": [old["rule"], {"rule_type": "numerical_threshold", "rule": {"field": "insult", "operator": ">=", "threshold": .8}}]}}
    row = {"previous_guideline": old, "updated_guideline": new, "previous_label": None}
    assert apply_constraint([.4], [row]) == ([.4], ["NONE"])
