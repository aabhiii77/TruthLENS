"""Resolve numerical policy presets against immutable registered definitions."""

import json
from typing import Literal

from pydantic import BaseModel, Field

from truthlens.guidelines.registry import canonical_sha256

PRESETS = {
    "toxicity-expansion": ("A01", "Toxicity threshold expansion"),
    "toxicity-contraction": ("A02", "Toxicity threshold contraction"),
    "insult-expansion": ("A03", "Insult threshold expansion"),
    "identity-attack-expansion": ("A04", "Identity-attack threshold expansion"),
}


class PresetRule(BaseModel):
    field: Literal[
        "toxicity", "severe_toxicity", "obscene", "threat", "insult",
        "identity_attack", "sexual_explicit",
    ]
    operator: Literal[">=", ">", "<=", "<", "==", "!="]
    threshold: float = Field(ge=0, le=1)


class PresetVersion(BaseModel):
    rule: PresetRule
    guideline_id: str | None
    sha256: str | None


class PolicyPreset(BaseModel):
    id: str
    title: str
    previous: PresetVersion
    updated: PresetVersion
    status: Literal["READY", "NEEDS_CONFIRMATION", "CONFLICT"]
    conflicting_ids: list[str]
    ml_setting_1_available: bool


class PolicyPresetList(BaseModel):
    instance_id: str
    items: list[PolicyPreset]


class PresetActivation(BaseModel):
    confirm: Literal[True]


def policy_behavior(guideline):
    return tuple(
        guideline.get(key)
        for key in (
            "target_attribute", "rule_type", "rule",
            "missing_value_policy", "uncertain_case_policy",
        )
    )


def resolve_preset(preset_id, registry, rows, trusted):
    scenario_id, title = PRESETS[preset_id]
    scenario = registry.scenarios[scenario_id]
    definitions = (scenario.previous_guideline, scenario.updated_guideline)
    conflicts, unresolved, selected = [], [], []
    registered = [(row, json.loads(row["content_json"])) for row in rows]
    by_id = {row["id"]: guideline for row, guideline in registered}
    # Model signatures bind the complete canonical versions. Create those versions only
    # when needed for trusted ML and when all existing canonical IDs can be preserved.
    needs_model_versions = bool(
        trusted and registry.compatible(*definitions, "SETTING_1")[0]
        and all(by_id.get(item["guideline_id"], item) == item for item in definitions)
    )
    for definition in definitions:
        canonical_id = definition["guideline_id"]
        canonical_row = next((row for row, _ in registered if row["id"] == canonical_id), None)
        equivalent = [
            (row, guideline) for row, guideline in registered
            if policy_behavior(guideline) == policy_behavior(definition)
        ]
        match = next(
            ((row, guideline) for row, guideline in equivalent if row["id"] == canonical_id),
            equivalent[0] if equivalent and not needs_model_versions else None,
        )
        if canonical_row and not any(row["id"] == canonical_id for row, _ in equivalent):
            conflicts.append(canonical_id)
        if match is None:
            unresolved.append(definition)
        selected.append(match)

    blocked = any(definition["guideline_id"] in conflicts for definition in unresolved)
    pair = [match[1] if match is not None else definition
            for definition, match in zip(definitions, selected, strict=True)]
    eligible = not blocked and trusted and registry.compatible(*pair, "SETTING_1")[0] is not None
    versions = [
        PresetVersion(
            rule=PresetRule(**definition["rule"]),
            guideline_id=match[0]["id"] if match is not None else None,
            sha256=canonical_sha256(match[1]) if match is not None else None,
        )
        for definition, match in zip(definitions, selected, strict=True)
    ]
    return PolicyPreset(
        id=preset_id,
        title=title,
        previous=versions[0],
        updated=versions[1],
        status="CONFLICT" if blocked else "NEEDS_CONFIRMATION" if unresolved else "READY",
        conflicting_ids=conflicts,
        ml_setting_1_available=eligible,
    ), unresolved
