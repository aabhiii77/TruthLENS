"""Stable review-budget allocation with score-scale separation."""
from collections import defaultdict
import math


def requested_count(budget, population):
    if budget["type"] == "absolute":
        return budget["value"]
    return int(math.floor(population * budget["value"] + 0.5))


def set_review_status(row, selected):
    if selected:
        row["review_status"] = "SELECTED"
        row["review_priority"] = "MANDATORY" if row.get("review_mandatory") else "MODEL_RANKED"
    elif row.get("impact_status") == "ML_RANKED_UNVERIFIED":
        row["review_status"] = "DEFERRED_BY_BUDGET"
        row["review_priority"] = None
    elif row.get("impact_status") == "ABSTAINED":
        row["review_status"] = "UNRESOLVED_NOT_SELECTED"
        row["review_priority"] = None
    else:
        row["review_status"] = "NOT_REQUIRED_FOR_REVIEW_QUEUE"
        row["review_priority"] = None


def group_allocations(sizes, budget, population, mandatory):
    capacity = requested_count(budget, population)
    remaining = max(0, capacity - mandatory)
    allocations = {}
    # With no explicitly defined group budgets, divide remainder evenly; stable key order breaks remainders.
    groups = sorted(sizes)
    for group in groups:
        allocations[group] = 0
    if groups and remaining:
        base, extra = divmod(remaining, len(groups))
        for i, group in enumerate(groups):
            allocations[group] = min(sizes[group], base + (i < extra))
        spill = remaining - sum(allocations.values())
        for group in groups:
            add = min(spill, sizes[group] - allocations[group])
            allocations[group] += add
            spill -= add
    return allocations


def prioritize(results, budget):
    mandatory = [r for r in results if r.get("review_mandatory")]
    mandatory_ids = {r["record_id"] for r in mandatory}
    ml_groups = defaultdict(list)
    for row in results:
        if row.get("impact_status") == "ML_RANKED_UNVERIFIED" and row["record_id"] not in mandatory_ids:
            group = (row["model_id"], row["scenario_id"])
            ml_groups[group].append(row)
    sizes = {key: len(items) for key, items in ml_groups.items()}
    allocations = group_allocations(sizes, budget, len(results), len(mandatory))
    groups = sorted(sizes)
    selected_ids = set(mandatory_ids)
    for group in groups:
        ranked = sorted(ml_groups[group], key=lambda r: (-r["ranking_score"], r["record_id"]))
        for row in ranked[:allocations[group]]:
            selected_ids.add(row["record_id"])
    for row in results:
        set_review_status(row, row["record_id"] in selected_ids)
    return budget_summary(
        budget, len(results), len(mandatory), len(selected_ids-mandatory_ids),
        sum(r["review_status"] == "DEFERRED_BY_BUDGET" for r in results),
        sum(r["impact_status"] == "VERIFIED_AFFECTED" for r in results),
        [{"model_id": key[0], "scenario_id": key[1], "allocated": allocations[key], "available": len(ml_groups[key])} for key in groups],
    )


def budget_summary(budget, population, mandatory, ml_selected, deferred, affected, groups):
    capacity = requested_count(budget, population)
    selected = mandatory + ml_selected
    overflow = mandatory > capacity
    return {"requested_budget": budget, "requested_review_count": capacity,
            "eligible_review_count": mandatory + sum(group["available"] for group in groups),
            "mandatory_review_count": mandatory, "ml_selected_review_count": ml_selected,
            "selected_review_count": selected, "deferred_ml_count": deferred,
            "mandatory_overflow": overflow, "status": "BUDGET_INSUFFICIENT" if overflow else "ALLOCATED",
            "additional_capacity_required": max(0, mandatory-capacity),
            "group_allocations": groups,
            "review_workload": selected/population if population else 0.0,
            "workload_reduction": 1-selected/population if population else 0.0,
            "mathematically_verified_transition_count": affected}
