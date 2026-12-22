import pytest

from truthlens.baselines.config import candidate_view
from truthlens.evaluation.evaluator import GROUND_TRUTH_FIELDS, _family_aggregates, _labels_from_gt


def test_forbidden_hidden_evaluation_fields_are_rejected():
    setting1 = {"record_id": "opaque", "source_dataset_id": "dataset", "source_dataset_revision": "r",
        "source_split": "test", "scenario_id": "A01", "previous_guideline": {}, "updated_guideline": {}, "text": "fixture"}
    candidate_view(setting1, "SETTING_1")
    for forbidden in ("toxicity", "updated_label", "impact_classification", "reference_rule_evaluation", "supporting_annotation_scores"):
        dirty = dict(setting1, **{forbidden: 1})
        with pytest.raises(ValueError, match="allowlist"):
            candidate_view(dirty, "SETTING_1")


def test_primary_family_aggregation_keeps_a01_a02_paired_and_drops_a05_and_other_categories():
    rows = []
    for scenario, recall in (("A01", 0.8), ("A02", 0.6), ("A03", 0.4), ("A04", 0.2), ("A05", 1.0)):
        rows.append({"primary_aggregation_included": scenario != "A05", "evaluation_category": "score_blind_candidate",
            "baseline_id": "B03", "evaluation_setting": "SETTING_1", "dataset_split": "test", "random_seed": None,
            "review_budget": 0.1, "scenario_id": scenario, "precision": recall, "recall": recall, "f1": recall,
            "accuracy": recall, "balanced_accuracy": recall, "average_precision": recall,
            "pr_auc_trapezoidal": recall, "actual_review_percentage": 0.1, "review_workload_reduction": 0.9})
    rows.append(dict(rows[0], evaluation_category="score_aware_reference", scenario_id="A03", recall=1.0))
    family, overall = _family_aggregates(rows)
    names = {item["scenario_family"] for item in family}
    assert names == {"A01_A02_DEPENDENT_FAMILY", "A03", "A04"}
    pair = next(item for item in family if item["scenario_family"] == "A01_A02_DEPENDENT_FAMILY")
    assert pair["scenario_count"] == 2
    assert pair["recall"] == pytest.approx(0.7)
    assert len(overall) == 1 and overall[0]["recall"] == pytest.approx((0.7 + 0.4 + 0.2) / 3)


def test_ground_truth_schema_is_separate_and_strict():
    ground_truth = {key: None for key in GROUND_TRUTH_FIELDS}
    ground_truth.update(record_id="fixture-id", scenario_id="A01", source_split="test",
                        impact_classification="NEGATIVE_TO_POSITIVE")
    assert _labels_from_gt([ground_truth], "A01", "test") == {"fixture-id": 1}
    dirty = dict(ground_truth, text="fixture only")
    with pytest.raises(ValueError, match="schema"):
        _labels_from_gt([dirty], "A01", "test")
