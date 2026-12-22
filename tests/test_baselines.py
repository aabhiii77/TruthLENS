import json
from pathlib import Path

import pytest

from truthlens.baselines.candidates import expansion_direction, lexical_score, previous_label_score, random_score, score_candidate
from truthlens.baselines.config import (candidate_view, load_and_validate_config,
                                       load_and_validate_lexical_config, select_review_budgets)
from truthlens.guidelines.registry import load_registry

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = load_registry(ROOT / "configs/guidelines")
LEXICAL = json.loads((ROOT / "configs/lexical_v1.json").read_text(encoding="utf-8"))


def row(setting="SETTING_1", scenario="A01", text="a short comment", previous_label=None):
    item = {"record_id": "opaque-id", "source_dataset_id": "google/civil_comments",
        "source_dataset_revision": "r" * 40, "source_split": "validation", "scenario_id": scenario,
        "previous_guideline": REGISTRY[scenario].previous_guideline,
        "updated_guideline": REGISTRY[scenario].updated_guideline, "text": text}
    if setting == "SETTING_2":
        item["previous_label"] = previous_label if previous_label is not None else 0
    return item


def test_frozen_config_and_strict_config_validation(tmp_path):
    config = load_and_validate_config(ROOT / "configs/baselines.json")
    assert config["frozen"] is True
    assert [item["baseline_id"] for item in config["baselines"]] == ["R01", "B01", "B02", "B03", "B04", "P01", "P02"]
    raw = json.loads((ROOT / "configs/baselines.json").read_text(encoding="utf-8"))
    raw["random_seeds"] = [42, 42]
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValueError, match="duplicates"):
        load_and_validate_config(path)
    raw = json.loads((ROOT / "configs/baselines.json").read_text(encoding="utf-8"))
    raw["expression"] = "__import__('os')"
    path.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValueError, match="unauthorized"):
        load_and_validate_config(path)


def test_lexical_config_rejects_malformed_executable_or_unprovenanced_terms(tmp_path):
    raw = json.loads((ROOT / "configs/lexical_v1.json").read_text(encoding="utf-8"))
    raw["categories"] = None
    path = tmp_path / "bad_lexical.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValueError, match="categories"):
        load_and_validate_lexical_config(path)


def test_review_budget_cli_subset_must_be_valid_unique_and_ordered():
    defaults = [0.05, 0.1, 0.2, 0.3, 0.5, 1.0]
    assert select_review_budgets(defaults, [0.1, 0.3]) == [0.1, 0.3]
    with pytest.raises(ValueError, match="frozen configured"):
        select_review_budgets(defaults, [0.15])
    with pytest.raises(ValueError, match="unique, ascending"):
        select_review_budgets(defaults, [0.2, 0.1])


def test_random_ranking_is_deterministic_and_seeded():
    assert random_score("same", 42) == random_score("same", 42)
    assert random_score("same", 42) != random_score("same", 43)


def test_previous_label_priority_respects_monotone_direction_and_setting():
    expand = row("SETTING_2", "A01", previous_label=0)
    assert expansion_direction(expand["previous_guideline"], expand["updated_guideline"]) == "expansion"
    assert previous_label_score(expand) == (1.0, "expansion")
    expand["previous_label"] = 1
    assert previous_label_score(expand) == (0.0, "expansion")
    contract = row("SETTING_2", "A02", previous_label=1)
    assert previous_label_score(contract) == (1.0, "contraction")
    unsupported = row("SETTING_2", "A01")
    unsupported["updated_guideline"] = dict(unsupported["previous_guideline"])
    unsupported["updated_guideline"]["rule"] = {"field": "insult", "operator": ">=", "threshold": 0.2}
    assert expansion_direction(unsupported["previous_guideline"], unsupported["updated_guideline"]) is None


def test_composite_expansion_is_supported_by_rule_semantics():
    scenario = REGISTRY["A05"]
    assert expansion_direction(scenario.previous_guideline, scenario.updated_guideline) == "expansion"
    assert previous_label_score(row("SETTING_2", "A05", previous_label=0)) == (1.0, "expansion")


def test_text_length_and_lexical_rankings_are_transparent_and_handle_empty_text():
    short = row(text="hi")
    long = row(text="this is longer")
    assert score_candidate("B03", short, "SETTING_1", {}, LEXICAL)[0] < score_candidate("B03", long, "SETTING_1", {}, LEXICAL)[0]
    assert lexical_score(row(text=""), LEXICAL) == (0, None)
    assert lexical_score(row(text="IDIOT, idiot; stupid."), LEXICAL)[0] == 2
    assert lexical_score(row("SETTING_1", "A04", "I mention a group"), LEXICAL)[0] is None


def test_setting_allowlists_reject_forbidden_and_previous_label_fields():
    candidate_view(row(), "SETTING_1")
    with pytest.raises(ValueError, match="allowlist"):
        candidate_view(row("SETTING_2"), "SETTING_1")
    dirty = row()
    dirty["impact_classification"] = "NEGATIVE_TO_POSITIVE"
    with pytest.raises(ValueError, match="allowlist"):
        candidate_view(dirty, "SETTING_1")
    with pytest.raises(ValueError, match="Setting 2"):
        score_candidate("B02", row(), "SETTING_1", {}, LEXICAL)
