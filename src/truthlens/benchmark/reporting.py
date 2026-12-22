"""Aggregate-only Phase 2 engineering reports and semantic annotation protocol."""
import json
from pathlib import Path

from truthlens.config import DATASET_ID


def make_audit(result, validation, output_dir="data/benchmarks"):
    manifest = result["manifest"]
    scenario_definitions = {}
    for sid, info in manifest["scenario_statistics"].items():
        scenario_definitions[sid] = {"purpose": info["purpose"], "guidelines": info["guidelines"],
                                     "splits": info["splits"],
                                     "suitability": manifest["scenario_suitability"][sid]}
    outputs = dict(manifest["outputs"])
    from truthlens.benchmark.builder import sha256_file
    outputs["manifest.json"] = {"sha256": sha256_file(Path(output_dir) / "manifest.json")}
    warnings = [f"{sid} has LOW_SUPPORT on {', '.join(info['evaluation_splits_below_support'])}; counts are from bounded samples only."
                for sid, info in manifest["scenario_suitability"].items() if info["status"] == "LOW_SUPPORT"]
    return {
        "project": "TruthLens", "phase": "02",
        "dataset_provenance": {"dataset_id": DATASET_ID,
            "configuration": manifest["configuration"]["dataset_configuration"],
            "revision": manifest["configuration"]["dataset_revision"],
            "source_population_counts": "Phase 1 documentation-derived; not measured from full corpus.",
            "source_samples": manifest["source_samples"]},
        "source_dataset_checksums": {split: item["sha256"] for split, item in manifest["source_samples"].items()},
        "guideline_configuration_checksums": manifest["configuration"]["guideline_sha256"],
        "scenario_definitions": scenario_definitions,
        "benchmark_generation_configuration": manifest["configuration"],
        "duplicate_analysis": {"policy": manifest["duplicate_policy"], **manifest["duplicate_groups"]},
        "split_statistics": {sid: {split: stats for split, stats in info["splits"].items()}
                             for sid, info in manifest["scenario_statistics"].items()},
        "data_leakage_validation": validation,
        "scenario_suitability": manifest["scenario_suitability"],
        "output_file_checksums": outputs,
        "environment": {"python": "3.14.7", "package_manager": "uv", "dependencies_reused": True,
                        "model_libraries_installed": False,
                        "python_compatibility_review_date": "2026-12-10",
                        "pytorch_metadata": "PyPI lists CPython 3.14 Windows x86-64 wheel for 2.15.0; not installed.",
                        "scikit_learn_metadata": "PyPI lists CPython 3.14 Windows x86-64 wheel for 1.10.0; not installed.",
                        "transformers_metadata": "PyPI lists 5.27.0 as platform-independent and requires Python >=3.11; not installed.",
                        "compatibility_sources": ["https://pypi.org/project/torch/2.15.0/",
                                                  "https://pypi.org/project/scikit-learn/1.10.0/",
                                                  "https://pypi.org/project/transformers/5.27.0/"]},
        "future_evaluation_metrics": ["affected-record precision", "affected-record recall", "F1", "PR-AUC where applicable",
                                      "false-negative rate", "review workload", "workload reduction paired with recall",
                                      "recall at 10%, 20%, 30% review budget", "minimum budget for 95% recall",
                                      "coverage", "abstention rate"],
        "track_a_status": "PASS" if validation["passed"] else "BLOCKED",
        "track_b_status": "PROTOCOL READY — DATA PENDING",
        "warnings": warnings + ["All Track A labels are controlled reference-rule outputs from existing aggregate scores, not genuine historical relabels.",
                                "Observed scenario counts describe bounded Phase 1 samples only, not population prevalence."],
        "errors": validation["errors"],
        "verification": {"pytest": "PENDING", "ruff": "PENDING", "reproducibility": "PENDING",
                         "benchmark_validation": "PASS" if validation["passed"] else "FAIL",
                         "track_a_readiness": "PARTIAL", "track_b_readiness": "PROTOCOL READY — DATA PENDING",
                         "overall_status": "PARTIAL"},
    }


