import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from truthlens.benchmark.builder import sha256_file

parser = argparse.ArgumentParser(description="Validate approved local TruthLens model artifacts")
parser.add_argument("--model-dir", default="artifacts/models/phase_04")
args = parser.parse_args()
root = Path(args.model_dir)
manifest = json.loads((root / "run_manifest.json").read_text(encoding="utf-8"))
for key, entry in manifest["models"].items():
    path = root / entry["path"]
    if sha256_file(path) != entry["sha256"]:
        raise SystemExit(f"checksum failure: {key}")
print(f"Validated {len(manifest['models'])} trusted model checksums; test status={manifest['test_evaluation']}.")
