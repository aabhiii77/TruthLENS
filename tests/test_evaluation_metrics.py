import math

import pytest

from truthlens.evaluation.metrics import confusion_metrics, ranking_metrics


def test_known_confusion_matrix_and_workload():
    labels = {"a": 1, "b": 1, "c": 0, "d": 0, "e": 1, "f": 0}
    metrics = confusion_metrics(labels, {"a", "c", "e"}, list(labels))
    assert (metrics["tp"], metrics["tn"], metrics["fp"], metrics["fn"]) == (2, 2, 1, 1)
    assert metrics["precision"]["value"] == pytest.approx(2 / 3)
    assert metrics["recall"]["value"] == pytest.approx(2 / 3)
    assert metrics["f1"]["value"] == pytest.approx(2 / 3)
    assert metrics["accuracy"]["value"] == pytest.approx(2 / 3)
    assert metrics["balanced_accuracy"]["value"] == pytest.approx(2 / 3)
    assert metrics["false_negative_rate"]["value"] == pytest.approx(1 / 3)
    assert metrics["false_positive_rate"]["value"] == pytest.approx(1 / 3)
    assert metrics["review_workload_reduction"]["value"] == 0.5


def test_average_precision_is_distinct_from_trapezoidal_pr_auc():
    labels = {"a": 1, "b": 0, "c": 1, "d": 0}
    ranked = [{"record_id": rid, "ranking_score": score} for rid, score in [("a", 4), ("b", 3), ("c", 2), ("d", 1)]]
    metrics = ranking_metrics(labels, ranked)
    assert metrics["average_precision"]["value"] == pytest.approx(5 / 6)
    assert metrics["pr_auc_trapezoidal"]["value"] == pytest.approx(19 / 24)
    assert metrics["average_precision"]["value"] != metrics["pr_auc_trapezoidal"]["value"]


def test_undefined_denominators_empty_and_class_degenerate_inputs():
    empty = confusion_metrics({}, set(), [])
    assert empty["precision"]["status"] == "UNDEFINED"
    assert empty["recall"]["value"] is None
    assert confusion_metrics({"a": 1}, set(), ["a"])["precision"]["reason"] == "no records selected"
    no_positive = ranking_metrics({"a": 0}, [{"record_id": "a", "ranking_score": 1}])
    assert no_positive["average_precision"]["status"] == "UNDEFINED"
    all_positive = confusion_metrics({"a": 1, "b": 1}, {"a"}, ["a", "b"])
    assert all_positive["balanced_accuracy"]["status"] == "UNDEFINED"
    assert all_positive["false_positive_rate"]["value"] is None


def test_not_evaluable_and_missing_predictions_are_accounted_for():
    labels = {"a": 1, "b": None, "c": 0}
    metric = confusion_metrics(labels, {"a"}, list(labels))
    assert metric["invalid_label_count"] == 1
    ranked = ranking_metrics(labels, [{"record_id": "a", "ranking_score": 1}])
    assert ranked["missing_prediction_count"] == 2
    assert ranked["invalid_label_count"] == 1


def test_invalid_prediction_ids_duplicates_and_nonfinite_scores_are_rejected():
    labels = {"a": 1, "b": 0}
    with pytest.raises(ValueError, match="duplicate prediction"):
        ranking_metrics(labels, [{"record_id": "a", "ranking_score": 1}, {"record_id": "a", "ranking_score": 0}])
    with pytest.raises(ValueError, match="finite"):
        ranking_metrics(labels, [{"record_id": "a", "ranking_score": math.nan}])
    with pytest.raises(ValueError, match="outside"):
        ranking_metrics(labels, [{"record_id": "x", "ranking_score": 1}])
    with pytest.raises(ValueError, match="duplicate evaluation"):
        confusion_metrics(labels, set(), ["a", "a"])
