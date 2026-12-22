import json

import pytest

from truthlens.ml.training import evaluate_split


def test_completed_test_evaluation_is_refused(tmp_path):
    model_dir = tmp_path / "models"
    model_dir.mkdir()
    (model_dir / "run_manifest.json").write_text(json.dumps({"test_evaluation": "COMPLETED"}))
    with pytest.raises(ValueError, match="already started"):
        evaluate_split(tmp_path / "missing", model_dir, tmp_path, "test", tmp_path / "missing-config")
