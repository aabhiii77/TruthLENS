"""Environment-aware local paths with package-resource fallbacks."""

from __future__ import annotations

import json
import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_DIR.parents[1]
RESOURCE_DIR = PACKAGE_DIR / "resources"


def data_directory() -> Path:
    explicit = os.environ.get("TRUTHLENS_DATA_DIR") or os.environ.get("TRUTHLENS_API_STORAGE")
    if explicit:
        return Path(explicit).expanduser().resolve()
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return (Path(os.environ["LOCALAPPDATA"]) / "TruthLens").resolve()
    state_home = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state"))
    return (state_home / "truthlens").resolve()


def guideline_directory() -> Path:
    explicit = os.environ.get("TRUTHLENS_GUIDELINE_DIR")
    if explicit:
        return Path(explicit).expanduser().resolve()
    repo = PROJECT_ROOT / "configs" / "guidelines"
    return repo if repo.is_dir() else RESOURCE_DIR / "guidelines"


def _config_path(name: str, env_name: str) -> Path:
    explicit = os.environ.get(env_name)
    if explicit:
        return Path(explicit).expanduser().resolve()
    repo = PROJECT_ROOT / "configs" / name
    return repo if repo.is_file() else RESOURCE_DIR / name


def load_api_config(path: str | Path | None = None) -> dict:
    config_path = (
        Path(path).expanduser().resolve()
        if path
        else _config_path("api.json", "TRUTHLENS_API_CONFIG")
    )
    return json.loads(config_path.read_text(encoding="utf-8"))


def load_engine_config(path: str | Path | None = None) -> dict:
    config_path = (
        Path(path).expanduser().resolve()
        if path
        else _config_path("engine.json", "TRUTHLENS_ENGINE_CONFIG")
    )
    config = json.loads(config_path.read_text(encoding="utf-8"))
    model_dir = os.environ.get("TRUTHLENS_MODEL_DIR")
    model_results = os.environ.get("TRUTHLENS_MODEL_RESULTS")
    if model_dir:
        config["model_dir"] = str(Path(model_dir).expanduser().resolve())
        config["trusted_run_manifest"] = str(
            Path(model_dir).expanduser().resolve() / "run_manifest.json"
        )
    elif not (PROJECT_ROOT / "artifacts" / "models" / "phase_04").is_dir():
        config["model_dir"] = str(data_directory() / "models" / "phase_04")
        config["trusted_run_manifest"] = str(Path(config["model_dir"]) / "run_manifest.json")
        config["trusted_model_artifacts"] = False
    if model_results:
        config["model_registry_source"] = str(Path(model_results).expanduser().resolve())
    elif not (PROJECT_ROOT / "reports" / "phase_04_model_results.json").is_file():
        config["model_registry_source"] = str(
            data_directory() / "models" / "phase_04_model_results.json"
        )
    config["guideline_dir"] = str(guideline_directory())
    return config


def model_results_path() -> Path:
    explicit = os.environ.get("TRUTHLENS_MODEL_RESULTS")
    if explicit:
        return Path(explicit).expanduser().resolve()
    repo = PROJECT_ROOT / "reports" / "phase_04_model_results.json"
    return repo if repo.is_file() else data_directory() / "models" / "phase_04_model_results.json"


def model_directory() -> Path:
    explicit = os.environ.get("TRUTHLENS_MODEL_DIR")
    if explicit:
        return Path(explicit).expanduser().resolve()
    repo = PROJECT_ROOT / "artifacts" / "models" / "phase_04"
    return repo if repo.is_dir() else data_directory() / "models" / "phase_04"
