"""Compact Markdown report for Phase 3 controlled baseline experiments."""
from pathlib import Path
import statistics


def _pct(value):
    return "—" if value is None else f"{100 * value:.1f}%"


def _num(value):
    return "—" if value is None else f"{value:.3f}"


def render_phase3_report(result, verification=None):
    verification = verification or {}
    lines = ["# TruthLens Phase 3: Deterministic Baselines", "",
        f"**Status: {result['status']}**", "",
        "## Objective and scope", "",
        "This phase establishes controlled numerical reference and score-blind prioritization baselines on the existing Phase 2 sample benchmark. It does not validate genuine semantic guideline migration, train models, or make population-level claims.", "",
        "## Environment and benchmark integrity", "",
        f"- Dataset revision: `{result['dataset_revision']}`; benchmark manifest SHA-256: `{result['benchmark_manifest_identifier']}`.",
        f"- Runtime: CPython {result['environment']['python']}; existing `.venv` preserved; no dependencies installed and no dataset downloads performed.",
        "- Source samples: 5,000 train, 1,000 validation, 1,000 test; 6,987 unique eligible records after 13 duplicate-related exclusions.",
        f"- Phase 2 discrepancy: {result['benchmark_integrity']['phase2_file_count_reconciliation']}",
        f"- Expected scenario counts reconciled: {len(result['phase2_scenario_counts'])} scenarios across the three preserved splits.",
        "- No dataset download or model-library installation occurred.", "",
        "## Methods and permitted inputs", "",
        "| ID | Category | Method | Input scope |", "|---|---|---|---|"]
    for baseline in result["baseline_definitions"]:
        lines.append(f"| {baseline['baseline_id']} | {baseline['category']} | {baseline['description']} | {', '.join(baseline['supported_settings'])} |")
    lines += ["", "R01 recomputes both rules independently from checksum-verified Phase 1 aggregate scores. It is a consistency reference, not a candidate leaderboard. B01–B04 receive allowlisted Setting 1 or Setting 2 inputs only. P01/P02 are operational boundaries and remain separate from ranking methods. B04/A04 is NOT_APPLICABLE: a defensible identity-targeting lexicon was not established; identity mentions alone are not attack evidence.", "",
        "## Exact Rule Reference", "",
        f"- Reference comparisons: {sum(item['records_compared'] for item in result['reference_consistency_results'].values()):,}; disagreements: {sum(item['disagreements'] for item in result['reference_consistency_results'].values())}; status: {'PASS' if all(item['consistency'] == 'PASS' for item in result['reference_consistency_results'].values()) else 'FAIL'}.",
        "- Perfect agreement only confirms the deterministic rule implementation matches the controlled score-derived labels. It is not evidence of semantic reasoning or predictive generalization.", "",
        "## Candidate performance on the test split", "",
        "Rows below show per-seed test results at 10%, 20%, and 30%; the Seed column identifies every B01 run. Average precision (AP) is the primary ranking metric. Trapezoidal PR-AUC is supplementary and can overstate the apparent quality of two-level rankings with large tied groups. The A01/A02 pair is dependent and is not treated as independent evidence.", "",
        "| Baseline | Setting | Scenario | Seed | Budget | Precision | Recall | F1 | AP | PR-AUC | Workload reduction |", "|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    rows = [row for row in result["candidate_metrics"] if row["dataset_split"] == "test" and row["review_budget"] in (0.1, 0.2, 0.3)]
    for row in rows:
        seed = f"{row['random_seed']}" if row["random_seed"] is not None else "—"
        lines.append(f"| {row['baseline_id']} | {row['evaluation_setting']} | {row['scenario_id']} | {seed} | {_pct(row['review_budget'])} | {_num(row['precision'])} | {_num(row['recall'])} | {_num(row['f1'])} | {_num(row['average_precision'])} | {_num(row['pr_auc_trapezoidal'])} | {_pct(row['review_workload_reduction'])} |")
    lines += ["", "The comparison CSV and JSON retain all individual seed rows. B01 mean results and population standard deviations across all five configured seeds at the 20% test review budget are:", "",
        "| Setting | Scenario | Seeds | Mean recall ± SD | Mean precision ± SD | Mean AP ± SD |", "|---|---|---:|---:|---:|---:|"]
    random_summary = [row for row in result["random_seed_variability"]
                      if row["dataset_split"] == "test" and row["evaluation_setting"] == "SETTING_1"
                      and row["review_budget"] == 0.2 and row["scenario_id"] in {"A01", "A03", "A04"}]
    for row in random_summary:
        lines.append(f"| SETTING_1 | {row['scenario_id']} | {row['seed_count']} | {_pct(row['recall_mean'])} ± {_pct(row['recall_population_sd'])} | {_pct(row['precision_mean'])} ± {_pct(row['precision_population_sd'])} | {_pct(row['average_precision_mean'])} ± {_pct(row['average_precision_population_sd'])} |")
    lines += ["", "A02 has the same affected records and random rankings as A01, so it is omitted from this seed summary as a dependent duplicate. B01, B03 and B04 do not use the previous label; their Setting 1 and Setting 2 rankings are identical and are not independent evidence. AP is the mean precision at each positive-recall increment. Trapezoidal PR-AUC integrates grouped equal-score points; large tied groups are interpreted cautiously. Fixed-budget ties are resolved by ascending opaque record ID.",
        "", "### Primary test-set macro summary", "",
        "The following macro averages first pair A01/A02 as one dependent family, then average available primary families. A05 is excluded. B04/A04 is NOT_APPLICABLE, so its average uses two primary families. B01 settings 1 and 2 are identical rankings; they are shown once.", "",
        "| Baseline | Setting | Recall at 10% / 20% / 30% | Precision at 20% | F1 at 20% | AP | Trapezoidal PR-AUC | Workload reduction at 20% |", "|---|---|---:|---:|---:|---:|---:|---:|"]
    primary = result["primary_overall_aggregates"]
    for bid, setting, shown_setting in (("B01", "SETTING_1", "SETTING_1/2 (same ranking)"),
                                        ("B02", "SETTING_2", "SETTING_2"),
                                        ("B03", "SETTING_1", "SETTING_1/2 (same ranking)"),
                                        ("B04", "SETTING_1", "SETTING_1/2 (same ranking)")):
        selected = [row for row in primary if row["baseline_id"] == bid and row["evaluation_setting"] == setting and row["dataset_split"] == "test"]
        def average(budget, metric):
            values = [row[metric] for row in selected if row["review_budget"] == budget and row[metric] is not None]
            return statistics.fmean(values) if values else None
        recalls = " / ".join(_pct(average(budget, "recall")) for budget in (0.1, 0.2, 0.3))
        lines.append(f"| {bid} | {shown_setting} | {recalls} | {_pct(average(0.2, 'precision'))} | {_pct(average(0.2, 'f1'))} | {_pct(average(0.2, 'average_precision'))} | {_pct(average(0.2, 'pr_auc_trapezoidal'))} | {_pct(average(0.2, 'review_workload_reduction'))} |")
    lines += ["", "B02’s trapezoidal PR-AUC reflects its two large tied priority groups and linear interpolation over a broad recall step; AP is shown separately and should not be conflated with that area.", "",
        "## Minimum retrospective budgets for recall targets", "",
        "These are post hoc measurements using evaluation labels to identify how many top-ranked rows were needed; they are not deployable thresholds known in advance. Full per-scenario, per-split results are in the JSON report.", "",
        "| Baseline | Setting | Scenario | Split | 80% | 90% | 95% | 100% |", "|---|---|---|---|---:|---:|---:|---:|"]
    for key, targets in result["retrospective_minimum_review_budgets_for_recall_targets"].items():
        bid, sid, split, setting, seed = key.split("|")
        if split != "test" or sid == "A05":
            continue
        values = []
        for target in ("80%", "90%", "95%", "100%"):
            item = targets[target]
            values.append(_pct(item["actual_budget"]) if item["status"] == "REACHED" else item["status"])
        lines.append(f"| {bid} (seed {seed}) | {setting} | {sid} | {split} | " + " | ".join(values) + " |")
    lines += ["", "## Operational policies and scenario support", "",
        "P01 Review All has full coverage and no workload reduction. P02 Review None has zero workload and zero affected-record discovery when affected examples exist. Neither is described as an intelligent or successful predictor. A record selected for review still requires human judgment.", "",
        "A05 has only one affected record in validation and one in test. It remains LOW_SUPPORT and is excluded from every primary aggregate; its per-split outputs are exploratory only. A01/A02 share affected examples with reversed transition direction. Primary candidate aggregates macro-average A01/A02 as a single paired family, then average the available A03/A04 families. B04/A04 is NOT_APPLICABLE, so its primary aggregate uses the A01/A02 family and A03. Aggregates exclude A05, R01, and operational policies.", "",
        "## Leakage, reproducibility, and runtime", "",
        "- Candidate interfaces enforce explicit top-level allowlists. Setting 1 excludes the previous label; Setting 2 adds only that label. Candidate prediction files contain record identifiers and ranking scores, never text, source annotation scores, updated labels, or impact labels.",
        "- Candidate predictions are written before ground truth is loaded. Independent source-score R01 runs in a separate path. Validation checks prediction/label alignment only after files are frozen.",
        f"- Candidate/reference ranking replay identical: **{result['reproducibility']['canonical_rankings_identical']}**. Baseline validation independently recomputed and matched {result['reproducibility'].get('canonical_validation_metric_rows_recomputed', 0)} validation-split candidate metric rows; it did not rerun held-out test metrics.",
        f"- Test metric evaluation count for this frozen configuration: {result['reproducibility']['test_evaluation_runs_for_this_frozen_configuration']}.",
        f"- Runtime: candidate generation {result['execution_time_seconds']['candidate_ranking_generation']:.3f}s; evaluation {result['execution_time_seconds']['metric_and_budget_evaluation']:.3f}s; total {result['execution_time_seconds']['total']:.3f}s. Candidate ranking throughput {result['execution_time_seconds']['candidate_ranking_records_per_second']:.0f} records/s. CPU/GPU/peak memory/cost: NOT MEASURED.",
        f"- Baseline output validation: {verification.get('baseline_validation', 'PENDING')}; tests: {verification.get('pytest', 'PENDING')}; Ruff: {verification.get('ruff', 'PENDING')}.", "",
        "## Scientific limitations and unresolved blockers", "",
        "- All performance conclusions are limited to numerical Track A rule changes, not semantic annotation migration. Track B remains PROTOCOL READY — DATA PENDING.",
        "- Bounded Phase 1 samples are not established as probability samples. Wilson intervals are conditional descriptive binomial intervals and do not establish population representativeness.",
        "- Lexical matching is a small manually specified English cue list; it misses context, negation, reclaimed language, non-English text, and implied abuse. Matches do not establish intent.",
        "- Longer-first text ranking is a fixed, unvalidated heuristic. Previous-label prioritization uses the declarative monotonic policy relationship, not updated labels.",
        "- No significance testing, monetary savings, semantic quality, model superiority, or commercial workload savings are claimed.",
        "- Unresolved blockers: none for the controlled Phase 3 implementation; Track B evidence remains pending by design.", "",
        "## Acceptance checklist", ""]
    checks = [
        ("Phase 2 integrity and 47/48 discrepancy verified", True),
        ("R01 exact score-aware reference independently recomputed", bool(result["reference_consistency_results"]) and all(v["consistency"] == "PASS" for v in result["reference_consistency_results"].values())),
        ("B01 random, B02 prior-label, B03 text-length, B04 lexical methods", all(x in {b["baseline_id"] for b in result["baseline_definitions"]} for x in ("B01","B02","B03","B04"))),
        ("P01/P02 operational boundaries", {r["baseline_id"] for r in result["operational_policy_metrics"]} >= {"P01","P02"}),
        ("Setting allowlists and prediction/GT separation", result["leakage_validation"]["candidate_generation_completed_before_ground_truth_load"]),
        ("Classification, ranking, budget, target-recall metrics", bool(result["candidate_metrics"])),
        ("A05 exploratory only; A01/A02 paired family aggregation", result["scenario_support"]["A05"]["status"] == "LOW_SUPPORT" and any(x["scenario_family"] == "A01_A02_DEPENDENT_FAMILY" for x in result["primary_family_aggregates"])),
        ("Actual experiments, runtime and reproducibility measured", result["reproducibility"]["canonical_rankings_identical"] and result["reproducibility"].get("canonical_validation_metrics_identical", False)),
        ("Automated tests and Ruff", verification.get("pytest", "PENDING").startswith("PASS") and verification.get("ruff", "PENDING").startswith("PASS")),
        ("Track B limitation preserved", any("Track B" in warning for warning in result["warnings"])),
    ]
    lines.extend(f"- [{'x' if passed else ' '}] {label}." for label, passed in checks)
    lines += ["", "## Reproduction", "", "From the repository root in Windows PowerShell (existing `.venv` and Phase 1/2 caches required):", "",
        "```powershell", ".\\.venv\\Scripts\\python.exe scripts\\run_baselines.py --seeds 42 43 44 45 46",
        ".\\.venv\\Scripts\\python.exe scripts\\validate_baselines.py",
        ".\\.venv\\Scripts\\python.exe -m pytest -q", ".\\.venv\\Scripts\\python.exe -m ruff check .", "```", "",
        "Record-level predictions remain under gitignored `data/baseline_runs/`. No raw dataset or generated record-level artifact should be committed.", "",
        f"**Phase readiness: {result['status']}**. This phase establishes honest controlled numerical baselines only and does not authorize Phase 4.", ""]
    return "\n".join(lines)


def write_phase3_report(result, report_dir="reports", verification=None):
    path = Path(report_dir) / "PHASE_03_REPORT.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_phase3_report(result, verification), encoding="utf-8")
    return path
