"""Inspect release archives without extracting or executing their contents."""
import argparse
from email.parser import BytesParser
import hashlib
import json
from pathlib import Path, PureWindowsPath
import stat
import tarfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = "truthlens_dataset_impact-0.1.0"


def inspect(path, expected_source):
    wheel = path.name.endswith(".whl")
    with (zipfile.ZipFile(path) if wheel else tarfile.open(path, "r:gz")) as archive:
        files, seen = {}, set()
        members = archive.infolist() if wheel else archive.getmembers()
        for member in members:
            name = member.filename if wheel else member.name
            parts = name.rstrip("/").split("/")
            if (any(p in {"", ".", ".."} for p in parts) or "\\" in name or
                    PureWindowsPath(name).drive or any(":" in p for p in parts)
                    or name.rstrip("/").casefold() in seen):
                raise ValueError(f"unsafe or duplicate archive path: {name}")
            seen.add(name.rstrip("/").casefold())
            if wheel:
                if stat.S_ISLNK(member.external_attr >> 16):
                    raise ValueError(f"archive symlink: {name}")
                if not member.is_dir():
                    files[name] = archive.read(member)
            elif member.isfile():
                files[name] = archive.extractfile(member).read()
            elif not member.isdir():
                raise ValueError(f"unsupported archive member: {name}")
    prefix = "" if wheel else f"{EXPECTED}/"
    package = prefix + ("" if wheel else "src/")
    metadata_dir = f"{EXPECTED}.dist-info/" if wheel else prefix + "src/truthlens_dataset_impact.egg-info/"
    allowed_metadata = (
        {"METADATA", "WHEEL", "entry_points.txt", "top_level.txt", "RECORD"} if wheel else
        {"PKG-INFO", "entry_points.txt", "top_level.txt", "SOURCES.txt",
         "dependency_links.txt", "requires.txt"}
    )
    allowed = {metadata_dir + n for n in allowed_metadata}
    license_path = metadata_dir + "licenses/LICENSE" if wheel else prefix + "LICENSE"
    allowed.add(license_path)
    if files.get(license_path) != (ROOT / "LICENSE").read_bytes():
        raise ValueError(f"missing or changed license in {path.name}")
    if not wheel:
        allowed |= {prefix + n for n in ("PKG-INFO", "README.md", "MANIFEST.in", "pyproject.toml", "setup.cfg")}
    expected_files = {package + n: content for n, content in expected_source.items()}
    if set(files) - allowed - expected_files.keys():
        raise ValueError(f"unexpected files in {path.name}: {sorted(files.keys() - allowed - expected_files.keys())}")
    differing = [n for n, content in expected_files.items() if files.get(n) != content]
    if differing:
        raise ValueError(f"missing or changed distributable source: {differing}")
    metadata = BytesParser().parsebytes(files[metadata_dir + "METADATA" if wheel else prefix + "PKG-INFO"])
    if (metadata.get_all("License-Expression") != ["MIT"]
            or metadata.get_all("License-File") != ["LICENSE"]
            or "License" in metadata):
        raise ValueError(f"unexpected license metadata in {path.name}")
    if (metadata["Name"], metadata["Version"], metadata["Requires-Python"]) != (
        "truthlens-dataset-impact", "0.1.0", "<3.15,>=3.14"
    ):
        raise ValueError(f"unexpected distribution metadata in {path.name}")
    if b"truthlens = truthlens.command:main" not in files[metadata_dir + "entry_points.txt"]:
        raise ValueError("missing CLI registration")
    return {"filename": path.name, "bytes": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "file_count": len(files), "byte_identical_package_files": len(expected_files),
            "license_expression": metadata["License-Expression"], "license_path": license_path,
            "license_sha256": hashlib.sha256(files[license_path]).hexdigest(),
            "readme": "embedded metadata" if wheel else "included",
            "fixtures": "repository only", "unexpected_files": [], "unsafe_paths": []}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=ROOT / "dist/mit-candidate")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    paths = sorted(args.dist.glob("*.whl")) + sorted(args.dist.glob("*.tar.gz"))
    if len(paths) != 2 or not paths[0].name.endswith(".whl") or not paths[1].name.endswith(".tar.gz"):
        parser.error("expected one wheel and one source archive")
    expected = {p.relative_to(ROOT / "src").as_posix(): p.read_bytes()
                for p in (ROOT / "src/truthlens").rglob("*") if p.suffix in {".py", ".json"}}
    result = {"status": "PASS", "distributions": [inspect(p, expected) for p in paths]}
    output = json.dumps(result, indent=2) + "\n"
    if args.output:
        args.output.write_text(output, encoding="utf-8")
    print(output, end="")


if __name__ == "__main__":
    main()