def render_audit_markdown(audit, verification=None):
    verification = verification or {"pytest": "PENDING", "ruff": "PENDING", "reproducibility": "PENDING", "overall_status": "PARTIAL"}
    lines = ["# TruthLens Phase 2: Benchmark Audit", "",
             f"**Overall status: {verification['overall_status']}**", "",
             "## Phase objective", "",
             "Create versioned experimental annotation policies, build a deterministic threshold-migration benchmark from the verified Phase 1 cache, and establish a separate human protocol for semantic guideline changes.", "",
             "## Dataset integrity", "",
             f"- Dataset: `{audit['dataset_provenance']['dataset_id']}` at revision `{audit['dataset_provenance']['revision']}`.",
             "- Existing Phase 1 sample hashes and manifests were verified before use; no network acquisition occurred during Phase 2.",
             "- Source sample checksums: `" + json.dumps(audit["source_dataset_checksums"], sort_keys=True) + "`.",
             "- Sample counts are bounded (5,000 train, 1,000 validation, 1,000 test); they are not population estimates.", "",
             "## Guideline system and scenarios", "",
             "Rules are strict JSON declarations interpreted by an allowlisted deterministic evaluator. No `eval`, `exec`, model, or external API is used. Guideline versions and checksums are pinned in the benchmark manifest. Every scenario is experimental and is not presented as a historical Jigsaw policy.", "",
             "| ID | Purpose | Previous rule | Updated rule | Support |", "|---|---|---|---|---|"]
    for sid, info in audit["scenario_definitions"].items():
        lines.append(f"| {sid} | {info['purpose']} | `{info['guidelines']['previous']['guideline_id']}` | `{info['guidelines']['updated']['guideline_id']}` | {info['suitability']['status']} |")
    lines += ["", "## Actual benchmark statistics", "",
              "Affected = either binary label transition. Unaffected = unchanged positive or unchanged negative. NOT_EVALUABLE is kept out of binary metrics. Duplicate exclusions are separate from NOT_EVALUABLE records.", "",
              "| Scenario | Split | Source | Eligible | Excluded duplicates | Not evaluable | Affected | Unaffected | 0→1 | 1→0 |", "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for sid, info in audit["split_statistics"].items():
        for split, s in info.items():
            lines.append(f"| {sid} | {split} | {s['total_source_records']} | {s['eligible_records']} | {s['excluded_records']} | {s['not_evaluable_count']} | {s['affected_record_count']} | {s['unaffected_record_count']} | {s['negative_to_positive']} | {s['positive_to_negative']} |")
    lines += ["", "Per-split positive/negative counts, unchanged classes, prevalence, imbalance ratio, exclusion reasons, and all transition counts are in the JSON audit.",
              "", "## Duplicate management", "",
              f"- Policy: {audit['duplicate_analysis']['policy']}.",
              f"- Duplicate text groups: {audit['duplicate_analysis']['group_count']}; excluded source rows: {audit['duplicate_analysis']['excluded_record_count']}.",
              "- Cross-split groups are quarantined in every split. Conflicting score groups are excluded in full. Same-score duplicates keep the lowest source row index; all other duplicate rows are recorded in an ID-only exclusion manifest. Scores are never averaged.",
              "- No source text is written to duplicate or exclusion manifests.", "",
              "## Leakage controls", "",
              "Each scenario/split has `setting1_text_guidelines.jsonl`, `setting2_text_guidelines_previous_label.jsonl`, and a separate `evaluation_ground_truth.jsonl`. Setting 1 contains text and both guideline definitions. Setting 2 adds only the previous derived binary label. Neither setting includes updated labels, impacts, annotation scores, or reference-rule outcomes. Text does not appear in ground truth. Validation also checks text overlap after duplicate quarantine.",
              "", f"Leakage validation: **{'PASS' if audit['data_leakage_validation']['passed'] else 'FAIL'}**; checked files {audit['data_leakage_validation']['files_checked']}; input records checked {audit['data_leakage_validation']['input_records_checked']}.",
              "", "## Track readiness", "", f"- Track A controlled numerical benchmark: **{audit['track_a_status']}**.",
              "- Track B semantic benchmark: **PROTOCOL READY — DATA PENDING**. No human labels or annotators were fabricated.",
              "- Validation run: " + verification.get("validation", "PENDING") + ".",
              "- Tests: " + verification["pytest"] + "; Ruff: " + verification["ruff"] + ".",
              "- Rebuild reproducibility: " + verification["reproducibility"] + ".", "",
              "## Future evaluation specification", "",
              "Future model evaluation should report affected-record precision/recall, F1, PR-AUC where defined, false-negative rate, coverage/abstention, review workload, recall at 10%, 20%, and 30% review budgets, and the minimum review budget reaching 95% recall. Workload reduction is `1 - review workload` and must always be paired with affected-record recall. Reviewing zero records is not success. No model performance or savings claim is made in Phase 2.",
              "", "## Environment and limitations", "",
              "- Existing CPython 3.14.7 lightweight environment retained. PyTorch 2.15.0 and scikit-learn 1.10.0 publish CPython 3.14 Windows x86-64 wheels; Transformers 5.27.0 is pure Python and requires Python >=3.11. This was checked against PyPI metadata on 2026-12-10; none was installed. Recheck platform-specific optional backends before Phase 4.",
              "- Civil Comments scores are aggregate rater fractions. Threshold migration is a controlled deterministic reference exercise, not semantic understanding.",
              "- BEAD remains UNVALIDATED because license-source and paired-label evidence remain unresolved; it was not downloaded.",
              "- Peak memory, CPU time, and token use: NOT MEASURED. No external APIs were called.",
              "", "## Output integrity", "",
              f"{len(audit['output_file_checksums'])} benchmark output files are checksummed in the audit JSON and benchmark manifest. Record-level artifacts remain gitignored.",
              "", "## Readiness", "",
              f"**{verification['overall_status']}**. Track A benchmark infrastructure is ready for future baseline comparison. Track B remains protocol-ready with genuine paired human annotation data pending. This does not establish semantic migration performance and does not authorize Phase 3.", ""]
    return "\n".join(lines)


def write_reports(audit, report_dir="reports", verification=None):
    report_dir = Path(report_dir)
    report_dir.mkdir(parents=True, exist_ok=True)
    (report_dir / "phase_02_benchmark_audit.json").write_text(
        json.dumps(audit, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    (report_dir / "PHASE_02_REPORT.md").write_text(
        render_audit_markdown(audit, verification), encoding="utf-8")
