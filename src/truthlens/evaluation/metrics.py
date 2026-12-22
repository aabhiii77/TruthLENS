"""Binary classification and ranking metrics with explicit undefined values."""
import math


def _binary_label(label):
    return type(label) is int and label in (0, 1)


def _safe_ratio(numerator, denominator, reason):
    return {"value": numerator / denominator, "status": "DEFINED", "reason": None} if denominator else {
        "value": None, "status": "UNDEFINED", "reason": reason}


def confusion_metrics(labels, selected_ids, all_ids):
    if len(all_ids) != len(set(all_ids)):
        raise ValueError("duplicate evaluation record identifiers")
    selected_ids = set(selected_ids)
    if not selected_ids.issubset(set(all_ids)):
        raise ValueError("prediction includes records outside the eligible population")
    tp = tn = fp = fn = invalid = 0
    for rid in all_ids:
        label = labels.get(rid)
        if not _binary_label(label):
            invalid += 1
            continue
        selected = rid in selected_ids
        if label == 1 and selected:
            tp += 1
        elif label == 0 and not selected:
            tn += 1
        elif label == 0 and selected:
            fp += 1
        else:
            fn += 1
    positives, negatives = tp + fn, tn + fp
    precision = _safe_ratio(tp, tp + fp, "no records selected")
    recall = _safe_ratio(tp, positives, "no affected records in evaluable population")
    f1 = _safe_ratio(2 * tp, 2 * tp + fp + fn, "precision and recall denominator is zero")
    tpr, tnr = recall, _safe_ratio(tn, negatives, "no unaffected records in evaluable population")
    balanced = {"value": (tpr["value"] + tnr["value"]) / 2, "status": "DEFINED", "reason": None} if tpr["value"] is not None and tnr["value"] is not None else {
        "value": None, "status": "UNDEFINED", "reason": "requires both positive and negative records"}
    fpr = _safe_ratio(fp, negatives, "no unaffected records in evaluable population")
    fnr = _safe_ratio(fn, positives, "no affected records in evaluable population")
    accuracy = _safe_ratio(tp + tn, positives + negatives, "no evaluable records")
    return {"tp": tp, "tn": tn, "fp": fp, "fn": fn, "invalid_label_count": invalid,
            "precision": precision, "recall": recall, "f1": f1, "accuracy": accuracy,
            "balanced_accuracy": balanced, "false_negative_rate": fnr, "false_positive_rate": fpr,
            "affected_record_prevalence": _safe_ratio(positives, positives + negatives, "no evaluable records"),
            "selected_count": len(selected_ids), "eligible_record_count": len(all_ids),
            "evaluable_record_count": positives + negatives,
            "review_workload": _safe_ratio(len(selected_ids), len(all_ids), "empty eligible population"),
            "review_workload_reduction": _safe_ratio(len(all_ids) - len(selected_ids), len(all_ids), "empty eligible population")}


def _wilson(successes, total, z=1.959963984540054):
    if not total:
        return None
    p = successes / total
    den = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / den
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / den
    return [max(0.0, centre - half), min(1.0, centre + half)]


def ranking_metrics(labels, ranked_predictions):
    """Calculate AP and trapezoidal PR area; missing predictions rank last."""
    seen = set()
    entries = []
    missing_score_ids = 0
    for prediction in ranked_predictions:
        rid, score = prediction["record_id"], prediction["ranking_score"]
        if rid in seen:
            raise ValueError(f"duplicate prediction for record_id {rid}")
        seen.add(rid)
        if not isinstance(score, (int, float)) or isinstance(score, bool) or not math.isfinite(score):
            raise ValueError("ranking score must be finite numeric")
        entries.append((rid, float(score)))
    unknown = seen - set(labels)
    if unknown:
        raise ValueError("predictions contain identifiers outside evaluation labels")
    missing = set(labels) - seen
    missing_score_ids += len(missing)
    entries.extend((rid, float("-inf")) for rid in missing)
    ordered = sorted(entries, key=lambda item: (-item[1], item[0]))
    valid_labels = {rid: label for rid, label in labels.items() if _binary_label(label)}
    positives, negatives = sum(x == 1 for x in valid_labels.values()), sum(x == 0 for x in valid_labels.values())
    if not positives:
        undefined = {"value": None, "status": "UNDEFINED", "reason": "no affected records in evaluable population"}
        return {"average_precision": undefined, "pr_auc_trapezoidal": undefined,
                "missing_prediction_count": missing_score_ids, "invalid_label_count": len(labels) - len(valid_labels),
                "ranking_population": len(ordered)}
    groups, idx = [], 0
    while idx < len(ordered):
        score = ordered[idx][1]
        end = idx
        while end < len(ordered) and ordered[end][1] == score:
            end += 1
        group = ordered[idx:end]
        valid = [(rid, valid_labels[rid]) for rid, _ in group if rid in valid_labels]
        groups.append((len(valid), sum(label == 1 for _, label in valid)))
        idx = end
    tp = fp = 0
    prior_recall = 0.0
    ap = 0.0
    prev_precision = 1.0
    auc = 0.0
    for n, p in groups:
        tp += p
        fp += n - p
        recall = tp / positives
        precision = tp / (tp + fp) if tp + fp else 1.0
        ap += (recall - prior_recall) * precision
        auc += (recall - prior_recall) * (precision + prev_precision) / 2
        prior_recall, prev_precision = recall, precision
    return {"average_precision": {"value": ap, "status": "DEFINED", "reason": None},
            "pr_auc_trapezoidal": {"value": auc, "status": "DEFINED", "reason": None},
            "missing_prediction_count": missing_score_ids, "invalid_label_count": len(labels) - len(valid_labels),
            "ranking_population": len(ordered), "affected_record_count": positives,
            "unaffected_record_count": negatives}


def recall_wilson_interval(tp, affected_count):
    return _wilson(tp, affected_count)
