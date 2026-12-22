"""Per-record routing among exact, approved model, review-only and abstention."""
def label_provenance_matches(record, previous):
    return (record.get("previous_label_guideline_id") == previous["guideline_id"] and
            record.get("previous_label_guideline_version") == previous["version"])


def route(record, previous, updated, change, mode, registry):
    if mode == "REVIEW_ONLY":
        return {"method": "REVIEW_ONLY", "reason": "EXPLICIT_REVIEW_ONLY"}
    supported = change["change_type"] != "UNSUPPORTED_CHANGE"
    if not supported:
        return {"method": "ABSTAIN", "reason": "UNSUPPORTED_GUIDELINE"}
    has_complete_scores = all(record.get("scores", {}).get(field) is not None for field in {term["field"] for guideline in (previous, updated) for term in ([guideline["rule"]] if guideline["rule_type"] == "numerical_threshold" else guideline["rule"].get("rules", []))})
    if mode == "EXACT":
        return {"method": "EXACT" if has_complete_scores else "ABSTAIN", "reason": "EXACT_EVIDENCE_AVAILABLE" if has_complete_scores else "MISSING_REQUIRED_SCORE"}
    if mode == "AUTO" and has_complete_scores:
        return {"method": "EXACT", "reason": "EXACT_EVIDENCE_PREFERRED"}
    if mode in {"ML_SETTING_1", "ML_SETTING_2"}:
        settings = [mode.removeprefix("ML_")]
    elif mode == "AUTO":
        settings = ["SETTING_2", "SETTING_1"] if record.get("previous_label") in (0, 1) and label_provenance_matches(record, previous) else ["SETTING_1"]
    else:
        return {"method": "ABSTAIN", "reason": "UNSUPPORTED_MODE"}
    last_reason = "NO_COMPATIBLE_MODEL"
    for setting in settings:
        if setting == "SETTING_2" and (record.get("previous_label") not in (0, 1) or not label_provenance_matches(record, previous)):
            if mode == "ML_SETTING_2":
                return {"method": "ABSTAIN", "reason": "INVALID_PREVIOUS_LABEL" if record.get("previous_label") is not None else "INVALID_PREVIOUS_LABEL"}
            continue
        entry, reason = registry.compatible(previous, updated, setting)
        if entry is not None:
            if not isinstance(record.get("text"), str) or not record["text"].strip():
                if setting == "SETTING_2" and mode == "AUTO":
                    continue
                return {"method": "ABSTAIN", "reason": "MISSING_REQUIRED_TEXT"}
            return {"method": setting, "reason": "COMPATIBLE_APPROVED_MODEL", "model_entry": entry}
        last_reason = reason or last_reason
    return {"method": "ABSTAIN", "reason": last_reason}
