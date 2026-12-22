from truthlens.evaluation.ranking import minimum_recall_budgets, requested_count, select_at_budget


def test_budget_rounding_half_up_and_endpoints():
    assert requested_count(10, 0.05) == 1
    assert requested_count(50, 0.05) == 3
    assert requested_count(0, 1.0) == 0
    ranked = [{"record_id": "a", "ranking_score": 1}, {"record_id": "b", "ranking_score": 1},
              {"record_id": "c", "ranking_score": 0}]
    selected, count = select_at_budget(ranked, 0.5)
    assert (selected, count) == (["a", "b"], 2)
    assert select_at_budget(ranked, 0)[0] == []
    assert select_at_budget(ranked, 1)[0] == ["a", "b", "c"]


def test_minimum_recall_budget_and_unreachable_targets():
    ranked = [{"record_id": "a", "ranking_score": 4}, {"record_id": "b", "ranking_score": 3},
              {"record_id": "c", "ranking_score": 2}, {"record_id": "d", "ranking_score": 1}]
    labels = {"a": 1, "b": 0, "c": 1, "d": 0}
    targets = minimum_recall_budgets(ranked, labels)
    assert targets["80%"]["selected_count"] == 3
    assert targets["90%"]["selected_count"] == 3
    assert targets["95%"]["selected_count"] == 3
    assert targets["100%"]["selected_count"] == 3
    all_negative = minimum_recall_budgets(ranked, {rid: 0 for rid in labels})
    assert all_negative["95%"]["status"] == "UNDEFINED"


def test_minimum_review_count_includes_invalid_records_ahead_of_positive():
    ranked = [{"record_id": "invalid", "ranking_score": 3}, {"record_id": "positive", "ranking_score": 2},
              {"record_id": "negative", "ranking_score": 1}]
    targets = minimum_recall_budgets(ranked, {"invalid": None, "positive": 1, "negative": 0})
    assert targets["100%"]["selected_count"] == 2
