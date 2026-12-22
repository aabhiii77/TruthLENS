"""Safe deterministic interpreter for validated declarative guideline rules."""
import math

from truthlens.guidelines.schema import OPERATORS


def _read_score(field, scores):
    if field not in scores:
        return None, f"missing_annotation:{field}"
    value = scores[field]
    if value is None:
        return None, f"null_annotation:{field}"
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None, f"non_numeric_annotation:{field}"
    value = float(value)
    if not math.isfinite(value):
        return None, f"non_finite_annotation:{field}"
    if not 0 <= value <= 1:
        return None, f"out_of_range_annotation:{field}"
    return value, None


def evaluate_rule(rule_type, rule, scores):
    """Return status, binary label and reason codes; no dynamic code is evaluated."""
    terms = [rule] if rule_type == "numerical_threshold" else rule["rules"]
    outcomes, reasons = [], []
    for term in terms:
        value, reason = _read_score(term["field"], scores)
        if reason:
            reasons.append(reason)
        else:
            outcomes.append(OPERATORS[term["operator"]](value, float(term["threshold"])))
    if reasons:
        return {"status": "NOT_EVALUABLE", "label": None, "reason_codes": sorted(set(reasons))}
    result = outcomes[0] if rule_type == "numerical_threshold" else (
        all(outcomes) if rule_type == "logical_conjunction" else any(outcomes))
    return {"status": "EVALUABLE", "label": int(result), "reason_codes": []}


def evaluate_guideline(guideline, scores):
    result = evaluate_rule(guideline["rule_type"], guideline["rule"], scores)
    result["guideline_id"] = guideline["guideline_id"]
    result["guideline_version"] = guideline["version"]
    result["target_attribute"] = guideline["target_attribute"]
    return result
