import pytest
from scipy.sparse import issparse

from truthlens.ml.features import candidate_texts, make_vectorizer, matrix_for, normalize_text


def row(text, label=0):
    return {"record_id": "x", "source_dataset_id": "d", "source_dataset_revision": "r", "source_split": "train", "scenario_id": "A01", "previous_guideline": {}, "updated_guideline": {}, "text": text, "previous_label": label}


def test_unicode_whitespace_and_negation_are_preserved():
    assert normalize_text("e\u0301\tNOT bad") == "é NOT bad"


def test_sparse_features_and_setting_two_label_column():
    config = {"ngram_range": [1, 2], "max_features": 20, "min_df": 1, "sublinear_tf": True}
    vectorizer = make_vectorizer(config)
    one = matrix_for([{k:v for k,v in row("not kind").items() if k != "previous_label"}, {k:v for k,v in row("kind").items() if k != "previous_label"}], "SETTING_1", vectorizer, fit=True)
    two = matrix_for([row("not kind", 1)], "SETTING_2", vectorizer)
    assert issparse(one) and issparse(two)
    assert two.shape[1] == one.shape[1] + 1


def test_forbidden_fields_and_bad_text_rejected():
    with pytest.raises(ValueError, match="unauthorized"):
        candidate_texts([row("fine") | {"updated_label": 1}], "SETTING_1")
    with pytest.raises(ValueError, match="text"):
        normalize_text(None)
