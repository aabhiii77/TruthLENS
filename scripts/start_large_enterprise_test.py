"""Start the isolated Windows large-dataset workspace and its loopback Vite proxy."""

import argparse
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "configs/enterprise.large-test.example.json"
API = "http://127.0.0.1:8002"
WEB = "http://127.0.0.1:5188"


def require_free_port(port):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", port))


def launch(command, *, cwd, env, log):
    with log.open("ab") as output:
        return subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                stdout=output, stderr=subprocess.STDOUT,
                                creationflags=subprocess.CREATE_NO_WINDOW)


def ready(url, process, headers=None):
    for _ in range(80):
        if process.poll() is not None:
            raise RuntimeError(f"Service {process.pid} stopped with exit {process.returncode}. Check its local log.")
        try:
            with urlopen(Request(url, headers=headers or {}), timeout=1) as response:
                return response.read()
        except (URLError, TimeoutError):
            time.sleep(0.25)
    raise RuntimeError(f"Service at {url} did not become ready. Check its local log.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("state", type=Path, help="A dedicated directory outside the source checkout")
    args = parser.parse_args()
    state = args.state.resolve()
    if os.name != "nt" or state.is_relative_to(ROOT):
        parser.error("Use Windows and a dedicated state directory outside the checkout")
    for port in (8002, 5188):
        require_free_port(port)
    state.mkdir(parents=True, exist_ok=True)
    scratch = state / "temp"
    scratch.mkdir(exist_ok=True)
    workspace = json.loads(PROFILE.read_bytes())["workspaces"]["large-test"]
    headroom = (workspace["job_output_bytes"] + workspace["export_scratch_bytes"]
                + 2 * workspace["max_upload_bytes"] + 4 * 1024**3)
    free = shutil.disk_usage(state).free
    if free < headroom:
        parser.error(f"Storage has {free} free bytes. The load profile requires {headroom} free bytes")
    secret = state / "workspace-token.txt"
    if not secret.exists():
        with os.fdopen(os.open(secret, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as stream:
            stream.write(secrets.token_urlsafe(32))
    token = secret.read_text(encoding="ascii").strip()
    environment = {key: val for key, val in os.environ.items()
                   if not key.startswith(("TRUTHLENS_", "VITE_"))}
    environment.update(TEMP=str(scratch), TMP=str(scratch), TMPDIR=str(scratch))
    frontend_env = environment | {"TRUTHLENS_VITE_API_PORT": "8002"}
    vite = [shutil.which("node") or "node", "node_modules/vite/bin/vite.js"]
    site = state / "frontend"
    build = launch([*vite, "build", "--mode", "enterprise", "--outDir", str(site)], cwd=ROOT / "frontend",
                   env=frontend_env, log=state / "vite.log")
    if build.wait() != 0:
        raise RuntimeError("Vite build failed. Check the local Vite log.")
    server = launch(
        [sys.executable, "-B", str(ROOT / "scripts/run_enterprise.py"), "--config", str(PROFILE),
         "--storage", str(state / "workspaces"), "--port", "8002"],
        cwd=ROOT, env=environment | {"TRUTHLENS_LARGE_TEST_TOKEN": token,
                                    "TRUTHLENS_DATA_DIR": str(state / "default-store"),
                                    "TRUTHLENS_TRUST_MODEL_ARTIFACTS": "0"}, log=state / "api.log",
    )
    ready(API + "/readyz", server)
    frontend = launch(
        [*vite, "preview", "--port", "5188", "--strictPort", "--outDir", str(site)],
        cwd=ROOT / "frontend", env=frontend_env, log=state / "vite.log",
    )
    headers = {"Authorization": "Bearer " + token, "X-TruthLENS-Workspace": "large-test"}
    endpoint = "/api/v1/capabilities"
    direct = json.loads(ready(API + endpoint, server, headers))["upload_limits"]
    proxy = json.loads(ready(WEB + endpoint, frontend, headers))["upload_limits"]
    expected = {key: workspace[key] for key in ("max_records", "max_upload_bytes")}
    if direct != proxy or any(proxy[key] != value for key, value in expected.items()):
        raise RuntimeError("Direct and proxied capability limits must match the test profile")
    status = {"api": API, "preview": WEB, "workspace": "large-test", "limits": proxy, "free_bytes": free,
              "api_launcher_pid": server.pid, "vite_pid": frontend.pid, "token_file": str(secret)}
    (state / "services.json").write_text(json.dumps(status, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(status, indent=2))


if __name__ == "__main__":
    main()
