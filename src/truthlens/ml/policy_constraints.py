"""Constraints derived only from the validated declarative rule definitions."""
from truthlens.baselines.candidates import expansion_direction


def apply_constraint(scores, rows):
    if len(scores) != len(rows):
        raise ValueError("score and row counts differ")
    output, reasons = [], []
    for score, row in zip(scores, rows, strict=True):
        direction = expansion_direction(row["previous_guideline"], row["updated_guideline"])
        label = row.get("previous_label")
        constrained = direction == "expansion" and label == 1 or direction == "contraction" and label == 0
        output.append(float("-1e12") if constrained else float(score))
        reasons.append("POLICY_MONOTONICITY" if constrained else "NONE")
    return output, reasons
