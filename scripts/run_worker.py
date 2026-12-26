"""Run the DataPrecept durable job dispatcher on the API's local workspace without an HTTP listener."""

import asyncio
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from truthlens.api.main import create_app  # noqa: E402
from truthlens.runtime import load_api_config  # noqa: E402


async def main():
    if not load_api_config().get("durable_jobs") or not os.environ.get("TRUTHLENS_API_STORAGE"):
        raise SystemExit("Configure durable_jobs and an explicit TRUTHLENS_API_STORAGE directory")
    app = create_app(config={"workers_enabled": True})
    async with app.router.lifespan_context(app):
        await asyncio.Event().wait()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
