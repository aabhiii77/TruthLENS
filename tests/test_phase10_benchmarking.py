import pytest

from truthlens.benchmarking.comparison import policy_target
from truthlens.benchmarking.cost_model import break_even, estimate_cost
from truthlens.benchmarking.efficiency import efficiency
from truthlens.benchmarking.sensitivity import cost_grid


def test_review_all_cannot_stop_after_reviewing_the_required_positive_count():
    assert policy_target("P01", 1000, 62) == {
        "minimum_reviews": 1000, "review_workload": 1.0,
        "missed_at_target": 0, "status": "REACHED",
    }


def test_review_none_cannot_reach_positive_recall():
    assert policy_target("P02", 1000, 62) == {
        "minimum_reviews": None, "review_workload": None,
        "missed_at_target": 62, "status": "NOT_REACHED",
    }


def test_fixed_policy_with_no_affected_records_has_undefined_recall():
    for policy in ("P01", "P02"):
        row = policy_target(policy, 1000, 0)
        assert row["status"] == "UNDEFINED"
        assert row["minimum_reviews"] is None and row["review_workload"] is None


def test_efficiency_avoids_zero_denominator_and_reports_misses():
    assert efficiency(100, 10, 0, 0)["discoveries_per_100_reviews"] is None
    result = efficiency(100, 10, 20, 7)
    assert result["missed"] == 3
    assert result["recall"] == .7


@pytest.mark.parametrize("kwargs", [
    {"population": -1, "prevalence": .1, "review_rate": .2, "review_minutes": 1, "hourly_rate": 1},
    {"population": 2, "prevalence": 1.1, "review_rate": .2, "review_minutes": 1, "hourly_rate": 1},
    {"population": 2, "prevalence": .1, "review_rate": 1.1, "review_minutes": 1, "hourly_rate": 1},
    {"population": 2, "prevalence": .1, "review_rate": .2, "review_minutes": -1, "hourly_rate": 1},
])
def test_cost_rejects_invalid_inputs(kwargs):
    with pytest.raises(ValueError):
        estimate_cost(**kwargs)


def test_cost_components_are_additive_and_approval_is_incremental():
    result = estimate_cost(population=1000, prevalence=.1, review_rate=.2,
        review_minutes=4, hourly_rate=60, setup_cost=10, engine_cost_per_1000=2,
        infrastructure_cost=3, qa_rate=.1, qa_minutes=2, approval_minutes=.5,
        missed_record_penalty=5, missed_records=2)
    assert result["reviewed_records"] == 200
    assert result["qa_records"] == 20
    assert result["total_cost"] == 800 + 100 + 40 + 10 + 2 + 3 + 10


def test_break_even_can_be_undefined_and_deterministic_sensitivity():
    br = break_even(population=1000, manual_review_rate=.2, proposed_review_rate=.5,
        review_minutes=2, hourly_rate=1, setup_cost=100)
    assert br["minimum_population_break_even"] is None
    viable = break_even(population=1000, manual_review_rate=1, proposed_review_rate=.2,
        review_minutes=4, hourly_rate=500, setup_cost=1000, qa_rate=.1, qa_minutes=2)
    assert viable["minimum_population_break_even"] == 38
    assert viable["manual_minus_proposed"] == pytest.approx(25333.3333333333)
    base = dict(population=100, prevalence=.1, review_rate=.2, review_minutes=2,
        hourly_rate=10)
    axis = {"review_minutes": [1, 2]}
    assert cost_grid(base, axis) == cost_grid(base, axis)
    with pytest.raises(ValueError):
        cost_grid(base, {"currency": ["INR"]})
