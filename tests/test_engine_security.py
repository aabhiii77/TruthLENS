import pytest

from truthlens.engine.registry import ModelRegistry

pytestmark = pytest.mark.research_artifacts


def test_registry_marks_selected_nonconverged_model_ineligible():
    registry = ModelRegistry()
    entry = registry.model_entries[("A03", "SETTING_2")]
    assert entry["operational_eligibility"] == "REQUIRES_ADDITIONAL_VALIDATION"
    assert entry["artifact_checksum_verified"] is True
    assert registry.training_timestamp == "UNKNOWN"


def test_model_loader_rejects_path_traversal_before_deserialization():
    registry = ModelRegistry()
    entry = dict(registry.model_entries[("A01", "SETTING_1")])
    entry["artifact_location"] = "..\\outside.joblib"
    with pytest.raises((ValueError, OSError)):
        registry.load(entry)
