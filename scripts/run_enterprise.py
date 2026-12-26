"""Launch the authenticated DataPrecept workspace API through loopback or local TLS."""

import argparse
import json
import logging
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from truthlens.api.enterprise import create_enterprise_app  # noqa: E402


class JsonLogFormatter(logging.Formatter):
    def format(self, record):
        return json.dumps(
            {
                "timestamp": self.formatTime(record),
                "level": record.levelname,
                "logger": record.name,
                "message": record.getMessage(),
            }
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--storage", required=True, type=Path)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--certificate", type=Path)
    parser.add_argument("--private-key", type=Path)
    parser.add_argument("--require-production", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535 or bool(args.certificate) != bool(args.private_key):
        parser.error("supply a valid port and both TLS files when enabling TLS")
    log = logging.StreamHandler()
    log.setFormatter(JsonLogFormatter())
    logging.getLogger("truthlens").addHandler(log)
    logging.getLogger("truthlens").setLevel(logging.INFO)
    import uvicorn

    try:
        config = json.loads(args.config.read_bytes())
        if args.require_production and config.get("mode") != "production":
            raise ValueError("production mode was not selected")
        app = create_enterprise_app(
            args.storage, config, certificate=args.certificate, key=args.private_key,
        )
    except (OSError, TypeError, ValueError, KeyError, AttributeError):
        parser.error("enterprise startup configuration or credential files are invalid")
    logging.getLogger("truthlens").info("DataPrecept workspace API starting on loopback port %s", args.port)
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=args.port,
        access_log=False,
        proxy_headers=False,
        timeout_graceful_shutdown=20,
        ssl_certfile=args.certificate,
        ssl_keyfile=args.private_key,
    )


if __name__ == "__main__":
    main()
