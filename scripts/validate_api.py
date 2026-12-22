"""Bounded local API smoke validation without touching project data."""
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fastapi.testclient import TestClient  # noqa: E402
from truthlens.api.main import create_app  # noqa: E402


def main():
    with tempfile.TemporaryDirectory(prefix="truthlens-api-check-") as temp:
        app = create_app(Path(temp))
        with TestClient(app) as client:
            checks = {
                "health": client.get("/api/v1/health").status_code == 200,
                "readiness": client.get("/api/v1/readiness").status_code in (200, 503),
                "capabilities": client.get("/api/v1/capabilities").json().get("semantic_migration") == "UNVALIDATED",
                "openapi": client.get("/openapi.json").status_code == 200,
                "docs": client.get("/docs").status_code == 200,
            }
            print(checks)
            if not all(checks.values()):
                return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
