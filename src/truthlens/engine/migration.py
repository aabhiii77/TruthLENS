"""Non-destructive migration proposal generation."""


def proposals(results):
    migrations, review = [], []
    for row in results:
        if row["impact_status"] == "VERIFIED_AFFECTED":
            migrations.append({"record_id": row["record_id"], "previous_label": row["previous_label"], "policy_previous_label": row["computed_previous_label"],
                               "proposed_updated_label": row["proposed_updated_label"], "transition": row["verified_transition"],
                               "evidence": row["evidence_summary"], "updated_guideline_id": row["updated_guideline_id"],
                               "updated_guideline_version": row["updated_guideline_version"], "human_approval_required": True,
                               "previous_label_inconsistent": "PREVIOUS_LABEL_INCONSISTENT" in row["reason_codes"], "executed": False})
        elif row["review_status"] == "SELECTED":
            review.append({"record_id": row["record_id"], "review_status": row["review_status"], "review_priority": row["review_priority"],
                           "review_mandatory": is_mandatory_queue_item(row),
                           "model_id": row["model_id"], "recommendation": "HUMAN_REVIEW", "proposed_updated_label": None,
                           "reason_codes": row["reason_codes"], "executed": False})
    return migrations, review


def is_mandatory_queue_item(item):
    """Older immutable queue files encode this flag in the priority value."""
    return item.get("review_mandatory", item.get("review_priority") == "MANDATORY")
