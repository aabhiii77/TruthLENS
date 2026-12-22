"""Exact transition and ML ranking result construction."""
import math

from truthlens.guidelines.evaluator import evaluate_guideline
from truthlens.engine.evidence import exact_evidence, model_evidence
from truthlens.engine.router import route


def base_result(record, run_id, mode, previous, updated, change):
    return {"record_id": record["record_id"], "run_id": run_id, "analysis_mode": mode, "effective_method": None,
            "previous_guideline_id": previous.get("guideline_id"), "previous_guideline_version": previous.get("version"),
            "updated_guideline_id": updated.get("guideline_id"), "updated_guideline_version": updated.get("version"),
            "guideline_change_type": change["change_type"], "impact_status": "ABSTAINED", "previous_label": record.get("previous_label"),
            "computed_previous_label": None, "proposed_updated_label": None, "verified_transition": None, "model_id": None, "ranking_score": None,
            "score_type": None, "calibrated_probability": None, "constraint_status": "NOT_APPLICABLE",
            "review_status": "UNRESOLVED", "review_priority": None, "reason_codes": [], "evidence_summary": None,
            "input_validity": "VALID", "abstention_reason": None, "review_mandatory": False,
            "routing_reason": None, "scenario_id": None}


def exact_result(record, result, previous, updated):
    scores = record.get("scores") or {}
    old = evaluate_guideline(previous, scores)
    new = evaluate_guideline(updated, scores)
    result["effective_method"] = "EXACT_RULES"
    result["scenario_id"] = None
    if old["status"] != "EVALUABLE" or new["status"] != "EVALUABLE":
        result["impact_status"] = "ABSTAINED"
        result["reason_codes"] = sorted(set(old["reason_codes"] + new["reason_codes"] + ["MISSING_REQUIRED_SCORE"]))
        result["abstention_reason"] = "MISSING_REQUIRED_SCORE"
        result["review_mandatory"] = True
        result["input_validity"] = "VALID"
        result["evidence_summary"] = {"evidence_type": "INCOMPLETE_AGGREGATE_SCORE_EVIDENCE", "missing_or_invalid_rule_evidence": result["reason_codes"], "feature_attribution": "NOT_AVAILABLE"}
        return result
    previous_label = old["label"]
    updated_label = new["label"]
    if record.get("previous_label") is not None and record["previous_label"] != previous_label:
        result["reason_codes"].append("PREVIOUS_LABEL_INCONSISTENT")
        result["review_mandatory"] = True
        if record.get("previous_label_guideline_id") not in (None, previous["guideline_id"]) or record.get("previous_label_guideline_version") not in (None, previous["version"]):
            result["reason_codes"].append("PREVIOUS_LABEL_VERSION_MISMATCH")
    transition = ("UNCHANGED_POSITIVE" if previous_label == updated_label == 1 else "UNCHANGED_NEGATIVE" if previous_label == updated_label == 0 else "NEGATIVE_TO_POSITIVE" if previous_label == 0 else "POSITIVE_TO_NEGATIVE")
    result.update({"impact_status": "VERIFIED_AFFECTED" if previous_label != updated_label else "VERIFIED_UNAFFECTED",
                   "computed_previous_label": previous_label, "proposed_updated_label": updated_label,
                   "verified_transition": transition, "reason_codes": sorted(set(result["reason_codes"] + old["reason_codes"] + new["reason_codes"]))})
    result["evidence_summary"] = exact_evidence(previous, updated, scores, old, new, transition)
    result["review_status"] = "REQUIRED" if result["review_mandatory"] else "NOT_QUEUED"
    return result


def abstain_result(result, reason):
    result["effective_method"] = "ABSTAIN"
    result["impact_status"] = "ABSTAINED"
    result["abstention_reason"] = reason
    result["reason_codes"] = sorted(set(result["reason_codes"] + [reason]))
    result["review_mandatory"] = True
    result["review_status"] = "REQUIRED"
    return result


def prepare_record(record, run_id, mode, previous, updated, change, registry):
    result = base_result(record, run_id, mode, previous, updated, change)
    decision = route(record, previous, updated, change, mode, registry)
    result["routing_reason"] = decision["reason"]
    if decision["method"] == "EXACT":
        return exact_result(record, result, previous, updated), None
    if decision["method"] in {"SETTING_1", "SETTING_2"}:
        result["effective_method"] = "ML_RANKING"
        result["impact_status"] = "ML_RANKED_UNVERIFIED"
        result["model_id"] = decision["model_entry"]["model_id"]
        result["scenario_id"] = decision["model_entry"]["scenario_id"]
        result["score_type"] = "UNCALIBRATED_DECISION_SCORE"
        result["evidence_summary"] = model_evidence(decision["model_entry"], decision["method"], "NOT_APPLICABLE")
        result["reason_codes"] = ["MODEL_RANKING_ONLY"]
        return result, (decision["model_entry"], decision["method"])
    reason = decision["reason"]
    result["scenario_id"] = registry.scenario_for(previous, updated)
    result = abstain_result(result, reason)
    if reason == "INVALID_PREVIOUS_LABEL":
        result["input_validity"] = "INVALID"
    if reason == "UNSUPPORTED_GUIDELINE":
        result["reason_codes"].append("UNSUPPORTED_RULE_CHANGE")
        result["constraint_status"] = "UNSUPPORTED"
    return result, None


def finish_model_result(record, result, entry, setting, bundle, score, previous, updated):
    if not isinstance(score, (int, float)) or isinstance(score, bool) or not math.isfinite(float(score)):
        return abstain_result(result, "NON_FINITE_MODEL_OUTPUT")
    constraint_status, reasons, final_score = "NOT_APPLICABLE", [], float(score)
    if setting == "SETTING_2":
        version_matches = (record.get("previous_label_guideline_id") == previous["guideline_id"] and record.get("previous_label_guideline_version") == previous["version"])
        from truthlens.baselines.candidates import expansion_direction
        direction = expansion_direction(previous, updated)
        if version_matches and direction in {"expansion", "contraction"}:
            row = {"previous_guideline": previous, "updated_guideline": updated, "previous_label": record["previous_label"]}
            from truthlens.ml.policy_constraints import apply_constraint
            values, why = apply_constraint([final_score], [row])
            final_score = values[0]
            if why[0] == "POLICY_MONOTONICITY":
                constraint_status = "CONDITIONAL"
                reasons.append("POLICY_CONSTRAINT_CONDITIONAL_ON_PREVIOUS_LABEL_CORRECTNESS")
            else:
                constraint_status = "NOT_APPLICABLE"
        else:
            constraint_status = "NOT_APPLICABLE"
    result.update({"ranking_score": float(final_score), "impact_status": "ML_RANKED_UNVERIFIED", "constraint_status": constraint_status,
                   "reason_codes": sorted(set(result["reason_codes"] + reasons)),
                   "evidence_summary": model_evidence(entry, setting, constraint_status)})
    return result
