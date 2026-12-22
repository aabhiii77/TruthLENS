"""Strict validation for non-executable JSON guideline rules."""
import math
import re
from collections import defaultdict

from truthlens.config import LABELS

OPERATORS = {">=": lambda a, b: a >= b, ">": lambda a, b: a > b,
             "<=": lambda a, b: a <= b, "<": lambda a, b: a < b,
             "==": lambda a, b: a == b, "!=": lambda a, b: a != b}
RULE_TYPES = {"numerical_threshold", "logical_conjunction", "logical_disjunction"}
TARGETS = set(LABELS) | {"composite_moderation"}
GUIDELINE_KEYS = {"guideline_id", "version", "target_attribute", "title", "description", "rule_type",
                  "rule", "missing_value_policy", "uncertain_case_policy", "change_rationale", "provenance", "experimental_status"}
ID_RE = re.compile(r"^[a-z][a-z0-9_-]{2,63}$")
VERSION_RE = re.compile(r"^v[1-9][0-9]*$")


def _threshold_rule(rule, path="rule"):
    if not isinstance(rule, dict) or set(rule) != {"field", "operator", "threshold"}:
        raise ValueError(f"{path} must contain exactly field, operator, threshold")
    field, operator, threshold = rule["field"], rule["operator"], rule["threshold"]
    if not isinstance(field, str) or field not in LABELS:
        raise ValueError(f"{path}.field is not an allowed annotation field: {field!r}")
    if not isinstance(operator, str) or operator not in OPERATORS:
        raise ValueError(f"{path}.operator is unsupported: {operator!r}")
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)):
        raise ValueError(f"{path}.threshold must be numeric and not boolean")
    if not math.isfinite(float(threshold)) or not 0 <= threshold <= 1:
        raise ValueError(f"{path}.threshold must be finite and within [0, 1]")
    return rule


def _contradictory_conjunction(rules):
    by_field = defaultdict(list)
    for rule in rules:
        by_field[rule["field"]].append(rule)
    for terms in by_field.values():
        points = {0.0, 1.0}
        for term in terms:
            threshold = float(term["threshold"])
            points.add(threshold)
            points.add(math.nextafter(threshold, -math.inf))
            points.add(math.nextafter(threshold, math.inf))
        points = [p for p in points if 0 <= p <= 1]
        if not any(all(OPERATORS[t["operator"]](point, float(t["threshold"])) for t in terms) for point in points):
            return True
    return False


def validate_rule(rule_type, rule):
    if not isinstance(rule_type, str) or rule_type not in RULE_TYPES:
        raise ValueError(f"unsupported rule_type: {rule_type!r}")
    if rule_type == "numerical_threshold":
        _threshold_rule(rule)
        return
    if not isinstance(rule, dict) or set(rule) != {"rules"} or not isinstance(rule["rules"], list) or len(rule["rules"]) < 2:
        raise ValueError(f"{rule_type} requires a rules list with at least two threshold rules")
    for index, child in enumerate(rule["rules"]):
        _threshold_rule(child, f"rule.rules[{index}]")
    if rule_type == "logical_conjunction" and _contradictory_conjunction(rule["rules"]):
        raise ValueError("logical_conjunction contains contradictory conditions")


def validate_guideline(guideline):
    if not isinstance(guideline, dict):
        raise ValueError("guideline must be a JSON object")
    missing, unknown = GUIDELINE_KEYS - set(guideline), set(guideline) - GUIDELINE_KEYS
    if missing:
        raise ValueError(f"guideline missing required fields: {sorted(missing)}")
    if unknown:
        raise ValueError(f"guideline has unsupported fields: {sorted(unknown)}")
    if not isinstance(guideline["guideline_id"], str) or not ID_RE.fullmatch(guideline["guideline_id"]):
        raise ValueError("guideline_id must match ^[a-z][a-z0-9_-]{2,63}$")
    if not isinstance(guideline["version"], str) or not VERSION_RE.fullmatch(guideline["version"]):
        raise ValueError("version must match v1, v2, ...")
    if not isinstance(guideline["target_attribute"], str) or guideline["target_attribute"] not in TARGETS:
        raise ValueError("target_attribute is not an allowed label or composite_moderation")
    for key in ("title", "description", "change_rationale"):
        if not isinstance(guideline[key], str) or not guideline[key].strip():
            raise ValueError(f"{key} must be a non-empty string")
    if guideline["missing_value_policy"] != "not_evaluable":
        raise ValueError("missing_value_policy must be 'not_evaluable'")
    if guideline["uncertain_case_policy"] != "not_evaluable":
        raise ValueError("uncertain_case_policy must be 'not_evaluable'")
    provenance = guideline["provenance"]
    if not isinstance(provenance, dict) or not isinstance(provenance.get("origin"), str) or not provenance["origin"].strip():
        raise ValueError("provenance must be an object with a non-empty origin")
    if guideline["experimental_status"] != "EXPERIMENTAL_NOT_HISTORICAL":
        raise ValueError("experimental_status must be EXPERIMENTAL_NOT_HISTORICAL")
    validate_rule(guideline["rule_type"], guideline["rule"])
    return guideline


def validate_scenario(scenario):
    if not isinstance(scenario, dict) or set(scenario) != {"scenario_id", "purpose", "previous_guideline", "updated_guideline"}:
        raise ValueError("scenario must contain exactly scenario_id, purpose, previous_guideline, updated_guideline")
    sid = scenario["scenario_id"]
    if not isinstance(sid, str) or not re.fullmatch(r"A[0-9]{2}", sid):
        raise ValueError("scenario_id must use format A01")
    if not isinstance(scenario["purpose"], str) or not scenario["purpose"].strip():
        raise ValueError("scenario purpose must be non-empty")
    validate_guideline(scenario["previous_guideline"])
    validate_guideline(scenario["updated_guideline"])
    if scenario["previous_guideline"]["guideline_id"] == scenario["updated_guideline"]["guideline_id"]:
        raise ValueError("previous and updated guideline identifiers must differ")
    if scenario["previous_guideline"]["target_attribute"] != scenario["updated_guideline"]["target_attribute"]:
        raise ValueError("scenario target attributes must match across versions")
    return scenario
