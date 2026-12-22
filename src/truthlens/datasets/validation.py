"""Record-level validation and sample statistics; never prints source text."""
import hashlib
import math
import statistics
from collections import Counter, defaultdict

from truthlens.config import LABELS

BINS = ((0.0, 0.1), (0.1, 0.3), (0.3, 0.5), (0.5, 0.7), (0.7, 0.9), (0.9, 1.0))


def text_hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def score_error(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "non_numeric"
    number = float(value)
    if not math.isfinite(number):
        return "non_finite"
    if number < 0 or number > 1:
        return "out_of_range"
    return None


def audit_records(records, split="unknown"):
    records = list(records)
    errors, warnings, lengths, hashes = [], Counter(), [], Counter()
    values = {label: [] for label in LABELS}
    quality = {label: Counter() for label in LABELS}
    missing_text = null_text = empty_text = invalid_text_type = duplicate_rows = 0
    schema = sorted({key for row in records if isinstance(row, dict) for key in row})
    observed_types = {}
    for key in schema:
        names = set()
        for row in records:
            if isinstance(row, dict):
                names.add(type(row[key]).__name__ if key in row else "missing")
        observed_types[key] = sorted(names)
    for idx, row in enumerate(records):
        if not isinstance(row, dict):
            errors.append({"row": idx, "code": "record_not_object"})
            continue
        text_present = "text" in row
        if not text_present:
            missing_text += 1
            errors.append({"row": idx, "code": "missing_text", "field": "text"})
        else:
            text = row["text"]
            if text is None:
                null_text += 1
                errors.append({"row": idx, "code": "null_text", "field": "text"})
            elif not isinstance(text, str):
                invalid_text_type += 1
                errors.append({"row": idx, "code": "invalid_text_type", "field": "text"})
            elif not text.strip():
                empty_text += 1
                errors.append({"row": idx, "code": "empty_text", "field": "text"})
            else:
                lengths.append(len(text))
                digest = text_hash(text)
                duplicate_rows += int(hashes[digest] > 0)
                hashes[digest] += 1
        for label in LABELS:
            if label not in row:
                code = "missing"
            elif row[label] is None:
                code = "null"
            else:
                code = score_error(row[label])
            if code:
                quality[label][code] += 1
                warnings[f"{label}:{code}"] += 1
                errors.append({"row": idx, "code": code, "field": label})
            else:
                quality[label]["valid"] += 1
                values[label].append(float(row[label]))
    annotations = {}
    for label, vals in values.items():
        annotations[label] = {
            "n_valid": len(vals), "missing_count": quality[label]["missing"],
            "null_count": quality[label]["null"],
            "invalid_count": sum(quality[label][k] for k in ("non_numeric", "non_finite", "out_of_range")),
            "excluded_count": len(records) - len(vals),
            "min": min(vals) if vals else None, "max": max(vals) if vals else None,
            "mean": statistics.fmean(vals) if vals else None,
            "median": statistics.median(vals) if vals else None,
            "stdev_sample": statistics.stdev(vals) if len(vals) > 1 else (0.0 if vals else None),
            "zero_count": sum(v == 0 for v in vals), "one_count": sum(v == 1 for v in vals),
            "bins": {f"{lo:.1f}-{hi:.1f}": sum(lo <= v <= hi if hi == 1 else lo <= v < hi for v in vals) for lo, hi in BINS},
        }
    return {"split": split, "sample_rows": len(records), "observed_schema": schema,
            "observed_field_types": observed_types,
            "schema_validation": {"required_fields": ["text", *LABELS],
                                  "missing_required_fields": sorted(set(["text", *LABELS]) - set(schema)),
                                  "additional_fields_for_review": sorted(set(schema) - set(["text", *LABELS]))},
            "text": {"missing": missing_text, "null": null_text, "empty_or_whitespace": empty_text,
                     "invalid_type": invalid_text_type, "length_min": min(lengths) if lengths else None,
                     "length_max": max(lengths) if lengths else None, "length_mean": statistics.fmean(lengths) if lengths else None,
                     "length_median": statistics.median(lengths) if lengths else None},
            "duplicates": {"exact_text_rows_after_first": duplicate_rows}, "annotations": annotations,
            "error_count": len(errors), "errors": errors, "warning_counts": dict(warnings), "hashes": dict(hashes)}


def cross_split_overlap(audits):
    result, names = {}, list(audits)
    for i, left in enumerate(names):
        for right in names[i + 1:]:
            overlap = set(audits[left].get("hashes", {})) & set(audits[right].get("hashes", {}))
            result[f"{left}__{right}"] = {"unique_text_hash_overlap": len(overlap)}
    return result


def duplicate_score_conflicts(records):
    grouped = defaultdict(set)
    for row in records:
        text = row.get("text")
        if isinstance(text, str):
            grouped[text_hash(text)].add(tuple(row.get(label) for label in LABELS))
    return sum(len(scores) > 1 for scores in grouped.values())
