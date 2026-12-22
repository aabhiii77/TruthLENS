"""Strict validation for frozen JSON baseline configuration."""
import json
from pathlib import Path
import re

from truthlens.guidelines.registry import canonical_sha256

BASELINE_IDS = {"R01", "B01", "B02", "B03", "B04", "P01", "P02"}
SETTINGS = {"SETTING_1", "SETTING_2"}
ALLOWED_FIELDS = {
    "SETTING_1": {"record_id", "source_dataset_id", "source_dataset_revision", "source_split",
                  "scenario_id", "previous_guideline", "updated_guideline", "text"},
    "SETTING_2": {"record_id", "source_dataset_id", "source_dataset_revision", "source_split",
                  "scenario_id", "previous_guideline", "updated_guideline", "text", "previous_label"},
}
EXPECTED_BASELINES = {
    "R01": ("score_aware_reference", {"SETTING_R"}),
    "B01": ("score_blind_candidate", SETTINGS),
    "B02": ("score_blind_candidate", {"SETTING_2"}),
    "B03": ("score_blind_candidate", SETTINGS),
    "B04": ("score_blind_candidate", SETTINGS),
    "P01": ("operational_policy", SETTINGS),
    "P02": ("operational_policy", SETTINGS),
}
ALLOWED_BUDGETS = {0.05, 0.10, 0.20, 0.30, 0.50, 1.0}


def load_and_validate_config(path):
    try:
        config = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read baseline configuration: {exc}") from exc
    if not isinstance(config, dict) or set(config) != {"schema_version", "frozen", "random_seeds", "review_budgets", "baselines", "lexical_config"}:
        raise ValueError("baseline configuration has missing or unauthorized top-level keys")
    if config["schema_version"] != "1.0" or config["frozen"] is not True:
        raise ValueError("baseline configuration must use schema 1.0 and be frozen")
    seeds = config["random_seeds"]
    if not isinstance(seeds, list) or not seeds or any(isinstance(seed, bool) or not isinstance(seed, int) or seed < 0 for seed in seeds):
        raise ValueError("random_seeds must be a non-empty list of non-negative integers")
    if len(seeds) != len(set(seeds)):
        raise ValueError("random_seeds must not contain duplicates")
    budgets = config["review_budgets"]
    if not isinstance(budgets, list) or any(type(value) not in (int, float) or value not in ALLOWED_BUDGETS for value in budgets):
        raise ValueError("review_budgets contain unsupported values")
    if len(budgets) != len(set(budgets)) or budgets != sorted(budgets):
        raise ValueError("review_budgets must be unique and ascending")
    baselines = config["baselines"]
    if not isinstance(baselines, list):
        raise ValueError("baselines must be a list")
    seen = set()
    for item in baselines:
        if not isinstance(item, dict) or set(item) != {"baseline_id", "version", "category", "supported_settings", "required_fields", "ranking_method", "tie_breaking", "applicable_scenarios", "description"}:
            raise ValueError("baseline definition has missing or unauthorized fields")
        bid = item["baseline_id"]
        if bid not in BASELINE_IDS or bid in seen:
            raise ValueError(f"unsupported or duplicate baseline identifier: {bid}")
        seen.add(bid)
        category, settings = EXPECTED_BASELINES[bid]
        if (item["version"] != "1.0" or item["category"] != category or
                not isinstance(item["supported_settings"], list) or
                any(not isinstance(setting, str) for setting in item["supported_settings"]) or
                len(item["supported_settings"]) != len(set(item["supported_settings"])) or set(item["supported_settings"]) != settings):
            raise ValueError(f"invalid category or evaluation settings for {bid}")
        required = item["required_fields"]
        if not isinstance(required, list) or any(not isinstance(field, str) for field in required) or len(required) != len(set(required)):
            raise ValueError(f"invalid required-field list for {bid}")
        for setting in settings & SETTINGS:
            if not set(required).issubset(ALLOWED_FIELDS[setting]):
                raise ValueError(f"unauthorized input field declaration for {bid}")
            if setting == "SETTING_1" and set(required) != ALLOWED_FIELDS["SETTING_1"]:
                raise ValueError(f"{bid} must declare all Setting 1 input fields")
        if bid == "B02" and set(required) != ALLOWED_FIELDS["SETTING_2"]:
            raise ValueError("B02 must declare Setting 2 previous_label access")
        if "SETTING_R" in settings and item["required_fields"] != ["source_scores", "previous_guideline", "updated_guideline"]:
            raise ValueError("R01 must declare score-aware reference inputs")
        if item["tie_breaking"] != "record_id_ascending" and bid != "B01":
            raise ValueError(f"unsupported tie-breaking method for {bid}")
        if bid == "B01" and item["tie_breaking"] != "SHA-256(seed,record_id) descending; record_id ascending":
            raise ValueError("unsupported random tie-breaking method")
        if (not isinstance(item["applicable_scenarios"], list) or not item["applicable_scenarios"] or
                any(not isinstance(scenario, str) for scenario in item["applicable_scenarios"])):
            raise ValueError(f"missing applicable scenarios for {bid}")
        if set(item["applicable_scenarios"]) - {"A01", "A02", "A03", "A04", "A05"}:
            raise ValueError(f"unsupported scenario in baseline definition {bid}")
    if seen != BASELINE_IDS:
        raise ValueError(f"configuration must define exactly: {sorted(BASELINE_IDS)}")
    lexical = config["lexical_config"]
    if not isinstance(lexical, str) or not lexical:
        raise ValueError("lexical_config must identify a frozen JSON file")
    config["sha256"] = canonical_sha256({key: value for key, value in config.items() if key != "sha256"})
    return config


