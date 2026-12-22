from truthlens.engine.migration import proposals


def test_ml_review_never_contains_a_proposed_label():
    row = {"record_id": "r", "impact_status": "ML_RANKED_UNVERIFIED", "review_status": "SELECTED", "review_priority": "MODEL_RANKED",
           "model_id": "m", "reason_codes": ["MODEL_RANKING_ONLY"]}
    migrations, review = proposals([row])
    assert migrations == []
    assert review[0]["proposed_updated_label"] is None
    assert review[0]["executed"] is False
