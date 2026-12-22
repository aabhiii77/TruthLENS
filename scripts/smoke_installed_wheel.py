"""Install the exact release wheel and verify its dependency-free public interfaces."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import venv

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ("sample_dataset.csv", "guideline_previous.json", "guideline_updated.json")
SDK = """
from importlib.metadata import distribution
from pathlib import Path
import json
import sys
import truthlens
from truthlens import analyze_file, compare_guidelines, load_guideline, validate_dataset, write_result

package = Path(truthlens.__file__).resolve()
assert Path(sys.prefix).resolve() in package.parents
dist = distribution('truthlens-dataset-impact')
assert truthlens.__version__ == dist.version == '0.1.0'
assert dist.metadata.get_all('License-Expression') == ['MIT']
assert dist.metadata.get_all('License-File') == ['LICENSE']
license_file, = (p for p in dist.files if p.as_posix().endswith('.dist-info/licenses/LICENSE'))
assert license_file.read_binary() == Path('expected-license').read_bytes()
source = Path('sample_dataset.csv')
validated = validate_dataset(source)
old = load_guideline('guideline_previous.json')
new = load_guideline('guideline_updated.json')
assert compare_guidelines(old, new)['direction'] == 'expansion'
result = analyze_file(source, old, new, mode='EXACT')
assert result.audit['exact_affected_count'] == result.audit['exact_unaffected_count'] == 1
proposal, = result.migration_proposals
assert proposal['proposed_updated_label'] == 1 and proposal['human_approval_required']
assert proposal['executed'] is False
path = write_result(result, Path('sdk-output'))
assert json.loads(path.read_bytes())['migration_proposals'] == result.migration_proposals
print(json.dumps({'installed_package': str(package), 'version': truthlens.__version__,
                  'affected': 1, 'unaffected': 1, 'proposals': 1, 'validated': validated}))
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path)
    args = parser.parse_args()
    wheel = args.wheel.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="truthlens-wheel-") as temp:
        work = Path(temp).resolve()
        if work == ROOT or ROOT in work.parents:
            raise RuntimeError("smoke test must run outside the repository")
        venv.EnvBuilder(with_pip=True).create(work / "venv")
        scripts = work / "venv/Scripts"
        python = scripts / "python.exe"
        cli = scripts / "truthlens.exe"

        def run(*command):
            proc = subprocess.run(command, cwd=work, capture_output=True, text=True, check=False)
            if proc.returncode:
                raise RuntimeError(f"{command} exited {proc.returncode}\n{proc.stdout}{proc.stderr}")
            return proc.stdout

        run(python, "-I", "-m", "pip", "install", "--no-index", "--no-deps", wheel)
        shutil.copyfile(ROOT / "LICENSE", work / "expected-license")
        for name in FIXTURES:
            shutil.copyfile(ROOT / "examples" / name, work / name)
        fixture = work / FIXTURES[0]
        before = hashlib.sha256(fixture.read_bytes()).hexdigest()
        assert "0.1.0" in run(cli, "--version")
        assert "usage:" in run(cli, "--help")
        doctor = json.loads(run(cli, "doctor"))
        capabilities = json.loads(run(cli, "capabilities"))
        assert doctor and capabilities
        for args in [
            ("validate", FIXTURES[0]),
            ("compare", *FIXTURES[1:]),
            ("analyze", FIXTURES[0], "--previous", FIXTURES[1], "--updated", FIXTURES[2],
             "--mode", "EXACT", "--output-dir", "cli-output"),
        ]:
            run(cli, *args)
        result = json.loads(run(python, "-I", "-c", SDK))
        cli_path, = (work / "cli-output").glob("*.json")
        cli_result = json.loads(cli_path.read_bytes())
        assert cli_result["audit"]["exact_affected_count"] == 1
        assert cli_result["audit"]["exact_unaffected_count"] == 1
        assert len(cli_result["migration_proposals"]) == 1
        after = hashlib.sha256(fixture.read_bytes()).hexdigest()
        assert before == after == hashlib.sha256((ROOT / "examples" / FIXTURES[0]).read_bytes()).hexdigest()
        print(json.dumps({"status": "PASS", "installed_license": "MIT", "fixture_sha256_before": before,
                          "fixture_sha256_after": after, "sdk": result, "doctor": doctor,
                          "cli_exact": "PASS"}, indent=2))


if __name__ == "__main__":
    main()
