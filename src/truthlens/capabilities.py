"""Shared evidence-bounded capability metadata for DataPrecept interfaces."""
import json
from pathlib import Path


def get_capabilities() -> dict:
    """Load the small static capability registry shipped with DataPrecept."""
    return json.loads(Path(__file__).with_name("capabilities.json").read_text(encoding="utf-8"))
