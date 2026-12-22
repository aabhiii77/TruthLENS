"""Check locked Python advisories and deliberately selected source for secret literals."""

import argparse
import hashlib
import http.client
import json
from pathlib import Path
import re
import subprocess
import sys
import tomllib


SECRET_PATTERNS = {
    "private-key header": re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----"),
    "provider token": re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{28,}|AKIA[A-Z0-9]{16})\b"),
    "hardcoded bearer credential": re.compile(r"(?i)\bBearer [a-zA-Z0-9_-]{43,}\b"),
    "hardcoded secret assignment": re.compile(
        r"(?i)\b(?:[\w-]*(?:token|secret|api[_-]?key|password))[\"']?\s*[:=]\s*[\"']([\w/+.-]{32,}={0,2})[\"']"
    ),
}


def python_advisories(root):
    packages = sorted({(package["name"], package["version"]) for package in
                       tomllib.loads((root / "uv.lock").read_text(encoding="utf-8"))["package"]
                       if "registry" in package["source"]})
    if not packages:
        raise ValueError("the Python lockfile lists no registry packages")
    request = {"queries": [{"package": {"ecosystem": "PyPI", "name": name}, "version": version}
                           for name, version in packages]}
    service = http.client.HTTPSConnection("api.osv.dev", timeout=25)
    try:
        service.request("POST", "/v1/querybatch", body=json.dumps(request),
                        headers={"Content-Type": "application/json"})
        response = service.getresponse()
        if response.status != 200:
            raise OSError(f"OSV returned HTTP {response.status}")
        results = json.load(response)["results"]
    finally:
        service.close()
    findings = [{"name": name, "version": version, "ids": [v["id"] for v in info.get("vulns", [])]}
                for (name, version), info in zip(packages, results, strict=True)
                if info.get("vulns") or info.get("next_page_token")]
    return {"service": "OSV", "packages_checked": len(packages), "advisory_matches": findings}


def source_paths(root, manifest):
    if manifest:
        names = [item["path"] for item in json.loads(manifest.read_bytes())["files"]]
    else:
        output = subprocess.check_output(["git", "ls-files", "-z"], cwd=root)
        names = output.decode().strip("\0").split("\0") if output else []
    if not names:
        raise ValueError("no source files selected for scanning")
    for name in sorted(set(names)):
        item = root / name
        if not item.is_relative_to(root) or item.resolve() != item or not item.is_file():
            raise ValueError("selected source is missing or linked")
        yield name, item


def scan_source(root, manifest):
    files = 0
    binary_files = []
    findings = []
    for name, item in source_paths(root, manifest):
        files += 1
        raw = item.read_bytes()
        if b"\0" in raw:
            binary_files.append(name)
            continue
        for index, line in enumerate(raw.decode("utf-8-sig", errors="replace").splitlines(), 1):
            for kind, pattern in SECRET_PATTERNS.items():
                if pattern.search(line):
                    findings.append({"path": name, "line": index, "kind": kind})
    return {"files_checked": files, "binary_files_for_manual_review": binary_files, "matches": findings}


def static_analysis(root):
    command = [sys.executable, "-m", "ruff", "check", "--select", "S", "--output-format", "json",
               "src/truthlens/api", "src/truthlens/engine"]
    result = subprocess.run(command, cwd=root, capture_output=True, check=False)
    if result.returncode not in {0, 1}:
        raise OSError(f"Ruff static analysis failed with exit {result.returncode}")
    baseline = json.loads((root / "configs/security-static-review.json").read_bytes())
    reviewed, new = [], []
    for item in json.loads(result.stdout):
        path = Path(item["filename"])
        name = path.relative_to(root).as_posix()
        # Normalize line endings so Windows and Linux review identical source.
        digest = hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        prior = baseline.get(name, {})
        row = {"path": name, "line": item["location"]["row"], "code": item["code"], "message": item["message"]}
        if (item["code"] == "S608" and digest == prior.get("sha256") and row["line"] in prior["lines"]):
            reviewed.append(row | {"review": prior["reason"]})
        else:
            new.append(row)
    return {"reviewed_false_positives": reviewed, "unreviewed_findings": new}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("check", choices=("python-advisories", "source-secrets", "static"))
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--manifest", type=Path)
    args = parser.parse_args()
    try:
        root = args.root.resolve(strict=True)
        if args.check == "python-advisories":
            report = python_advisories(root)
            found = report["advisory_matches"]
        elif args.check == "static":
            report = static_analysis(root)
            found = report["unreviewed_findings"]
        else:
            report = scan_source(root, args.manifest)
            found = report["matches"]
    except (OSError, ValueError, KeyError, http.client.HTTPException, subprocess.CalledProcessError) as exc:
        parser.exit(2, f"Security check did not complete ({type(exc).__name__}): {exc}\n")
    print(json.dumps(report, indent=2))
    return int(bool(found))


if __name__ == "__main__":
    raise SystemExit(main())