def load_and_validate_lexical_config(path):
    try:
        config = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read lexical baseline configuration: {exc}") from exc
    expected = {"version", "provenance", "matching", "ranking_direction", "categories", "not_applicable"}
    if not isinstance(config, dict) or set(config) != expected or config["version"] != "1.0":
        raise ValueError("lexical configuration schema/version is invalid")
    if not isinstance(config["provenance"], str) or not config["provenance"] or not isinstance(config["matching"], str) or not isinstance(config["ranking_direction"], str):
        raise ValueError("lexical configuration must document provenance, matching, and ranking direction")
    if not isinstance(config["categories"], dict) or set(config["categories"]) != {"toxicity", "insult", "threat"}:
        raise ValueError("lexical configuration must define toxicity, insult, and threat categories only")
    for name, terms in config["categories"].items():
        if (not isinstance(terms, list) or not terms or
                any(not isinstance(term, str) or not re.fullmatch(r"[a-z]+(?:'[a-z]+)?", term) for term in terms) or
                len(terms) != len(set(terms))):
            raise ValueError(f"invalid or duplicate token in lexical category {name}")
    if (not isinstance(config["not_applicable"], dict) or
            set(config["not_applicable"]) != {"identity_attack"} or
            not isinstance(config["not_applicable"]["identity_attack"], str) or
            not config["not_applicable"]["identity_attack"]):
        raise ValueError("identity_attack must have an explicit not-applicable explanation")
    return config


def select_review_budgets(configured, requested=None):
    values = list(configured if requested is None else requested)
    if (not values or any(type(value) not in (int, float) or float(value) not in set(map(float, configured)) for value in values)
            or len(values) != len(set(values)) or values != sorted(values)):
        raise ValueError("review budgets must be unique, ascending values from the frozen configured budgets")
    return [float(value) for value in values]


def candidate_view(row, setting):
    if setting not in SETTINGS:
        raise ValueError(f"unsupported candidate setting: {setting}")
    allowed = ALLOWED_FIELDS[setting]
    if not isinstance(row, dict) or set(row) != allowed:
        raise ValueError(f"candidate input violates the {setting} field allowlist")
    if setting == "SETTING_1" and "previous_label" in row:
        raise ValueError("previous_label is unavailable in Setting 1")
    if row.get("source_split") not in {"train", "validation", "test"}:
        raise ValueError("invalid source split")
    if not isinstance(row.get("record_id"), str) or not isinstance(row.get("text"), str):
        raise ValueError("candidate record must contain a string record_id and text")
    if setting == "SETTING_2" and (type(row.get("previous_label")) is not int or row["previous_label"] not in (0, 1)):
        raise ValueError("Setting 2 previous_label must be binary")
    return {key: row[key] for key in allowed}
