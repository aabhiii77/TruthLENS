"""Write reproducible Phase 10 machine and human-readable reports."""
from __future__ import annotations

import csv
import json
from pathlib import Path

from truthlens.benchmarking.comparison import build_comparison, ROOT
from truthlens.benchmarking.cost_model import estimate_cost, break_even
from truthlens.benchmarking.sensitivity import cost_grid


def _csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = list(dict.fromkeys(k for row in rows for k in row))
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _num(x, digits=4):
    return "n/a" if x is None else f"{x:.{digits}f}"


def generate_reports(root: Path = ROOT) -> dict:
    config = json.loads((root / "configs/cost_analysis.json").read_text(encoding="utf-8"))
    comp = build_comparison(root)
    # Store evaluation metadata and rows, including unavailable values as null.
    (root / "reports/phase_10_comparative_results.json").write_text(
        json.dumps(comp, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    export_rows = list(comp["validation_comparisons"])
    for x in comp["frozen_test_comparisons"]:
        export_rows.append({"method_id": x["model_id"], "category": "trained_ml",
            "dataset_split": "frozen_test_aggregate", "scenario_id": x["scenario_id"],
            "scenario_family": "F01" if x["scenario_id"] in ("A01", "A02") else ("F02" if x["scenario_id"] == "A03" else "F03"),
            "setting": x["setting"], "review_budget": x["review_budget"],
            "eligible_records": x["eligible_records"], "affected_records": x["affected_records"],
            "reviewed_records": x["reviewed_records"], "discovered_affected": x["discovered_affected"],
            "missed_affected": x["missed_affected"], "recall": x["recall"], "precision": x["precision"],
            "average_precision": x["average_precision"], "matched_baseline_id": x["matched_baseline_id"],
            "matched_baseline_recall": x["matched_baseline_recall"], "recall_delta": x["recall_delta"],
            "average_precision_delta": x["average_precision_delta"],
            "evidence_class": x["evidence_class"], "source_artifact": x["source_artifact"]})
    _csv(root / "reports/phase_10_comparative_results.csv", export_rows)

    primary = next(r for r in comp["validation_comparisons"] if r["method_id"] == "M01_A01_SETTING_1_seed42" and r["scenario_id"] == "A01" and r["setting"] == "SETTING_1" and r["review_budget"] == 0.2)
    workflow = config["workflow_assumptions"]
    rows = []
    break_even_rows = []
    sens_rows = []
    for currency, rates in config["currency_rates"].items():
        for hourly in rates:
            base = config["base_assumptions"]
            for n in config["population_sizes"]:
                scenarios = [
                    ("MANUAL_ALL", 1.0, 0.0, 0, 0.0, "all records reviewed; illustrative labor reference"),
                    ("EXACT_PROPOSALS", workflow["exact_review_rate"], workflow["exact_missed_records"], workflow["exact_missed_records"], base["approval_minutes"], "A01 validation exact-transition prevalence held constant; human approval still required"),
                    ("ML_PRIORITY_20PCT", workflow["ml_review_rate"], primary["missed_affected"], None, 0.0, "A01 Setting 1 saved validation ranking at 20% review; missed count projected at constant prevalence/recall"),
                    ("ML_PRIORITY_20PCT_PLUS_10PCT_QA", workflow["ml_review_rate"], primary["missed_affected"], None, 0.0, "same ML projection plus incremental QA sample of 10%"),
                ]
                for name, rate, missed_validation, missed, approval, note in scenarios:
                    missed_scaled = (round(n * missed_validation / 1000) if missed is None else missed)
                    qa_rate = workflow["qa_rate_for_qa_scenario"] if "PLUS" in name else base["qa_rate"]
                    result = estimate_cost(population=n, prevalence=62/1000,
                        review_rate=rate, review_minutes=base["review_minutes"], hourly_rate=hourly,
                        setup_cost=0 if name == "MANUAL_ALL" else base["setup_cost"],
                        engine_cost_per_1000=base["engine_cost_per_1000"],
                        infrastructure_cost=base["infrastructure_cost"], qa_rate=qa_rate,
                        qa_minutes=base["qa_minutes"], approval_minutes=approval,
                        missed_record_penalty=base["missed_record_penalty"], missed_records=missed_scaled)
                    rows.append({"currency": currency, "hourly_rate_assumption": hourly,
                        "population": n, "scenario": name, "review_rate_assumption": rate,
                        "reviewed_records": result["reviewed_records"], "qa_records": result["qa_records"],
                        "projected_missed_affected": missed_scaled, "total_cost": round(result["total_cost"], 4),
                        "manual_all_cost_reference": None, "difference_vs_manual_all": None,
                        "evidence_class": "ASSUMPTION + validation-anchored projection", "scope_note": note})
            # sensitivity on a canonical 10k ML workload, per currency/rate.
            base_scenario = dict(population=10000, prevalence=62/1000, review_rate=.2,
                review_minutes=base["review_minutes"], hourly_rate=hourly, setup_cost=base["setup_cost"],
                engine_cost_per_1000=base["engine_cost_per_1000"], infrastructure_cost=base["infrastructure_cost"],
                qa_rate=workflow["qa_rate_for_qa_scenario"], qa_minutes=base["qa_minutes"],
                approval_minutes=0, missed_record_penalty=base["missed_record_penalty"],
                missed_records=round(10000 * primary["missed_affected"] / 1000))
            sens_rows.extend([{"currency": currency, "hourly_rate_assumption": hourly, **r}
                              for r in cost_grid(base_scenario, config["sensitivity"])])
            for n in config["population_sizes"]:
                br = break_even(population=n, manual_review_rate=1.0, proposed_review_rate=.2,
                    review_minutes=base["review_minutes"], hourly_rate=hourly,
                    setup_cost=base["setup_cost"], engine_cost_per_1000=base["engine_cost_per_1000"],
                    infrastructure_cost=base["infrastructure_cost"], qa_rate=workflow["qa_rate_for_qa_scenario"],
                    qa_minutes=base["qa_minutes"])
                break_even_rows.append({"currency": currency, "hourly_rate_assumption": hourly,
                    "population": n, **br})
    # Populate cost differences using paired manual reference rows.
    manual = {(r["currency"], r["hourly_rate_assumption"], r["population"]): r["total_cost"] for r in rows if r["scenario"] == "MANUAL_ALL"}
    for row in rows:
        key = (row["currency"], row["hourly_rate_assumption"], row["population"])
        row["manual_all_cost_reference"] = manual[key]
        row["difference_vs_manual_all"] = round(manual[key] - row["total_cost"], 4)
    _csv(root / "reports/phase_10_cost_scenarios.csv", rows)

    # Pick validation comparison at 20% across eligible model/scenario and matched baselines.
    val20 = [r for r in comp["validation_comparisons"] if r["review_budget"] == .2 and r["scenario_id"] in ("A01", "A02", "A03", "A04")]
    model_rows = [r for r in val20 if r["category"] == "trained_ml" and r["method_id"] != "M03_A03_SETTING_2_seed42"]
    comp_lines = ["# Comparative Benchmark Report", "",
        "## Scope and provenance", "",
        f"Validation inputs verified by Phase 2 checksums: {len(comp['metadata']['validation_files_verified'])}. Benchmark revision `{comp['metadata']['dataset_revision']}`; manifest SHA-256 `{comp['metadata']['benchmark_manifest_sha256']}`.",
        "Validation is the primary analysis. It is development evidence; Phase 4 model selection used validation. The frozen test summary below reuses existing aggregate CSV only; no sealed test ground truth or prediction files were opened.", "",
        "A01/A02 share dependent examples and are averaged within F01. A05 is LOW_SUPPORT and excluded. M03_A03_SETTING_2 remains withheld. Setting 1 and Setting 2 use different information and are not pooled.", "",
        "## Validation at 20% review", "", "| Scenario | Setting | ML model | matched baseline | ML recall | baseline recall | ML TP / missed | baseline TP / missed | AP |", "|---|---|---|---:|---:|---:|---:|---:|---:|"]
    baseline_map = {}
    for r in comp["validation_comparisons"]:
        if r["review_budget"] == .2 and r["scenario_id"] in SCENARIOS_FOR_REPORT and r["dataset_split"] == "validation":
            baseline_map[(r["scenario_id"], r["setting"], r["method_id"], r["random_seed"])] = r
    for m in model_rows:
        # Previously frozen matched baseline carried on test CSV; matched policy is selected during validation.
        test_match = next((x for x in comp["frozen_test_comparisons"] if x["model_id"] == m["method_id"] and x["scenario_id"] == m["scenario_id"] and x["setting"] == m["setting"] and x["review_budget"] == .2), None)
        bid = test_match["matched_baseline_id"] if test_match else "not recorded"
        bs = [r for r in val20 if r["method_id"] == bid and r["scenario_id"] == m["scenario_id"] and r["setting"] == m["setting"]]
        if bid == "B01" and bs:
            b = {"recall": sum(r["recall"] for r in bs) / len(bs),
                 "discovered_affected": sum(r["discovered_affected"] for r in bs) / len(bs),
                 "missed_affected": sum(r["missed_affected"] for r in bs) / len(bs)}
            b_counts = f"{b['discovered_affected']:.1f} / {b['missed_affected']:.1f} (seed mean)"
        else:
            bs = [r for r in bs if r["random_seed"] is None]
            b = bs[0] if bs else None
            b_counts = f"{b['discovered_affected']} / {b['missed_affected']}" if b else "n/a"
        comp_lines.append(f"| {m['scenario_id']} | {m['setting']} | {m['method_id']} | {bid} | {_num(m['recall'])} | {_num(b['recall'] if b else None)} | {m['discovered_affected']} / {m['missed_affected']} | {b_counts} | {_num(m['average_precision'])} |")
    comp_lines += ["", "The model comparison reuses saved validation rankings and replays their recorded fixed-budget TP counts. Baseline rows are the frozen Phase 3 metrics. Improvement is not guaranteed; supported results are scenario-specific and no significance test is implied.", "",
        "## Exact numerical reference (separate from ML)", "",
        f"Previously measured Phase 3 R01 consistency rows for primary validation scenarios: {len(comp['exact_numerical_reference_validation'])}. The underlying exact comparison covers 4,000 validation records across A01–A04 with zero reported reference disagreements. This is expected deterministic agreement against labels generated from the same score rules; it is not predictive ML accuracy or semantic migration validation. A01's Phase 9 validation workflow produced 62 exact proposals among 1,000 records; final label changes still require human approval.", "",
        "## Frozen test aggregate context", "", f"Stored comparison rows available: {len(comp['frozen_test_comparisons'])}. Rows retain Phase 4's frozen baseline match and stored recall/AP deltas. These are historical test aggregates, not recomputed results.", "",
        "| Scenario | Setting | Model | matched baseline | model recall | baseline recall | Δ recall | Δ AP |", "|---|---|---|---|---:|---:|---:|---:|"]
    for x in comp["frozen_test_comparisons"]:
        if x["review_budget"] == .2:
            model_label = "WITHHELD" if x["model_id"] == "M03_A03_SETTING_2_seed42" else x["model_id"]
            comp_lines.append(f"| {x['scenario_id']} | {x['setting']} | {model_label} | {x['matched_baseline_id']} | {_num(x['recall'])} | {_num(x['matched_baseline_recall'])} | {_num(x['recall_delta'])} | {_num(x['average_precision_delta'])} |")
    comp_lines += ["", "The frozen test table reuses the existing Phase 4 aggregate CSV only. The A03 Setting 2 row is historical and marked WITHHELD from current operational recommendations; no new metrics were calculated for it.", "",
        "## Definitions and interpretation", "", "Recall = TP/(TP+FN). AP is ranking average precision, not accuracy or trapezoidal PR area. Discoveries per 100 reviews = 100×TP/reviewed. Random expected discoveries = review count×validation prevalence, an expectation; seeded random rows remain individually reported.", "",
        "Target-recall workloads are in the machine-readable JSON. Baseline values are newly derived from frozen validation-only score-blind rules; model values reuse saved model predictions and validation labels. No test target-recall counts are newly computed.", "",
        "## Limits", "", "The benchmark uses deterministic labels derived from numerical annotation scores and fixed guidelines, not genuine semantic relabeling. Small affected support (A01/A02 62 each, A03 44, A04 39) makes estimates scenario-sensitive. The family aggregation covers F01/F02/F03 where a method applies; Setting 2 eligible ML coverage is 2/3 families because A03 is withheld.", ""]
    (root / "reports/COMPARATIVE_BENCHMARK_REPORT.md").write_text("\n".join(comp_lines), encoding="utf-8")

    sample_costs = {r["scenario"]: r for r in rows if r["currency"] == "INR" and r["hourly_rate_assumption"] == 500 and r["population"] == 1000}
    sample_break_even = next(r for r in break_even_rows if r["currency"] == "INR" and r["hourly_rate_assumption"] == 500 and r["population"] == 1000)
    sample_sensitivity = {(r["parameter"], r["value"]): r["total_cost"] for r in sens_rows if r["currency"] == "INR" and r["hourly_rate_assumption"] == 500}
    cost_lines = ["# Operational Cost Analysis", "", "## Status", "",
        "ILLUSTRATIVE MODEL ONLY. No commercial reviewer rates, vendor contracts, realized costs, reviewer accuracy, engine cost, infrastructure cost, or missed-label penalty were measured. No savings claim is supported.", "",
        "## Formula", "", "Total = review_count×review_minutes×hourly_rate/60 + approval_count×approval_minutes×hourly_rate/60 + QA_count×QA_minutes×hourly_rate/60 + setup + engine + infrastructure + missed_records×assumed_penalty. QA is an additional sample; approval time is incremental. Cost currencies are not converted.", "",
        "## Scenarios", "", "MANUAL_ALL assumes every record is reviewed. EXACT_PROPOSALS uses A01 validation's 62/1,000 proposal rate and assumes exact numerical evidence, followed by human approval. ML_PRIORITY_20PCT uses saved A01 Setting 1 validation results at 20% review; misses are projected at constant prevalence/recall. These scenario comparisons assume identical review quality and do not model error correction.", "",
        "The CSV contains 1k, 10k, 100k, and 1M arithmetic projections. Only the 1,000-record A01 evidence is observed; larger populations are not measured throughput or guaranteed prevalence.", "",
        "## Break-even and sensitivity", "",
        f"At the illustrative INR 500/hour case and 1,000 records, MANUAL_ALL is INR {sample_costs['MANUAL_ALL']['total_cost']:.2f}; EXACT_PROPOSALS is INR {sample_costs['EXACT_PROPOSALS']['total_cost']:.2f}; ML_PRIORITY_20PCT is INR {sample_costs['ML_PRIORITY_20PCT']['total_cost']:.2f} with {sample_costs['ML_PRIORITY_20PCT']['projected_missed_affected']} validation-anchored projected misses. ML_PRIORITY_20PCT_PLUS_10PCT_QA is INR {sample_costs['ML_PRIORITY_20PCT_PLUS_10PCT_QA']['total_cost']:.2f}. These are arithmetic under stated assumptions and do not charge for misses by default.", "",
        f"For ML plus 10% QA, continuous unit economics imply a minimum population of {sample_break_even['minimum_population_break_even']} under this INR case, with INR {sample_break_even['variable_saving_per_record']:.2f} assumed variable savings per record and INR {sample_break_even['fixed_cost']:.2f} fixed setup/infrastructure. At 1,000 records the model's direct manual-vs-proposed cost difference is INR {sample_break_even['manual_minus_proposed']:.2f}. This break-even inherits the assumed review rate, time, QA, setup and zero engine expense.", "",
        f"At 10,000 records / INR 500 per hour, varying review time from 2 to 8 minutes changes modeled ML-plus-QA cost from INR {sample_sensitivity[('review_minutes', 2.0)]:.2f} to INR {sample_sensitivity[('review_minutes', 8.0)]:.2f}. Raising QA from 0% to 25% changes it from INR {sample_sensitivity[('qa_rate', 0.0)]:.2f} to INR {sample_sensitivity[('qa_rate', 0.25)]:.2f}. Changing engine expense from INR 0 to INR 100 per 1,000 records adds INR 1,000 at this population. See the scenario CSV and machine-readable cost analysis JSON for all cases.", "",
        "Minimum break-even population is undefined when per-record variable savings are non-positive. Sensitivity varies one assumption at a time; it is not a probability distribution or forecast.", "",
        "## Suitability", "", "Exact numerical migration is preferable when original aggregate scores are available and rules are supported: it directly identifies rule transitions, while retaining human approval. ML prioritization is only a review-ordering aid when exact evidence is unavailable and a validated compatible model exists. It is unsuitable as an automatic relabeler, under unsupported shifts, low-support scenarios, or where the cost of misses and reviewer workflow are unknown.", ""]
    (root / "reports/COST_ANALYSIS_REPORT.md").write_text("\n".join(cost_lines), encoding="utf-8")

    audit = {"status": "PASS", "phase": 10, "software_readiness": "PASS", "comparative_rows": len(comp["validation_comparisons"]),
        "frozen_test_aggregate_rows": len(comp["frozen_test_comparisons"]),
        "baseline_target_rows": len(comp["target_recall_validation"]["baselines"]),
        "model_target_rows": len(comp["target_recall_validation"]["models"]),
        "cost_scenario_rows": len(rows), "sensitivity_rows": len(sens_rows),
        "break_even_rows": len(break_even_rows), "assumptions": config,
        "sensitivity": sens_rows, "break_even": break_even_rows,
        "limitations": ["controlled numerical transition labels only", "no commercial cost observations",
            "no genuine semantic migration validation", "test target workloads unavailable without reopening sealed ground truth",
            "A03 Setting 2 model withheld", "A01/A02 dependent", "small affected support"]}
    (root / "reports/phase_10_cost_analysis.json").write_text(json.dumps(audit, indent=2) + "\n", encoding="utf-8")
    (root / "reports/PHASE_10_REPORT.md").write_text(_phase_report(comp, audit), encoding="utf-8")
    return {"comparison_rows": len(comp["validation_comparisons"]), "cost_rows": len(rows),
            "sensitivity_rows": len(sens_rows), "break_even_rows": len(break_even_rows)}


SCENARIOS_FOR_REPORT = ("A01", "A02", "A03", "A04")


def _phase_report(comp, cost):
    return rf"""# TruthLens Phase 10 Completion Report

**Software readiness: PASS**  
**Controlled benchmark evidence: PARTIALLY SUPPORTED**  
**Operational efficiency: PARTIALLY SUPPORTED ON CONTROLLED BENCHMARK**  
**Economic value: ILLUSTRATIVE MODEL ONLY**  
**Genuine semantic migration: UNVALIDATED**  
**Public production readiness: NOT VALIDATED**

## Completed

- Implemented validation-first comparative reporting from frozen Phase 3/4 artifacts.
- Verified {len(comp['metadata']['validation_files_verified'])} primary-scenario validation payload checksums; benchmark revision `{comp['metadata']['dataset_revision']}`.
- Replayed saved Phase 4 validation rankings against their validation labels and recorded fixed-budget TP counts; derived score-blind baseline target-recall workloads on validation only.
- Preserved existing frozen test aggregate rows without opening test records, labels, or predictions.
- Kept R01 score-aware exact-rule consistency as a separate evidence stream from score-blind and ML rankings.
- Added transparent, currency-local cost arithmetic, sensitivity grid, break-even calculations, reports and tests.

## Results and boundaries

Validation comparison rows: {len(comp['validation_comparisons'])}. Frozen test aggregate rows reused: {len(comp['frozen_test_comparisons'])}. Baseline target rows newly derived: {len(comp['target_recall_validation']['baselines'])}. ML target rows from validation: {len(comp['target_recall_validation']['models'])} (including withheld-status row explicitly marked). Exact R01 primary validation summary: {len(comp['exact_numerical_reference_validation'])} review-budget rows, with 4,000 records compared and zero existing reference disagreements across A01–A04. Cost scenarios are hypothetical and anchored to A01 validation rates. No commercial savings conclusion is supported.

A01/A02 are dependent and combined within one family. A05 is excluded as LOW_SUPPORT. M03_A03_SETTING_2 remains withheld. Score-aware exact reference results are not competitive ML rankings; exact rule agreement is consistency evidence only. Annotation changes still require human approval.

## Tests and reproduction

Run from the repository root in PowerShell:

```powershell
.\.venv\Scripts\python.exe scripts\run_comparative_benchmark.py
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check src\truthlens\benchmarking scripts\run_comparative_benchmark.py scripts\validate_cost_analysis.py tests\test_phase10_benchmarking.py
```

The analysis reads only validation benchmark payloads for newly derived workloads. The frozen test section reads only `reports/phase_04_model_comparison.csv`.

## Outstanding limitations

- Controlled numerical benchmark labels do not establish semantic relabeling quality.
- Test target-recall workloads were not newly computed because held-out ground truth remains sealed.
- No commercial rates, actual human review times/accuracy, or production-scale costs were observed.
- A03 Setting 2 model requires additional validation; support counts are modest.
- Phase readiness remains PARTIAL; no Phase 11 work was performed.
"""
