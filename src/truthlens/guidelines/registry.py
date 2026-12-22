"""Load and checksum versioned guideline scenarios from JSON files."""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path

from truthlens.guidelines.schema import validate_scenario


@dataclass(frozen=True)
class RegisteredScenario:
    scenario_id: str
    purpose: str
    previous_guideline: dict
    updated_guideline: dict
    scenario_sha256: str
    guideline_checksums: dict
    source_path: str


def canonical_sha256(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def load_registry(directory):
    paths = sorted(Path(directory).rglob("*.json"))
    if not paths:
        raise ValueError(f"no guideline scenario JSON files found in {directory}")
    scenarios, seen_ids = {}, set()
    for path in paths:
        if path.name == "semantic_annotation_record.schema.json":
            continue
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"invalid guideline JSON {path}: {exc}") from exc
        validate_scenario(raw)
        sid = raw["scenario_id"]
        if sid in scenarios:
            raise ValueError(f"duplicate scenario identifier: {sid}")
        guideline_checksums = {}
        for key in ("previous_guideline", "updated_guideline"):
            guideline = raw[key]
            gid = guideline["guideline_id"]
            if gid in seen_ids:
                raise ValueError(f"duplicate guideline identifier: {gid}")
            seen_ids.add(gid)
            guideline_checksums[gid] = canonical_sha256(guideline)
        scenarios[sid] = RegisteredScenario(
            scenario_id=sid, purpose=raw["purpose"],
            previous_guideline=raw["previous_guideline"], updated_guideline=raw["updated_guideline"],
            scenario_sha256=canonical_sha256(raw), guideline_checksums=guideline_checksums,
            source_path=str(path),
        )
    return scenarios
