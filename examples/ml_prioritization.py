"""Explicit trusted-artifact ML example; requires local Phase 4 files."""
import json
import os
from pathlib import Path

from truthlens import analyze_file, load_scenario
from truthlens.runtime import guideline_directory, load_engine_config, model_directory, model_results_path

if os.environ.get("TRUTHLENS_TRUST_MODEL_ARTIFACTS") != "1":
    raise SystemExit("Set TRUTHLENS_TRUST_MODEL_ARTIFACTS=1 only for trusted local artifacts.")
config = load_engine_config()
previous, updated = load_scenario("A01")
here = Path(__file__).resolve().parent
result = analyze_file(here / "sample_dataset.csv", previous, updated, mode="ML_SETTING_1",
    model_dir=model_directory(), model_results_path=model_results_path(),
    guideline_dir=guideline_directory(), trust_model_artifacts=True, engine_config=config)
print(f"Ranked {len(result.results)} synthetic rows; no labels were automatically changed.")
