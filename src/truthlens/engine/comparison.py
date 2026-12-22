"""Canonical, evidence-based comparison of validated declarative guidelines."""
import itertools
import math

from truthlens.guidelines.evaluator import evaluate_guideline
from truthlens.guidelines.registry import canonical_sha256
from truthlens.guidelines.schema import validate_guideline


def _terms(guideline):
    rule = guideline["rule"]
    return [rule] if guideline["rule_type"] == "numerical_threshold" else rule["rules"]


def _test_points(thresholds):
    boundaries = sorted({0.0, 1.0, *(float(x) for x in thresholds)})
    points = set(boundaries)
    for left, right in zip(boundaries, boundaries[1:]):
        if right > left:
            points.add(left + (right-left)/2)
    return sorted(points)


def compare_guidelines(previous, updated, max_cells=65536):
    base = {"previous_guideline_id": previous.get("guideline_id") if isinstance(previous, dict) else None,
            "previous_guideline_version": previous.get("version") if isinstance(previous, dict) else None,
            "updated_guideline_id": updated.get("guideline_id") if isinstance(updated, dict) else None,
            "updated_guideline_version": updated.get("version") if isinstance(updated, dict) else None,
            "previous_checksum": None, "updated_checksum": None, "direction": "UNKNOWN", "changed_parameters": [], "reason_codes": []}
    try:
        validate_guideline(previous)
        validate_guideline(updated)
        if previous["target_attribute"] != updated["target_attribute"]:
            raise ValueError("guidelines target different attributes")
    except (TypeError, ValueError, KeyError) as exc:
        return base | {"change_type": "UNSUPPORTED_CHANGE", "reason_codes": ["UNSUPPORTED_GUIDELINE", str(exc)]}
    base["previous_checksum"] = canonical_sha256(previous)
    base["updated_checksum"] = canonical_sha256(updated)
    if previous == updated:
        return base | {"change_type": "UNCHANGED", "direction": "unchanged", "reason_codes": []}
    fields = sorted({term["field"] for g in (previous, updated) for term in _terms(g)})
    thresholds = {field: [term["threshold"] for g in (previous, updated) for term in _terms(g) if term["field"] == field] for field in fields}
    points = [_test_points(thresholds[field]) for field in fields]
    combinations = math.prod(map(len, points))
    if combinations > max_cells:
        return base | {"change_type": "COMPLEX_CHANGE", "direction": "UNKNOWN", "reason_codes": ["MONOTONICITY_CHECK_LIMIT"]}
    old_positive_implies_new = True
    new_positive_implies_old = True
    any_diff = False
    for values in itertools.product(*points):
        evidence = dict(zip(fields, values, strict=True))
        old = evaluate_guideline(previous, evidence)["label"]
        new = evaluate_guideline(updated, evidence)["label"]
        any_diff |= old != new
        old_positive_implies_new &= not (old == 1 and new == 0)
        new_positive_implies_old &= not (new == 1 and old == 0)
    if not any_diff:
        change_type, direction = "UNCHANGED", "unchanged"
    elif old_positive_implies_new:
        change_type = "THRESHOLD_EXPANSION" if previous["rule_type"] == updated["rule_type"] == "numerical_threshold" else "LOGICAL_EXPANSION"
        direction = "expansion"
    elif new_positive_implies_old:
        change_type = "THRESHOLD_CONTRACTION" if previous["rule_type"] == updated["rule_type"] == "numerical_threshold" else "LOGICAL_CONTRACTION"
        direction = "contraction"
    else:
        change_type, direction = "COMPLEX_CHANGE", "UNKNOWN"
    changed = [key for key in ("rule_type", "rule", "target_attribute", "missing_value_policy", "uncertain_case_policy") if previous.get(key) != updated.get(key)]
    return base | {"change_type": change_type, "direction": direction, "changed_parameters": changed, "reason_codes": []}
