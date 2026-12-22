import pytest

from truthlens.ml.models import candidates


def test_bounded_candidate_grid_and_unknown_family():
    config = {"families": {"M01": {"C": [.1, 1, 10]}}}
    assert len(candidates("M01", config, 42)) == 3
    with pytest.raises(ValueError, match="unsupported"):
        candidates("M99", config, 42)
