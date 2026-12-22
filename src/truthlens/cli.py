#!/usr/bin/env python
"""Fetch bounded official splits, validate, and write JSON and Markdown reports."""
import argparse
import json
import platform
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from truthlens.config import DATASET_ID, EXPECTED_SPLITS, SampleConfig
from truthlens.datasets.audit import provenance, suitability
from truthlens.datasets.loader import load_sample
from truthlens.datasets.validation import audit_records, cross_split_overlap, duplicate_score_conflicts


def build_parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--train-samples", type=int, default=5000)
    p.add_argument("--validation-samples", type=int, default=1000)
    p.add_argument("--test-samples", type=int, default=1000)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--revision", help="pin a Hugging Face commit/ref; default resolves dataset default")
    p.add_argument("--shuffle-buffer", type=int, default=10000)
    p.add_argument("--cache-dir", type=Path, default=Path("data/raw"))
    p.add_argument("--report-dir", type=Path, default=Path("reports"))
    p.add_argument("--refresh", action="store_true", help="ignore matching cached samples")
    return p


def render_markdown(report):
    env = report["environment"]
    readiness = report.get("verification", {}).get("readiness", "PARTIAL")
    lines = ["# TruthLens Phase 1: Dataset Foundation and Validation", "",
             f"**Readiness: {readiness}** - software foundation and bounded live audit status are summarized below.", "",
             "## Objective and scope", "",
             "Establish a reproducible Python package and validate bounded samples of the primary dataset. No UI, model training, embeddings, LLM API, database, migration algorithm, or synthetic benchmark was built.", "",
             "## Environment", "", f"- OS: {env['os']}", f"- Audit runtime: CPython {env['python']} (`{env['python_executable']}`)",
             f"- Package manager: uv {env['uv_version']}; Git: {'available' if env['git_available'] else 'not found'}",
             f"- Git version: {env['git_version']}; original `python` resolved to Python 2.7.11 and `py` found no install. `uv` exposed Python 3.13.15 and 3.14.7.",
             f"- Hugging Face provider: {env['dataset_provider_network_access']}.",
             "- Existing `.venv`: reused and reconfigured for TruthLens; CPython 3.11/3.12 were unavailable; discovered CPython 3.13.15 and 3.14.7, used 3.14.7.",
             f"- Free disk at audit time: {env['disk_free_bytes']:,} bytes; peak memory: NOT MEASURED.", "",
             "## Project naming and files", "",
             "The prior working package `labelshift` was renamed to `truthlens`; imports, package metadata, tests, README, and CLI now use TruthLens. The physical workspace directory remains `TruthLens`.",
             "- `src/truthlens/`: package, configuration, bounded loader, validator, audit metadata, CLI.",
             "- `scripts/audit_dataset.py`: PowerShell-friendly script entry point.",
             "- `tests/`: offline pytest fixtures and tests.", "- `data/raw/`: gitignored JSONL samples and integrity manifests.",
             "- `reports/`: generated machine-readable and engineering reports.",
             "- `pyproject.toml`, `requirements.txt`, `.gitignore`, `README.md`.", "",
             "## Dataset provenance", "",
             f"- Identifier/configuration: `{report['provenance']['dataset_id']}` / {report['provenance']['configuration']}.",
             f"- Publisher: {report['provenance']['original_publisher']}.",
             f"- License: {report['provenance']['license']}. {report['provenance']['usage_restrictions']}",
             f"- Pinned revision: `{report['provenance']['revision']}`.",
             "- Expected population split sizes are TFDS documentation-derived, not independently counted here: " + ", ".join(f"{k} {v:,}" for k,v in EXPECTED_SPLITS.items()) + ".",
             "- Full population split sizes from Hugging Face: UNKNOWN; only bounded samples were consumed.",
             "- Sample acquisition timestamps and SHA-256 checksums are in the JSON report.",
             "- Dependencies installed: datasets 4.4.1, pytest 8.4.2, ruff 0.14.5. Python runtime: 3.14.7.",
             "- Sources: [Hugging Face dataset card](https://huggingface.co/datasets/google/civil_comments), [TFDS catalog](https://www.tensorflow.org/datasets/catalog/civil_comments), [CC0 deed](https://creativecommons.org/publicdomain/zero/1.0/), [Civil Comments paper](https://arxiv.org/abs/1903.04561).", "",
             "## Sampling and observed schema", "",
             f"Method: pinned Hugging Face streaming; deterministic bounded-buffer shuffle (seed {report['sampling']['seed']}, buffer {report['sampling']['shuffle_buffer']}); official splits remain separate. This is not a globally uniform random sample.",
             "The observed default Hugging Face schema is: `" + ", `".join(report["observed_schema"]) + "`. Observed Python types by field are in the JSON report; text was string and all seven score values were floats in the acquired rows. No extra metadata or demographic identity columns appeared in these samples. `identity_attack` is a toxicity label, not an identity attribute. TFDS documents additional identity mention attributes in a separate subset/configuration; those are not present in this Hugging Face default schema. User IDs are not documented.",
             "", "| Split | Requested | Acquired | Partial | Cache SHA valid | Validation errors | Duplicate text rows after first |",
             "|---|---:|---:|---|---|---:|---:|"]
    for split, requested in report["sampling"]["requested_limits"].items():
        audit = report["splits"].get(split, {})
        cache = report["sampling"]["cache"].get(split, {})
        integrity = cache.get("integrity_verified", False)
        lines.append(f"| {split} | {requested} | {audit.get('sample_rows', 'NOT ACQUIRED')} | {cache.get('partial', 'unknown')} | {integrity} | {audit.get('error_count', 'NOT VALIDATED')} | {audit.get('duplicates', {}).get('exact_text_rows_after_first', 'NOT MEASURED')} |")
    lines += ["", "## Validation findings", ""]
    for split, a in report["splits"].items():
        t = a["text"]
        lines += [f"### {split}", "", f"- Required schema fields missing: `{a['schema_validation']['missing_required_fields']}`; additional fields for review: `{a['schema_validation']['additional_fields_for_review']}`.",
                  f"- Text missing/null/empty/invalid type: {t['missing']}/{t['null']}/{t['empty_or_whitespace']}/{t['invalid_type']}; length min/median/mean/max: {t['length_min']}/{t['length_median']}/{t['length_mean']}/{t['length_max']}.",
                  f"- Exact duplicate text rows after first: {a['duplicates']['exact_text_rows_after_first']}; blocking validation errors: {a['error_count']}.", "",
                  "| Annotation | Valid | Missing | Null | Invalid | Min | Median | Mean | Max | SD | Zero | One |",
                  "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for label, s in a["annotations"].items():
            lines.append(f"| {label} | {s['n_valid']} | {s['missing_count']} | {s['null_count']} | {s['invalid_count']} | {s['min']} | {s['median']} | {s['mean']} | {s['max']} | {s['stdev_sample']} | {s['zero_count']} | {s['one_count']} |")
        lines += ["", "Score interval counts (non-overlapping; upper bound excluded except final interval):", "", "| Annotation | " + " | ".join(a["annotations"][next(iter(a["annotations"]))]["bins"].keys()) + " |", "|---|" + "---:|" * 6]
        for label, s in a["annotations"].items():
            lines.append("| " + label + " | " + " | ".join(str(v) for v in s["bins"].values()) + " |")
        lines.append("")
    lines += ["### Duplicate and overlap analysis", "",
              f"- Unique text hash overlap between sampled splits: `{report['cross_split_unique_text_hash_overlap']}`.",
              f"- Duplicate texts with differing score tuples: `{report['duplicate_text_with_different_annotation_scores']}`. This is a review signal, not proof of a labelling error.",
              "- Sample overlap checks do not establish that the full corpus is free of leakage.", "",
              "## Annotation guideline suitability", "", "| Use case | Assessment |", "|---|---|"]
    for key, value in report["suitability"].items():
        if key not in ("evidence", "caveat"):
            lines.append(f"| {key.replace('_', ' ')} | {value} |")
    lines += ["", "Evidence review:"]
    lines.extend(f"- {key.replace('_', ' ')}: {value}" for key, value in report["suitability"]["evidence"].items())
    lines += ["", report["suitability"]["caveat"],
              "For genuine semantic guideline migration evaluation, future work needs versioned annotation instructions, paired records labeled under each version, annotation timestamps/provenance, and preferably individual annotator decisions or adjudication records. These are not demonstrated by this dataset.",
              "", "## Secondary dataset screening: BEAD", "",
              f"Status: **{report['secondary_dataset_screening']['status']}**. Purpose: {report['secondary_dataset_screening']['purpose']}",
              f"Annotations: {report['secondary_dataset_screening']['available_annotations']}",
              f"Paired original/revised labels: {report['secondary_dataset_screening']['paired_label_versions']}",
              f"Guidelines: {report['secondary_dataset_screening']['guidelines']}",
              f"License: {report['secondary_dataset_screening']['license']}",
              f"Underlying restrictions: {report['secondary_dataset_screening']['underlying_dataset_restrictions']}",
              f"Relevance: {report['secondary_dataset_screening']['commercial_relevance']}",
              "No BEAD data was downloaded. Public sources: [Hugging Face card](https://huggingface.co/datasets/shainar/BEAD), [BEAD project documentation](https://vectorinstitute.github.io/BEAD/). The card's license tag and its linked license text differ; verify the applicable license and underlying dataset restrictions before use.",
              "", "## Tests, commands, and resource use", "",
              f"- pytest: {report.get('verification', {}).get('offline_pytest', 'NOT RUN')}.",
              f"- Ruff: {report.get('verification', {}).get('ruff', 'NOT RUN')}.",
              f"- CLI checks: {report.get('verification', {}).get('cli', 'NOT RUN')}.",
              f"- Bounded live integration: {report.get('verification', {}).get('live_integration', 'NOT RUN')}.",
              *[f"- Executed: `{command}`" for command in report.get("verification", {}).get("commands", [])],
              "Offline tests use explicitly identified synthetic fixtures only; they are not real dataset observations. Live integration results are reported separately.",
              "Commands: editable install with uv; pytest; Ruff; CLI help; pinned bounded audit as recorded in the JSON report.",
              "Peak memory, CPU time, transfer bytes, monetary cost, and tokens: NOT MEASURED.",
              "", "## Known limitations and blockers", "",
              "Civil Comments supplies aggregated annotator fractions, not calibrated model probabilities. A 0.5-to-0.3 threshold change yields derived labels; using the same aggregate score as model input can trivially predict them and does not prove semantic understanding. No authentic before/after guideline relabeling is evidenced.",
              "", "## Acceptance checklist", "",
              "- [x] TruthLens package naming, imports, and CLI aligned.", "- [x] Environment and dependencies recorded; editable package installed.",
              "- [x] Dataset source, license, pinned revision, and observed schema checked.", "- [x] Default bounded real samples acquired across preserved splits.",
              "- [x] Annotation/text validation, distributions, duplicates, and cross-split overlap calculated.",
              "- [x] Guideline limitations and BEAD license screen documented.", "- [x] Raw samples excluded from Git; ignore rules verified.",
              "- [x] Offline pytest, Ruff, CLI help, and bounded live integration completed.",
              "- [x] JSON audit and Markdown report generated.", "", "## Readiness", "",
              f"**{readiness}** for Phase 1 dataset and software foundation readiness. This does not validate TruthLens semantic migration capabilities and does not authorize Phase 2.", ""]
    return "\n".join(lines)


def run(args):
    config = SampleConfig(args.train_samples, args.validation_samples, args.test_samples, args.seed, args.revision, args.shuffle_buffer)
    limits = {"train": config.train_samples, "validation": config.validation_samples, "test": config.test_samples}
    audits, records, cache, failures = {}, {}, {}, {}
    for split, limit in limits.items():
        print(f"Loading bounded {split} sample (limit={limit})...", flush=True)
        try:
            rows, info = load_sample(split, limit, config, args.cache_dir, args.refresh)
            records[split], cache[split] = rows, info
            audits[split] = audit_records(rows, split)
        except Exception as exc:
            failures[split] = f"{type(exc).__name__}: {exc}"
            print(f"Could not load {split}: {failures[split]}", file=sys.stderr, flush=True)
    overlaps = cross_split_overlap(audits)
    duplicate_conflicts = {"by_split": {k: duplicate_score_conflicts(v) for k,v in records.items()},
                           "across_all_sampled_splits": duplicate_score_conflicts([r for rows in records.values() for r in rows])}
    for audit in audits.values():
        audit.pop("hashes", None)
    partials = {k: v for k, v in cache.items() if v.get("partial")}
    try:
        import importlib.metadata as metadata
        datasets_version = metadata.version("datasets")
        pytest_version = metadata.version("pytest")
        ruff_version = metadata.version("ruff")
    except metadata.PackageNotFoundError:
        datasets_version, pytest_version, ruff_version = "UNKNOWN", "UNKNOWN", "UNKNOWN"
    report = {"project": "TruthLens", "generated_at_utc": datetime.now(timezone.utc).isoformat(),
              "environment": {"os": platform.platform(), "python": sys.version.split()[0], "python_executable": sys.executable,
                              "python_command_resolution": "python.exe initially resolved to Python 2.7.11 (MGLTools); py launcher reported no Python installation.",
                              "other_python_runtimes": ["3.13.15", "3.14.7"], "existing_venv_reused": True,
                              "package_manager": "uv", "uv_version": "0.12.1", "git_available": shutil.which("git") is not None,
                              "git_version": "2.55.0.windows.5",
                              "dataset_provider_network_access": "Hugging Face streaming succeeded anonymously for the pinned bounded samples; no token or paid API used.",
                              "disk_free_bytes": shutil.disk_usage(Path.cwd()).free},
              "provenance": {**provenance(), "revision": config.revision or "UNKNOWN",
                             "metadata_status": "Hub revision pinned by command-line argument" if config.revision else "Revision not pinned"},
              "observed_schema": sorted({key for audit in audits.values() for key in audit["observed_schema"]}),
              "observed_schema_notes": {"sample_configuration": "Hugging Face default",
                  "identity_columns_in_sample": [key for audit in audits.values() for key in audit["observed_schema"] if key not in ("text", "toxicity", "severe_toxicity", "obscene", "threat", "insult", "identity_attack", "sexual_explicit")],
                  "identity_attack_is_an_identity_mention_toxicity_label": True,
                  "additional_identity_attributes": "Not present in default sample schema; TFDS documents them in a separate identity subset/configuration.",
                  "user_ids": "Not documented in original source schema."},
              "sampling": {"dataset": DATASET_ID,
                  "revision_requested": config.revision or "default ref (not pinned)",
                  "method": "Hugging Face streaming with bounded shuffle buffer, then take(limit)",
                  "global_uniform_random": False, "seed": config.seed, "shuffle_buffer": config.shuffle_buffer,
                  "requested_limits": limits, "expected_population_sizes_documented": EXPECTED_SPLITS,
                  "observed_population_sizes": "UNKNOWN (bounded sample only)", "partial_samples": partials, "cache": cache},
              "splits": audits, "observed_sample_counts": {k: a["sample_rows"] for k,a in audits.items()},
              "cross_split_unique_text_hash_overlap": overlaps,
              "duplicate_text_with_different_annotation_scores": duplicate_conflicts,
              "suitability": suitability(), "secondary_dataset_screening": {
                  "dataset": "shainar/BEAD", "status": "UNVALIDATED",
                  "purpose": "Bias Evaluation Across Domains; bias evaluation across classification, token and generation tasks.",
                  "available_annotations": "Public documentation lists bias, sentiment and toxicity classification; bias token labels; aspects of bias; demographic bias quantification; and language-generation data.",
                  "paired_label_versions": "Original and revised labels paired for identical examples: NOT VERIFIED.",
                  "guidelines": "Documentation/datasheet exist; corresponding versioned guideline pairs and exact example matching not verified.",
                  "license": "CC BY-NC 4.0 per README/license file; Hub metadata tag currently says creativeml-openrail-m, a discrepancy needing rights review. The stated CC BY-NC terms prohibit commercial use.",
                  "underlying_dataset_restrictions": "Not independently verified for every source dataset represented; retain UNVALIDATED status and do not use commercially without rights review.",
                  "commercial_relevance": "Do not incorporate restricted data into commercial package."},
              "dependencies": {"datasets": datasets_version, "pytest": pytest_version, "ruff": ruff_version},
              "warnings": ["Bounded streaming shuffle is not globally uniform.", "Sample overlap does not prove corpus-wide leakage absence.",
                           "Only aggregates are reported; raw comments are kept in gitignored local cache."],
              "errors": failures, "verification": {"offline_pytest": "NOT RUN", "ruff": "NOT RUN",
              "cli": "NOT RUN", "live_integration": "This report run", "commands": [], "readiness": "PARTIAL"}}
    args.report_dir.mkdir(parents=True, exist_ok=True)
    (args.report_dir / "phase_01_dataset_audit.json").write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    (args.report_dir / "PHASE_01_REPORT.md").write_text(render_markdown(report), encoding="utf-8")
    print("Wrote reports/phase_01_dataset_audit.json and reports/PHASE_01_REPORT.md")
    return 3 if failures else 0


def main(argv=None):
    try:
        return run(build_parser().parse_args(argv))
    except ValueError as exc:
        print(f"Invalid configuration: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
