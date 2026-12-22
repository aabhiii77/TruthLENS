"""API configuration loading and local bind safeguards."""
from pathlib import Path

from truthlens.runtime import load_api_config


def load_config(path: Path | None = None):
    config = load_api_config(path)
    if config.get("bind_host") != "127.0.0.1":
        raise ValueError("The unauthenticated Phase 6 API must bind to 127.0.0.1")
    if not 1 <= int(config.get("port", 0)) <= 65535:
        raise ValueError("API port must be within 1..65535")
    for key in (
        "max_upload_bytes",
        "max_records",
        "max_text_characters",
        "max_page_size",
        "max_preview_size",
        "max_queued_jobs",
    ):
        if type(config.get(key)) is not int or config[key] <= 0:
            raise ValueError(f"{key} must be a positive integer")
    origins = config.get("allowed_origins")
    if not isinstance(origins, list) or not all(
        isinstance(x, str) and x.startswith("http://") for x in origins
    ):
        raise ValueError("allowed_origins must contain explicit local HTTP origins")
    return config
