"""Concise, deterministic summaries of supplied evidence."""


def exact_evidence(previous, updated, scores, old_result, new_result, transition):
    fields = sorted({previous["rule"].get("field")} if previous["rule_type"] == "numerical_threshold" else {x["field"] for x in previous["rule"]["rules"]})
    fields += sorted(({updated["rule"].get("field")} if updated["rule_type"] == "numerical_threshold" else {x["field"] for x in updated["rule"]["rules"]}) - set(fields))
    return {"evidence_type": "AGGREGATE_SCORE_RULE_EVALUATION", "attributes": [{"attribute": f, "supplied_score": scores.get(f)} for f in fields],
            "previous_rule": previous["rule"], "updated_rule": updated["rule"], "evaluated_previous_label": old_result["label"],
            "evaluated_updated_label": new_result["label"], "transition_reason": transition, "feature_attribution": "NOT_AVAILABLE"}


def model_evidence(entry, setting, constraint_status):
    return {"evidence_type": "MODEL_RANKING_ONLY", "model_id": entry["model_id"], "model_family": entry["model_family"],
            "compatible_scenario": entry["scenario_id"], "evaluation_setting": setting,
            "available_feature_categories": ["text"] + (["previous_label"] if setting == "SETTING_2" else []),
            "ranking_score_type": "UNCALIBRATED_DECISION_SCORE", "applied_policy_constraint": constraint_status,
            "feature_attribution": "NOT_AVAILABLE", "limitations": entry["scientific_limitations"]}
