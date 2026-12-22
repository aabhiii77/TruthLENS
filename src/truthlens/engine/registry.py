"""Compatibility and trust registry for the existing Phase 4 artifacts."""

from datetime import datetime, timezone
import json
from pathlib import Path
import platform

import joblib
import numpy
import scipy
import sklearn

from truthlens.benchmark.builder import sha256_file
from truthlens.engine.comparison import compare_guidelines
from truthlens.guidelines.registry import canonical_sha256, load_registry


class ModelRegistry:
    def __init__(self, model_dir=None, results_path=None, guideline_dir=None):
        from truthlens.runtime import load_engine_config, guideline_directory

        config = load_engine_config()
        model_dir = model_dir or config["model_dir"]
        results_path = results_path or config.get("model_registry_source")
        guideline_dir = guideline_dir or config.get("guideline_dir") or guideline_directory()
        requested_root = Path(model_dir)
        if requested_root.is_symlink():
            raise ValueError("model artifact directory cannot be a symlink")
        self.root = requested_root.resolve()
        self.available = self.root.is_dir()
        if self.available:
            self.manifest = json.loads(
                (self.root / "run_manifest.json").read_text(encoding="utf-8")
            )
            self.results = json.loads(Path(results_path).read_text(encoding="utf-8"))
        else:
            self.manifest = {"models": {}, "test_evaluation": "UNAVAILABLE"}
            self.results = {"environment": {}, "selected_models": []}
        if self.available and self.manifest.get("test_evaluation") != "COMPLETED":
            raise ValueError("Phase 4 run is not frozen after its held-out evaluation")
        if guideline_dir is None:
            from truthlens.runtime import guideline_directory

            guideline_dir = guideline_directory()
        self.scenarios = load_registry(guideline_dir)
        self.cache = {}
        self.verified_at_utc = datetime.now(timezone.utc).isoformat()
        self.runtime = {
            "python": platform.python_version(),
            "numpy": numpy.__version__,
            "scipy": scipy.__version__,
            "scikit_learn": sklearn.__version__,
            "joblib": joblib.__version__,
        }
        recorded = self.results["environment"]
        self.runtime_compatible = bool(recorded) and all(
            recorded.get(key) == value for key, value in self.runtime.items()
        )
        self.training_timestamp = self.manifest.get("training_timestamp_utc", "UNKNOWN")
        self.model_entries = self._build_entries()

    def _build_entries(self):
        selected = {
            (x["scenario"], x["setting"]): x for x in self.results.get("selected_models", [])
        }
        entries = {}
        for key, item in self.manifest["models"].items():
            scenario, setting = key.split("|", 1)
            model_id = item["model_id"]
            # The selected A03/Setting 2 LinearSVC did not converge in Phase 4.
            eligible = not (
                scenario == "A03" and setting == "SETTING_2" and model_id.startswith("M03_")
            )
            spec = self.scenarios[scenario]
            exact_eligible = compare_guidelines(spec.previous_guideline, spec.updated_guideline)[
                "change_type"
            ] not in {"UNSUPPORTED_CHANGE", "COMPLEX_CHANGE"}
            summary = selected.get((scenario, setting), {})
            artifact_path = self.root / item["path"]
            artifact_verified = False
            try:
                resolved = artifact_path.resolve(strict=True)
                artifact_verified = (
                    not artifact_path.is_symlink()
                    and self.root in resolved.parents
                    and resolved.is_file()
                    and resolved.suffix == ".joblib"
                    and sha256_file(resolved) == item["sha256"]
                )
            except OSError:
                artifact_verified = False
            entry = {
                "model_id": model_id,
                "model_family": item["family"],
                "scenario_id": scenario,
                "evaluation_setting": setting,
                "previous_rule_signature": canonical_sha256(spec.previous_guideline),
                "updated_rule_signature": canonical_sha256(spec.updated_guideline),
                "required_feature_fields": ["text"]
                + (
                    [
                        "previous_label",
                        "previous_label_guideline_id",
                        "previous_label_guideline_version",
                    ]
                    if setting == "SETTING_2"
                    else []
                ),
                "requires_previous_label": setting == "SETTING_2",
                "artifact_location": str(item["path"]),
                "artifact_checksum": item["sha256"],
                "artifact_checksum_verified": artifact_verified,
                "artifact_bytes": item.get("bytes")
                or (artifact_path.stat().st_size if artifact_verified else None),
                "library_compatibility": self.runtime_compatible,
                "recorded_validation_ap": summary.get("validation_ap"),
                "training_timestamp": self.training_timestamp,
                "operational_eligibility": "ARTIFACT_INVALID"
                if not artifact_verified
                else "REQUIRES_ADDITIONAL_VALIDATION"
                if not eligible
                else "INCOMPATIBLE_RUNTIME"
                if not self.runtime_compatible
                else "ELIGIBLE"
                if exact_eligible
                else "UNSUPPORTED_RULE_RELATION",
                "scientific_limitations": [
                    "Controlled numerical benchmark only",
                    "uncalibrated ranking score",
                    "not semantic guideline generalization",
                ],
            }
            entries[(scenario, setting)] = entry
        return entries

    def compatible(self, previous, updated, setting):
        if setting not in {"SETTING_1", "SETTING_2"}:
            return None, "UNSUPPORTED_SETTING"
        rejected = None
        for (scenario, registered_setting), entry in self.model_entries.items():
            if registered_setting != setting:
                continue
            if (
                canonical_sha256(previous) != entry["previous_rule_signature"]
                or canonical_sha256(updated) != entry["updated_rule_signature"]
            ):
                continue
            if compare_guidelines(previous, updated)["change_type"] in {
                "UNSUPPORTED_CHANGE",
                "COMPLEX_CHANGE",
            }:
                rejected = "UNSUPPORTED_GUIDELINE"
                continue
            if entry["operational_eligibility"] != "ELIGIBLE":
                rejected = {
                    "ARTIFACT_INVALID": "MODEL_ARTIFACT_INVALID",
                    "INCOMPATIBLE_RUNTIME": "MODEL_RUNTIME_INCOMPATIBLE",
                    "REQUIRES_ADDITIONAL_VALIDATION": "MODEL_REQUIRES_ADDITIONAL_VALIDATION",
                }.get(entry["operational_eligibility"], "NO_COMPATIBLE_MODEL")
                continue
            return entry, None
        return None, rejected or (
            "NO_COMPATIBLE_MODEL" if self.available else "MODEL_ARTIFACTS_UNAVAILABLE"
        )

    def scenario_for(self, previous, updated):
        old_sig, new_sig = canonical_sha256(previous), canonical_sha256(updated)
        for (scenario, _), entry in self.model_entries.items():
            if (
                entry["previous_rule_signature"] == old_sig
                and entry["updated_rule_signature"] == new_sig
            ):
                return scenario
        return None

    def load(self, entry):
        key = entry["model_id"]
        if key in self.cache:
            return self.cache[key], "CACHE_HIT"
        unresolved = self.root / entry["artifact_location"]
        if unresolved.is_symlink():
            raise ValueError("MODEL_ARTIFACT_INVALID")
        path = unresolved.resolve(strict=True)
        if self.root not in path.parents or path.suffix != ".joblib" or not path.is_file():
            raise ValueError("MODEL_ARTIFACT_INVALID")
        if sha256_file(path) != entry["artifact_checksum"]:
            raise ValueError("MODEL_ARTIFACT_INVALID")
        # joblib is executable deserialization: this registry only admits checksummed local pipeline outputs.
        bundle = joblib.load(path)
        if (
            bundle.get("model_id") != entry["model_id"]
            or bundle.get("setting") != entry["evaluation_setting"]
        ):
            raise ValueError("MODEL_ARTIFACT_INVALID")
        self.cache[key] = bundle
        return bundle, "CACHE_MISS"

    def audit_summary(self):
        return {
            "available": self.available,
            "verified_at_utc": self.verified_at_utc,
            "training_timestamp": self.training_timestamp,
            "runtime": self.runtime,
            "runtime_compatible": self.runtime_compatible,
            "models": list(self.model_entries.values()),
            "artifact_checksums_preserved": True,
        }
