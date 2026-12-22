from truthlens.engine.prioritization import prioritize


def row(rid, score, model="m", scenario="A01", mandatory=False):
    return {"record_id": rid, "ranking_score": score, "model_id": model, "scenario_id": scenario,
            "impact_status": "ABSTAINED" if mandatory else "ML_RANKED_UNVERIFIED", "review_mandatory": mandatory}


def test_percent_budget_stable_ties_and_incompatible_groups():
    rows = [row("b", 1, "m1"), row("a", 1, "m1"), row("c", 99, "m2", "A02"), row("d", .5, "m2", "A02")]
    summary = prioritize(rows, {"type": "percent", "value": .5})
    assert summary["requested_review_count"] == 2
    assert len(summary["group_allocations"]) == 2
    assert sum(x["review_status"] == "SELECTED" for x in rows) == 2


def test_mandatory_overflow_is_preserved_and_reported():
    rows = [row("required", 0, mandatory=True), row("other", 1)]
    summary = prioritize(rows, {"type": "absolute", "value": 0})
    assert summary["status"] == "BUDGET_INSUFFICIENT"
    assert summary["selected_review_count"] == 1
    assert summary["additional_capacity_required"] == 1
