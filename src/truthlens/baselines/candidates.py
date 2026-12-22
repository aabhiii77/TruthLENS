"""Candidate algorithms receive only allowlisted benchmark input records."""
import hashlib
import re

from truthlens.baselines.config import candidate_view

TOKEN_RE = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?", re.ASCII)


def random_score(record_id, seed):
    digest = hashlib.sha256(f"truthlens-random-v1\0{seed}\0{record_id}".encode("utf-8")).hexdigest()
    return int(digest, 16)


def expansion_direction(previous, updated):
    """Return expansion/contraction for known monotone rule shapes, else None."""
    old_type, new_type = previous.get("rule_type"), updated.get("rule_type")
    old_rule, new_rule = previous.get("rule", {}), updated.get("rule", {})
    if old_type == new_type == "numerical_threshold":
        if old_rule.get("field") != new_rule.get("field") or old_rule.get("operator") != new_rule.get("operator"):
            return None
        op, before, after = old_rule["operator"], old_rule["threshold"], new_rule["threshold"]
        if before == after:
            return "unchanged"
        expands = after < before if op in {">", ">="} else after > before
        return "expansion" if expands else "contraction"
    if old_type == "numerical_threshold" and new_type == "logical_disjunction":
        terms = new_rule.get("rules", [])
        if any(term == old_rule for term in terms) and len(terms) > 1:
            return "expansion"
    return None


def previous_label_score(record):
    record = candidate_view(record, "SETTING_2")
    direction = expansion_direction(record["previous_guideline"], record["updated_guideline"])
    if direction == "expansion":
        return float(record["previous_label"] == 0), direction
    if direction == "contraction":
        return float(record["previous_label"] == 1), direction
    if direction == "unchanged":
        return 0.0, direction
    return None, "NOT_APPLICABLE"


def lexical_score(record, lexical_config):
    """Count distinct predefined lexicon terms; exact token matching only."""
    target = record["updated_guideline"]["target_attribute"]
    tokens = set(token.casefold() for token in TOKEN_RE.findall(record["text"]))
    categories = lexical_config["categories"]
    if target == "toxicity":
        matched = tokens & set(categories["toxicity"])
    elif target == "insult":
        matched = tokens & set(categories["insult"])
    elif target == "identity_attack":
        return None, "NOT_APPLICABLE: no identity lexicon established; identity mentions alone are not attack evidence"
    elif target == "composite_moderation":
        matched = tokens & (set(categories["toxicity"]) | set(categories["threat"]))
    else:
        return None, f"NOT_APPLICABLE: unsupported target attribute {target}"
    return len(matched), None


def score_candidate(baseline_id, raw_record, setting, config, lexical_config, seed=None):
    record = candidate_view(raw_record, setting)
    if baseline_id == "B01":
        return random_score(record["record_id"], seed), None
    if baseline_id == "B02":
        if setting != "SETTING_2":
            raise ValueError("B02 requires Setting 2")
        return previous_label_score(record)
    if baseline_id == "B03":
        return len(record["text"]), None
    if baseline_id == "B04":
        return lexical_score(record, lexical_config)
    raise ValueError(f"not a score-blind candidate baseline: {baseline_id}")
