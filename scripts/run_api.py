"""Start the unauthenticated local API on loopback only."""
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT / "src"))

from truthlens.api.config import load_config  # noqa: E402

if __name__ == "__main__":
    import uvicorn
    settings = load_config()
    print(f"TruthLens API starting at http://{settings['bind_host']}:{settings['port']} (local only)", flush=True)
    port = int(os.environ.get("TRUTHLENS_API_PORT", settings["port"]))
    if not 1 <= port <= 65535:
        raise SystemExit("TRUTHLENS_API_PORT must be within 1..65535")
    uvicorn.run("truthlens.api.main:app", host=settings["bind_host"], port=port, log_level="info", access_log=False)
