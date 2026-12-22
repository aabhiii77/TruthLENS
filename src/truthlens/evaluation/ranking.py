"""Deterministic rank ordering, fixed review budgets and retrospective targets."""
import math

TARGET_RECALLS = (0.80, 0.90, 0.95, 1.0)


def requested_count(population, budget):
    """Round half up to nearest record; zero allowed for very small populations."""
    return min(population, int(math.floor(population * float(budget) + 0.5)))


def rank_predictions(predictions):
    identifiers = [row["record_id"] for row in predictions]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("duplicate prediction identifiers")
    for row in predictions:
        score = row["ranking_score"]
        if not isinstance(score, (int, float)) or isinstance(score, bool) or not math.isfinite(score):
            raise ValueError("ranking score must be finite numeric")
    return sorted(predictions, key=lambda row: (-row["ranking_score"], row["record_id"]))


def select_at_budget(ranked, budget):
    count = requested_count(len(ranked), budget)
    return [row["record_id"] for row in ranked[:count]], count


def minimum_recall_budgets(ranked, labels):
    eligible = list(ranked)
    positive_count = sum(labels.get(row["record_id"]) == 1 for row in eligible)
    result = {}
    for target in TARGET_RECALLS:
        key = f"{int(target * 100)}%"
        if not positive_count:
            result[key] = {"status": "UNDEFINED", "reason": "no affected records", "selected_count": None, "actual_budget": None}
            continue
        required = math.ceil(target * positive_count)
        found, needed = 0, None
        for count, row in enumerate(eligible, 1):
            if labels.get(row["record_id"]) == 1:
                found += 1
            if found >= required:
                needed = count
                break
        result[key] = ({"status": "REACHED", "reason": None, "selected_count": needed,
                        "actual_budget": needed / len(ranked) if ranked else None}
                       if needed is not None else {"status": "NOT_REACHED", "reason": "target not achievable", "selected_count": None, "actual_budget": None})
    return result
