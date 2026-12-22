from truthlens.config import LABELS
from truthlens.datasets.validation import audit_records, cross_split_overlap, duplicate_score_conflicts, score_error


def good(text="example", **updates):
    row = {"text": text, **{key: 0.0 for key in LABELS}}
    row.update(updates)
    return row


def test_valid_record_and_distribution():
    report = audit_records([good(toxicity=1.0), good("other", toxicity=0.0)], "train")
    score = report["annotations"]["toxicity"]
    assert report["error_count"] == 0
    assert score["mean"] == 0.5 and score["median"] == 0.5
    assert score["zero_count"] == score["one_count"] == 1
    assert sum(score["bins"].values()) == 2


def test_missing_empty_and_bad_text():
    missing = {key: 0.0 for key in LABELS}
    bad = good(17)
    report = audit_records([missing, good("  "), bad])
    assert report["text"]["missing"] == 1
    assert report["text"]["empty_or_whitespace"] == 1
    assert report["text"]["invalid_type"] == 1
    assert report["error_count"] == 3
    assert report["observed_field_types"]["text"] == ["int", "missing", "str"]


def test_null_text_and_null_annotation_distinguished_from_missing():
    row = good(None)
    row["toxicity"] = None
    del row["insult"]
    report = audit_records([row])
    assert report["text"]["missing"] == 0 and report["text"]["null"] == 1
    assert report["annotations"]["toxicity"]["null_count"] == 1
    assert report["annotations"]["insult"]["missing_count"] == 1


def test_empty_valid_distribution_has_no_nonfinite_summary():
    row = good()
    for label in LABELS:
        row[label] = float("nan")
    stats = audit_records([row])["annotations"]["toxicity"]
    assert stats["n_valid"] == 0 and stats["invalid_count"] == 1
    assert stats["mean"] is None and stats["stdev_sample"] is None


def test_missing_labels_and_score_validation():
    row = good()
    del row["insult"]
    row["toxicity"] = -0.1
    row["threat"] = float("nan")
    row["obscene"] = float("inf")
    row["identity_attack"] = "nope"
    row["sexual_explicit"] = True
    codes = {(e["field"], e["code"]) for e in audit_records([row])["errors"] if "field" in e}
    assert ("insult", "missing") in codes
    assert ("toxicity", "out_of_range") in codes
    assert ("threat", "non_finite") in codes
    assert ("obscene", "non_finite") in codes
    assert ("identity_attack", "non_numeric") in codes
    assert ("sexual_explicit", "non_numeric") in codes


def test_bool_rejected_and_numeric_ranges():
    assert score_error(True) == "non_numeric"
    assert score_error(1.01) == "out_of_range"
    assert score_error(0) is None


def test_duplicates_cross_split_and_label_conflict():
    a = good("same", toxicity=0.2)
    b = good("same", toxicity=0.8)
    ta, tb = audit_records([a], "train"), audit_records([b], "test")
    assert cross_split_overlap({"train": ta, "test": tb})["train__test"]["unique_text_hash_overlap"] == 1
    assert duplicate_score_conflicts([a, b]) == 1
    assert audit_records([a, good("same")])["duplicates"]["exact_text_rows_after_first"] == 1


def test_non_object_record():
    assert audit_records([None])["errors"][0]["code"] == "record_not_object"
