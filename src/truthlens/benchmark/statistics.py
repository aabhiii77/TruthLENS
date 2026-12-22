"""Reconciled benchmark transition and support statistics."""
from collections import Counter

TRANSITIONS = {"UNCHANGED_NEGATIVE", "UNCHANGED_POSITIVE", "NEGATIVE_TO_POSITIVE", "POSITIVE_TO_NEGATIVE", "NOT_EVALUABLE"}
MIN_EVALUABLE_AFFECTED_PER_EVAL_SPLIT = 30
MIN_EVALUABLE_UNAFFECTED_PER_EVAL_SPLIT = 30


def classify_transition(previous, updated):
    if previous not in (0, 1) or updated not in (0, 1):
        return "NOT_EVALUABLE"
    if previous == 0 and updated == 0:
        return "UNCHANGED_NEGATIVE"
    if previous == 1 and updated == 1:
        return "UNCHANGED_POSITIVE"
    if previous == 0 and updated == 1:
        return "NEGATIVE_TO_POSITIVE"
    return "POSITIVE_TO_NEGATIVE"


def summarize_split(total_source_records, duplicate_exclusions, ground_truth):
    counts = Counter(row["impact_classification"] for row in ground_truth)
    invalid = [item for item in ground_truth if item["impact_classification"] == "NOT_EVALUABLE"]
    eligible = len(ground_truth) - len(invalid)
    evaluable_rows = [row for row in ground_truth if row["impact_classification"] != "NOT_EVALUABLE"]
    previous_pos = sum(row["previous_label"] == 1 for row in evaluable_rows)
    updated_pos = sum(row["updated_label"] == 1 for row in evaluable_rows)
    affected = counts["NEGATIVE_TO_POSITIVE"] + counts["POSITIVE_TO_NEGATIVE"]
    unaffected = counts["UNCHANGED_NEGATIVE"] + counts["UNCHANGED_POSITIVE"]
    if sum(counts[k] for k in TRANSITIONS) != len(ground_truth):
        raise ValueError("benchmark transition counts do not reconcile to ground-truth rows")
    if total_source_records != len(ground_truth) + len(duplicate_exclusions):
        raise ValueError("source rows do not reconcile with primary records and duplicate exclusions")
    min_class = min(affected, unaffected)
    return {
        "total_source_records": total_source_records,
        "primary_benchmark_records": len(ground_truth),
        "eligible_records": eligible,
        "excluded_records": len(duplicate_exclusions),
        "excluded_by_reason": dict(Counter(item["reason"] for item in duplicate_exclusions)),
        "previous_positive_labels": previous_pos,
        "previous_negative_labels": eligible - previous_pos,
        "updated_positive_labels": updated_pos,
        "updated_negative_labels": eligible - updated_pos,
        "affected_record_count": affected,
        "unaffected_record_count": unaffected,
        "negative_to_positive": counts["NEGATIVE_TO_POSITIVE"],
        "positive_to_negative": counts["POSITIVE_TO_NEGATIVE"],
        "unchanged_positive": counts["UNCHANGED_POSITIVE"],
        "unchanged_negative": counts["UNCHANGED_NEGATIVE"],
        "not_evaluable_count": counts["NOT_EVALUABLE"],
        "excluded_from_binary_metrics": counts["NOT_EVALUABLE"],
        "affected_record_prevalence": affected / eligible if eligible else None,
        "class_imbalance_ratio": max(affected, unaffected) / min_class if min_class else None,
        "duplicate_related_exclusions": len(duplicate_exclusions),
        "not_evaluable_by_reason": dict(Counter(reason for item in invalid for reason in item.get("reason_codes", []))),
    }


def classify_scenario_support(split_statistics):
    eval_splits = ("validation", "test")
    unsupported = [split for split in eval_splits if split not in split_statistics or
                   split_statistics[split]["affected_record_count"] < MIN_EVALUABLE_AFFECTED_PER_EVAL_SPLIT or
                   split_statistics[split]["unaffected_record_count"] < MIN_EVALUABLE_UNAFFECTED_PER_EVAL_SPLIT]
    return {
        "status": "LOW_SUPPORT" if unsupported else "SUPPORTED",
        "evaluation_splits_below_support": unsupported,
        "minimum_affected_per_evaluation_split": MIN_EVALUABLE_AFFECTED_PER_EVAL_SPLIT,
        "minimum_unaffected_per_evaluation_split": MIN_EVALUABLE_UNAFFECTED_PER_EVAL_SPLIT,
    }
