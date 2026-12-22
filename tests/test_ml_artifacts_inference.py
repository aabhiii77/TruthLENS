import hashlib
import json

import joblib
import pytest
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression

from truthlens.ml.inference import predict


def test_local_inference_and_checksum_gate(tmp_path):
    vectorizer = TfidfVectorizer()
    matrix = vectorizer.fit_transform(["kind words", "awful words", "nice text", "bad text"])
    estimator = LogisticRegression().fit(matrix, [0, 1, 0, 1])
    bundle = {"model": estimator, "vectorizer": vectorizer, "model_id": "tiny", "scenario": "A01", "setting": "SETTING_1", "family": "M01"}
    artifact = tmp_path / "tiny.joblib"
    joblib.dump(bundle, artifact)
    checksum = hashlib.sha256(artifact.read_bytes()).hexdigest()
    (tmp_path / "run_manifest.json").write_text(json.dumps({"models": {"A01|SETTING_1": {"model_id": "tiny", "path": artifact.name, "sha256": checksum}}}))
    output = predict(tmp_path, "opaque", "awful words", "A01", "SETTING_1")
    assert output["record_id"] == "opaque" and output["probability_status"] == "UNCALIBRATED"
    artifact.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="checksum"):
        predict(tmp_path, "opaque", "awful words", "A01", "SETTING_1")


def test_setting_two_requires_binary_previous_label(tmp_path):
    with pytest.raises(ValueError, match="previous_label"):
        predict(tmp_path, "x", "text", "A01", "SETTING_2")
