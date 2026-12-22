"""Reconcile Stage E against local validation artifacts. Never invoke training or inference."""

import csv
import hashlib
import io
import json
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from truthlens.benchmarking.comparison import policy_target  # noqa: E402
from truthlens.engine.registry import ModelRegistry  # noqa: E402
from truthlens.engine.router import route  # noqa: E402
from truthlens.engine.comparison import compare_guidelines  # noqa: E402
from truthlens.guidelines.registry import canonical_sha256, load_registry  # noqa: E402

REPORTS = ROOT / "reports"
BENCH = ROOT / "data/benchmarks"
MODELS = ROOT / "artifacts/models/phase_04"
BASE = ROOT / "data/baseline_runs/7481eeb71b5e8fc259188ed7e4bd5bfd091041662dc574601cd071455324b2bd"
REV = "f2970eb3a55777454c94069077cc8d9b5866312d"
SEED = 20261217
DRAWS = 1000
BUDGETS = (50, 100, 200, 300, 500, 1000)
SCENARIOS = ("A01", "A02", "A03", "A04", "A05")
SETTINGS = ("SETTING_1", "SETTING_2")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def records(path, expected=None):
    path = path.resolve(strict=True)
    assert ROOT in path.parents and "test" not in path.parts
    assert path.suffix == ".jsonl" and not path.name.startswith("test-")
    assert (
        "validation" in path.parts
        or path.parent == ROOT / "data/raw"
        and path.name.startswith(("train-", "validation-"))
    )
    data = path.read_bytes()
    digest = sha(data)
    if expected is not None:
        assert digest == expected, path.name
    return [json.loads(line) for line in data.splitlines()], digest


def close(a, b):
    assert math.isclose(a, b, rel_tol=1e-11, abs_tol=1e-12), (a, b)


def sources(p1, p2, manifest):
    assert (
        p1["provenance"]["dataset_id"]
        == manifest["configuration"]["dataset_id"]
        == "google/civil_comments"
    )
    assert p1["provenance"]["revision"] == manifest["configuration"]["dataset_revision"] == REV
    assert canonical_sha256(manifest["configuration"]) == manifest["configuration_key"]
    samples = {}
    for split, n in (("train", 5000), ("validation", 1000)):
        cache = p1["sampling"]["cache"][split]
        path = ROOT / "data/raw" / Path(cache["path"].replace("\\", "/")).name
        assert path.name.startswith(split + "-")
        meta = read(path.with_suffix(".meta.json"))
        req = meta["request"]
        assert (
            req["dataset"],
            req["revision"],
            req["split"],
            req["seed"],
            req["shuffle_buffer"],
        ) == ("google/civil_comments", REV, split, 42, 10000)
        rows, digest = records(path, cache["sha256"])
        assert (
            digest
            == meta["sha256"]
            == p2["source_dataset_checksums"][split]
            == manifest["source_samples"][split]["sha256"]
        )
        assert len(rows) == n
        samples[split] = rows
    train, valid = samples.values()
    assert {x["text"] for x in train}.isdisjoint(x["text"] for x in valid)
    grouped = defaultdict(list)
    for x in train:
        grouped[x["text"]].append(x)
    excluded = Counter()
    for group in grouped.values():
        if len(group) > 1:
            if all(x == group[0] for x in group):
                excluded["exact_duplicate_same_scores"] += len(group) - 1
            else:
                excluded["conflicting_duplicate_scores_quarantine"] += len(group)
    assert (
        excluded == p2["duplicate_analysis"]["exclusions_by_reason"]
        and sum(excluded.values()) == 13
    )
    assert len({x["text"] for x in valid}) == 1000
    fields = set(p1["observed_schema"])
    by_id = {}
    for i, row in enumerate(valid):
        assert set(row) == fields and all(
            type(row[k]) in (int, float) and 0 <= row[k] <= 1 for k in fields - {"text"}
        )
        rid = sha(
            json.dumps(
                ["google/civil_comments", REV, "validation", digest, i, sha(row["text"].encode())],
                separators=(",", ":"),
            ).encode()
        )
        by_id[rid] = row
    return by_id


def truth(scenario, spec, raw, manifest, p2):
    def payload(name):
        rel = f"{scenario}/validation/{name}.jsonl"
        assert manifest["outputs"][rel] == p2["output_file_checksums"][rel]
        return records(BENCH / rel, manifest["outputs"][rel]["sha256"])[0]

    gt = payload("evaluation_ground_truth")
    s1 = payload("setting1_text_guidelines")
    s2 = payload("setting2_text_guidelines_previous_label")
    transitions = (
        "UNCHANGED_NEGATIVE",
        "NEGATIVE_TO_POSITIVE",
        "POSITIVE_TO_NEGATIVE",
        "UNCHANGED_POSITIVE",
    )
    counts = Counter()
    y = []
    previous = []
    for (rid, row), g, a, b in zip(raw.items(), gt, s1, s2, strict=True):
        tox = row["toxicity"]
        old, new = {
            "A01": (tox >= 0.5, tox >= 0.3),
            "A02": (tox >= 0.3, tox >= 0.5),
            "A03": (row["insult"] >= 0.5, row["insult"] >= 0.3),
            "A04": (row["identity_attack"] >= 0.5, row["identity_attack"] >= 0.2),
            "A05": (tox >= 0.5, tox >= 0.5 or row["threat"] >= 0.3),
        }[scenario]
        expected = transitions[2 * old + new]
        common = {
            "record_id": rid,
            "source_split": "validation",
            "scenario_id": scenario,
            "source_dataset_revision": REV,
            "source_dataset_id": "google/civil_comments",
        }
        assert common.items() <= g.items() and g["record_validity_status"] == "VALID"
        assert (g["previous_label"], g["updated_label"], g["impact_classification"]) == (
            old,
            new,
            expected,
        )
        assert all(row[k] == v for k, v in g["supporting_annotation_scores"].items())
        for side, rule in (
            ("previous", spec.previous_guideline),
            ("updated", spec.updated_guideline),
        ):
            assert (
                g[side + "_guideline_id"] == rule["guideline_id"]
                and g[side + "_guideline_version"] == rule["version"]
            )
            common[side + "_guideline"] = {
                k: rule[k]
                for k in (
                    "guideline_id",
                    "version",
                    "target_attribute",
                    "title",
                    "description",
                    "rule_type",
                    "rule",
                )
            }
        assert a == common | {"text": row["text"]} and b == a | {"previous_label": int(old)}
        counts[expected] += 1
        y.append(int(old != new))
        previous.append(int(old))
    for name in transitions:
        assert (
            counts[name]
            == manifest["scenario_statistics"][scenario]["splits"]["validation"][name.lower()]
        )
    return np.array(y), np.array(previous), counts


def order(rows, index):
    ids = [r["record_id"] for r in rows]
    assert len(ids) == len(index) and set(ids) == index.keys()
    assert rows == sorted(rows, key=lambda r: (-r["ranking_score"], r["record_id"]))
    scores = np.array([float(r["ranking_score"]) for r in rows])
    assert np.all(np.isfinite(scores))
    return np.array([index[rid] for rid in ids]), scores


def measure(y, ranking):
    perm, scores = ranking
    n = len(y)
    pos = int(y.sum())
    assert n == 1000 and 0 < pos < n
    hits = y[perm].cumsum()
    ends = np.flatnonzero(np.r_[scores[1:] != scores[:-1], True])
    rec = np.r_[0, hits[ends] / pos]
    prec = np.r_[1, hits[ends] / (ends + 1)]
    res = {
        "ap": float(np.diff(rec) @ prec[1:]),
        "pr_auc": float(np.trapezoid(prec, rec)),
        "reviews95": int(np.searchsorted(hits, math.ceil(0.95 * pos))) + 1,
    }
    budgets = {}
    for k in BUDGETS:
        tp = int(hits[k - 1])
        budgets[k] = dict(
            tp=tp,
            fp=k - tp,
            tn=n - pos - k + tp,
            fn=pos - tp,
            precision=tp / k,
            recall=tp / pos,
            fnr=1 - tp / pos,
            f1=2 * tp / (k + pos),
        )
    return res, budgets


def bootstrap(y, ranking, weights):
    # Multiplicities preserve the same paired sample across rankings. Group ties for AP only.
    perm, scores = ranking
    ends = np.flatnonzero(np.r_[scores[1:] != scores[:-1], True])
    w = weights[:, perm]
    p = w * y[perm]
    cnt = w.cumsum(axis=1)
    hits = p.cumsum(axis=1)
    total = hits[:, -1]
    selected = cnt[:, ends]
    tp = hits[:, ends]
    precision = np.divide(tp, selected, out=np.zeros_like(tp, dtype=float), where=selected > 0)
    ap = (np.diff(tp, axis=1, prepend=0) * precision).sum(axis=1) / total
    rates = {}
    for k in BUDGETS[1:]:
        i = (cnt >= k).argmax(axis=1)
        rows = np.arange(len(i))
        found = hits[rows, i] - (cnt[rows, i] - k) * y[perm[i]]
        rates[k] = dict(precision=found / k, recall=found / total)
    return ap, rates


def interval(x):
    return np.quantile(x, [0.025, 0.975]).tolist()


def check_comparisons(p10, sc, setting, y, ranking, stats, metrics, method, seed=None):
    """Reconcile Phase 10 fixed budgets and retrospective prefixes independently."""
    matches = [
        r
        for r in p10["validation_comparisons"]
        if (r["scenario_id"], r["setting"], r["method_id"], r["random_seed"])
        == (sc, setting, method, seed)
    ]
    assert sorted(r["reviewed_records"] for r in matches) == list(BUDGETS)
    for r in matches:
        k = r["reviewed_records"]
        assert r["eligible_records"] == len(y) and r["affected_records"] == y.sum()
        assert (
            r["discovered_affected"] == metrics[k]["tp"]
            and r["missed_affected"] == metrics[k]["fn"]
        )
        close(r["average_precision"], stats["ap"])
        close(r["recall"], metrics[k]["recall"])
        close(r["precision"], metrics[k]["precision"])
    group = "models" if method.startswith("M") else "baselines"
    targets = [
        r
        for r in p10["target_recall_validation"][group]
        if (r["scenario_id"], r["setting"], r.get("model_id", r.get("baseline_id")), r.get("seed"))
        == (sc, setting, method, seed)
    ]
    assert len(targets) == 4
    hits = y[ranking[0]].cumsum()
    for r in targets:
        k = int(np.searchsorted(hits, math.ceil(r["target_recall"] * int(y.sum())))) + 1
        assert k == r["minimum_reviews"] and y.sum() - hits[k - 1] == r["missed_at_target"]
        close(k / len(y), r["review_workload"])


def baseline(sc, setting, y, index, p3, run, prior, p10):
    candidates = {}
    for bid in ("B01", "B02", "B03", "B04"):
        if (bid == "B02" and setting == "SETTING_1") or (bid == "B04" and sc == "A04"):
            continue
        seeds = list(range(42, 47)) if bid == "B01" else [None]
        ranks = []
        for seed in seeds:
            rel = f"predictions/{bid}/{sc}/validation/{setting}/seed-{seed or 'none'}.jsonl"
            key = rel.replace("/", "\\")
            assert p3["run_artifacts"][key] == run["artifacts"][key]
            rows, _ = records(BASE / rel, p3["run_artifacts"][key]["sha256"])
            rank = order(rows, index)
            if bid == "B02":
                assert np.array_equal(rank[1], prior[rank[0]] == (sc == "A02"))
            stats, budgets = measure(y, rank)
            check_comparisons(p10, sc, setting, y, rank, stats, budgets, bid, seed)
            stored = [
                x
                for x in p3["candidate_metrics"]
                if (
                    x["scenario_id"],
                    x["evaluation_setting"],
                    x["dataset_split"],
                    x["baseline_id"],
                    x["random_seed"],
                )
                == (sc, setting, "validation", bid, seed)
            ]
            assert len(stored) == 6
            for x in stored:
                k = x["selected_record_count"]
                assert k == round(x["review_budget"] * len(y)) and x[
                    "evaluable_record_count"
                ] == len(y)
                close(stats["ap"], x["average_precision"])
                close(stats["pr_auc"], x["pr_auc_trapezoidal"])
                for name, field in zip(
                    ("tp", "fp", "tn", "fn", "fnr", "precision", "recall", "f1"),
                    (
                        "true_positives",
                        "false_positives",
                        "true_negatives",
                        "false_negatives",
                        "false_negative_rate",
                        "precision",
                        "recall",
                        "f1",
                    ),
                    strict=True,
                ):
                    close(budgets[k][name], x[field])
            ranks.append((rank, stats, budgets))
        candidates[bid] = ranks
    aps = {bid: mean(r[1]["ap"] for r in ranks) for bid, ranks in candidates.items()}
    best = max(aps, key=lambda bid: (aps[bid], bid))
    return best, aps, candidates[best]


def selection(p4, run, config):
    assert run["seed"] == config["seed"] == 42
    expected = {
        (fam, par, v)
        for fam, settings in config["families"].items()
        for par in ("C", "alpha")
        for v in settings.get(par, [])
    }
    assert len(expected) == 8 and len(p4["candidates"]) == 56
    winners = {}
    for winner in p4["selected_models"]:
        sc, setting = winner["scenario"], winner["setting"]
        key = sc + "|" + setting
        entry = run["models"][key]
        assert winner["model_id"] == entry["model_id"]
        if key == "A02|SETTING_1":
            assert (
                entry["reused_from"] == "A01|SETTING_1"
                and entry["sha256"] == run["models"]["A01|SETTING_1"]["sha256"]
            )
            continue
        group = [x for x in p4["candidates"] if x["scenario"] == sc and x["setting"] == setting]
        assert {(x["family"], x["param"], x["value"]) for x in group} == expected
        best = min(
            group, key=lambda r: (-r["ap"], -r["recall20"], r["family"], r["param"], r["value"])
        )
        assert (
            best["family"] == entry["family"]
            and {best["param"]: best["value"]} == entry["parameter"]
        )
        assert winner["train_records"] == 4987 and winner["features"] == 20000 + int(
            setting == "SETTING_2"
        )
        close(best["ap"], winner["validation_ap"])
        close(best["recall20"], winner["validation_recall_at_20"])
        winners[key] = {k: v for k, v in best.items() if k != "fit_seconds"} | {
            "top_ap_ties": sum(x["ap"] == best["ap"] for x in group)
        }
    return winners


def frozen(p4, run, p10):
    # Reverse ONLY the two key renames from finalize_phase4_report.py in memory.
    old = [
        {k.replace("unconstrained_same_setting_", "text_model_"): v for k, v in x.items()}
        for x in p4["test_results"]
    ]
    assert sha(json.dumps(old, sort_keys=True).encode()) == run["test_results_sha256"]
    assert run["test_evaluation"] == p4["test_evaluation"] == "COMPLETED"
    rows = p10["frozen_test_comparisons"]
    assert len(rows) == 48
    for row in rows:
        source = next(
            x
            for x in p4["test_results"]
            if (x["scenario"], x["setting"]) == (row["scenario_id"], row["setting"])
        )
        assert (
            source["model_id"] == row["model_id"]
            and source["average_precision"] == row["average_precision"]
        )
        b = source["budgets"][str(row["review_budget"])]
        for name, key in (
            ("selected_count", "reviewed_records"),
            ("tp", "discovered_affected"),
            ("fn", "missed_affected"),
            ("recall", "recall"),
            ("precision", "precision"),
        ):
            assert b[name] == row[key]
    return {
        "label": "HISTORICAL FROZEN TEST EVIDENCE",
        "aggregate_rows_matched": len(rows),
        "original_key_digest": run["test_results_sha256"],
        "payload_access": False,
    }


def economics(missed):
    cost = read(REPORTS / "phase_10_cost_analysis.json")
    assert cost["assumptions"] == read(ROOT / "configs/cost_analysis.json")
    with (REPORTS / "phase_10_cost_scenarios.csv").open(encoding="utf8") as stream:
        rows = list(csv.DictReader(stream))
    for row in rows:
        rate, n, name = (
            float(row["hourly_rate_assumption"]),
            int(row["population"]),
            row["scenario"],
        )
        manual = name == "MANUAL_ALL"
        exact = name == "EXACT_PROPOSALS"
        reviews = n if manual else int(n * (0.062 if exact else 0.2))
        qa = reviews // 10 if "PLUS" in name else 0
        assert (reviews, qa, 0 if manual or exact else n * missed // 1000) == tuple(
            int(row[k]) for k in ("reviewed_records", "qa_records", "projected_missed_affected")
        )
        total = round(
            rate * (reviews * (4.5 if exact else 4) + qa * 2) / 60 + (0 if manual else 1000), 4
        )
        full = round(rate * n * 4 / 60, 4)
        for field, value in (
            ("total_cost", total),
            ("manual_all_cost_reference", full),
            ("difference_vs_manual_all", round(full - total, 4)),
        ):
            close(float(row[field]), value)
    for r in cost["sensitivity"]:
        x = {
            "review_minutes": 4,
            "qa_rate": 0.1,
            "engine_cost_per_1000": 0,
            r["parameter"]: r["value"],
        }
        close(
            r["total_cost"],
            1000
            + r["hourly_rate_assumption"] * 2000 * (x["review_minutes"] + 2 * x["qa_rate"]) / 60
            + 10 * x["engine_cost_per_1000"],
        )
    for r in cost["break_even"]:
        rate, n = r["hourly_rate_assumption"], r["population"]
        saving = rate * (4 - 0.2 * 4 - 0.02 * 2) / 60
        close(r["variable_saving_per_record"], saving)
        close(r["manual_cost"], n * rate * 4 / 60)
        close(r["proposed_cost"], 1000 + n * rate * 0.84 / 60)
        close(r["manual_minus_proposed"], saving * n - 1000)
        assert r["minimum_population_break_even"] == math.ceil(1000 / saving)
    return {
        "scenario_rows": len(rows),
        "sensitivity_rows": len(cost["sensitivity"]),
        "continuous_break_even_rows": len(cost["break_even"]),
    }


def failures(raw, y, prior, ranking, sc):
    perm, _ = ranking
    texts = [r["text"] for r in raw.values()]
    lengths = np.array(list(map(len, texts)))
    fp = [i for i in perm[:200] if not y[i]]
    fn = [i for i in perm[200:] if y[i]]
    ids = list(raw)
    ranks = np.argsort(perm) + 1
    selected = {"first_fp": fp[0]}
    if fn:
        selected.update(
            last_fn=fn[-1],
            short_fn=min(fn, key=lengths.__getitem__),
            long_fn=max(fn, key=lengths.__getitem__),
        )
        for key, pattern in [
            ("negation_fn", r"\b(?:no|not|never)\b"),
            ("context_fn", r"\b(?:that|they|this|it)\b.*\?"),
        ]:
            match = next((i for i in fn if re.search(pattern, texts[i], re.I)), None)
            if match is not None:
                selected[key] = match
    return {
        "cases": {
            k: {
                "id": ids[i][:16],
                "rank": int(ranks[i]),
                "characters": int(lengths[i]),
                "old": int(prior[i]),
                "attribute_fraction": raw[ids[i]][
                    {"A03": "insult", "A04": "identity_attack"}.get(sc, "toxicity")
                ],
                "distinct_word_tokens": len(set(re.findall(r"\b\w\w+\b", texts[i].lower()))),
            }
            for k, i in selected.items()
        },
        "fp_outside_possible_group": sum(int(prior[i] != (sc == "A02")) for i in fp),
        "fn_outside_possible_group": sum(int(prior[i] != (sc == "A02")) for i in fn),
        "fn_short_le_80": sum(int(lengths[i] <= 80) for i in fn),
        "fn_long_ge_600": sum(int(lengths[i] >= 600) for i in fn),
    }


def task(sc, setting, y, prior, raw, weights, p3, p4, p10, run, registry):
    index = {rid: i for i, rid in enumerate(raw)}
    original = next(
        x for x in p4["validation_results"] if (x["scenario"], x["setting"]) == (sc, setting)
    )
    model = original["model_id"]
    allowed = registry.model_entries[sc, setting]["operational_eligibility"] == "ELIGIBLE"
    assert allowed == ((sc, setting) != ("A03", "SETTING_2"))
    expected = p10["metadata"]["frozen_validation_prediction_checksums"].get(model)
    assert bool(expected) == allowed
    pred, digest = records(MODELS / "predictions/validation" / f"{sc}_{setting}.jsonl", expected)
    rank = order(pred, index)
    if setting == "SETTING_2":
        assert np.array_equal(rank[1] == -1e12, prior[rank[0]] != (sc == "A02"))
    stats, metrics = measure(y, rank)
    close(stats["ap"], original["average_precision"])
    close(stats["pr_auc"], original["pr_auc_trapezoidal"])
    assert stats["reviews95"] == original["minimum_recall_budgets"]["95%"]["selected_count"]
    selected = next(
        x for x in p4["selected_models"] if (x["scenario"], x["setting"]) == (sc, setting)
    )
    close(selected["validation_ap"], original["unconstrained_same_setting_average_precision"])
    close(
        selected["validation_recall_at_20"],
        original["unconstrained_same_setting_budgets"]["0.2"]["recall"],
    )
    if allowed:
        check_comparisons(p10, sc, setting, y, rank, stats, metrics, model)
    bid, aps, bases = baseline(sc, setting, y, index, p3, run, prior, p10)
    assert {
        r["matched_baseline_id"]
        for r in p10["frozen_test_comparisons"]
        if (r["scenario_id"], r["setting"]) == (sc, setting)
    } == {bid}
    weights = weights[(weights @ y) > 0]
    boot, rates = bootstrap(y, rank, weights)
    comps = [bootstrap(y, r, weights) for r, _, _ in bases]
    delta = interval(boot - np.mean([c[0] for c in comps], axis=0))
    info = {
        "model": model,
        "operational": allowed,
        "prediction_sha256": digest,
        "baseline_aps": aps,
        "matched": bid,
        "excluded_draws": DRAWS - len(weights),
        "ap_delta_95": delta,
        "failures": failures(raw, y, prior, rank, sc),
    }
    rows = []
    for k in BUDGETS:
        check = original["budgets"][str(k / 1000)]
        assert check["selected_count"] == k
        for field in ("tp", "fp", "fn", "precision", "recall", "f1"):
            close(check[field], metrics[k][field])
        close(check["workload_reduction"], 1 - k / 1000)
        if k == 50:
            continue
        row = dict(
            scenario=sc,
            setting=setting,
            model_id=model,
            operational=allowed,
            eligible=len(y),
            affected=int(y.sum()),
            prevalence=float(y.mean()),
            coverage=1,
            abstentions=0,
            reviewed=k,
            workload=k / 1000,
            reduction=1 - k / 1000,
            **stats,
            **metrics[k],
            baseline=bid,
            baseline_seeds=len(bases) if bid == "B01" else 0,
            ap_delta=stats["ap"] - aps[bid],
            delta_lo=delta[0],
            delta_hi=delta[1],
        )
        for field in stats:
            row["baseline_" + field] = mean(b[field] for _, b, _ in bases)
        for field in metrics[k]:
            row["baseline_" + field] = mean(b[k][field] for _, _, b in bases)
        for field in ("precision", "recall"):
            row[field + "_lo"], row[field + "_hi"] = interval(rates[k][field])
            row["baseline_" + field + "_lo"], row["baseline_" + field + "_hi"] = interval(
                np.mean([c[1][k][field] for c in comps], axis=0)
            )
        row["baseline_tp_by_seed"] = (
            "|".join(str(b[k]["tp"]) for _, _, b in bases) if bid == "B01" else ""
        )
        rows.append(row)
    return info, rows


def main():
    if not __debug__:
        raise RuntimeError("assertions must be enabled")
    p1, p2, p3, p4, p5, p10 = [
        read(REPORTS / f"phase_{name}.json")
        for name in (
            "01_dataset_audit",
            "02_benchmark_audit",
            "03_baseline_results",
            "04_model_results",
            "05_engine_audit",
            "10_comparative_results",
        )
    ]
    manifest = read(BENCH / "manifest.json")
    baseline_run = read(BASE / "run_manifest.json")
    config = read(ROOT / "configs/ml_experiments.json")
    registry = ModelRegistry(
        MODELS, REPORTS / "phase_04_model_results.json", ROOT / "configs/guidelines"
    )
    run = registry.manifest
    digest = sha((BENCH / "manifest.json").read_bytes())
    assert (
        digest
        == p2["output_file_checksums"]["manifest.json"]["sha256"]
        == p3["benchmark_manifest_identifier"]
        == p4["benchmark_integrity"]["manifest_sha256"]
        == run["benchmark_manifest_sha256"]
        == p10["metadata"]["benchmark_manifest_sha256"]
        == baseline_run["configuration"]["benchmark_manifest_sha256"]
    )
    assert all(r["dataset_revision"] == REV for r in (p3, p4, p5, run, p10["metadata"]))
    assert (
        sha((ROOT / "configs/ml_experiments.json").read_bytes())
        == run["config_sha256"]
        == p4["config_sha256"]
    )
    assert (
        canonical_sha256(read(ROOT / "configs/baselines.json"))
        == p3["baseline_configuration_checksum"]
    )
    assert (
        canonical_sha256(read(ROOT / "configs/lexical_v1.json"))
        == p3["lexical_configuration_checksum"]
    )
    specs = load_registry(ROOT / "configs/guidelines")
    assert (
        {k: v for spec in specs.values() for k, v in spec.guideline_checksums.items()}
        == p2["guideline_configuration_checksums"]
        == manifest["configuration"]["guideline_sha256"]
    )
    assert registry.runtime_compatible and len(registry.model_entries) == 8
    assert all(x["artifact_checksum_verified"] for x in registry.model_entries.values())
    raw = sources(p1, p2, manifest)
    result = {
        "revision": REV,
        "manifest_sha256": digest,
        "raw_verified": {s: p2["source_dataset_checksums"][s] for s in ("train", "validation")},
        "environment": registry.runtime,
        "winners": selection(p4, run, config),
        "frozen": frozen(p4, run, p10),
        "transitions": {},
        "tasks": {},
        "routes": {},
        "bootstrap_seed": SEED,
        "draws": DRAWS,
    }
    weights = np.random.default_rng(SEED).multinomial(1000, np.full(1000, 0.001), size=DRAWS)
    rows = []
    for sc in SCENARIOS:
        spec = specs[sc]
        y, prior, counts = truth(sc, spec, raw, manifest, p2)
        result["transitions"][sc] = dict(counts)
        old, new = spec.previous_guideline, spec.updated_guideline
        example = {
            "text": next(iter(raw.values()))["text"],
            "previous_label": int(prior[0]),
            "previous_label_guideline_id": old["guideline_id"],
            "previous_label_guideline_version": old["version"],
        }
        change = compare_guidelines(old, new)
        methods = [
            route(example, old, new, change, mode, registry)["method"]
            for mode in ("AUTO", "ML_SETTING_2")
        ]
        result["routes"][sc] = methods
        assert methods == {"A03": ["SETTING_1", "ABSTAIN"], "A05": ["ABSTAIN", "ABSTAIN"]}.get(
            sc, ["SETTING_2", "SETTING_2"]
        )
        if sc == "A05":
            assert y.sum() == 1 and p2["scenario_suitability"][sc]["status"] == "LOW_SUPPORT"
            continue
        for setting in SETTINGS:
            info, table = task(
                sc, setting, y, prior, raw, weights, p3, p4, p10, baseline_run, registry
            )
            result["tasks"][sc + "_" + setting] = info
            rows.extend(table)
    for r in p5["experiments"]["E02_ml_prioritization"]:
        row = next(
            x
            for x in rows
            if (x["scenario"], x["setting"], x["reviewed"])
            == (r["scenario"], r["effective_setting"], 200)
        )
        close(row["ap"], r["average_precision"])
        assert (
            row["coverage"] == r["coverage"]
            and row["abstentions"] == r["abstained"]
            and row["fn"] == r["missed_affected_at_20"]
        )
    result["economic_checks"] = economics(rows[1]["fn"])
    policies = p10["target_recall_validation"]["operational_policies"]
    corrections = []
    for r in policies:
        actual = [
            x
            for x in p10["validation_comparisons"]
            if (x["scenario_id"], x["setting"], x["method_id"])
            == (r["scenario_id"], r["setting"], r["policy_id"])
        ]
        assert len(actual) == 1
        assert actual[0]["reviewed_records"] == (1000 if r["policy_id"] == "P01" else 0)
        assert actual[0]["missed_affected"] == (
            0 if r["policy_id"] == "P01" else r["affected_records"]
        )
        corrected = policy_target(r["policy_id"], r["eligible_records"], r["affected_records"])
        if any(r[k] != v for k, v in corrected.items()):
            assert r["policy_id"] == "P01"
            corrections.append(
                {k: r[k] for k in ("scenario_id", "setting", "target_recall", "minimum_reviews")}
            )
    assert len(corrections) == 32
    result["phase10_erratum"] = {
        "policy": "P01",
        "historical_rows_to_supersede": corrections,
        "corrected_for_each": policy_target("P01", 1000, 62),
    }
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    csv_data = buf.getvalue().encode()
    result["metrics_sha256"] = sha(csv_data)
    csv_path = REPORTS / "STAGE_E_VALIDATION_METRICS.csv"
    audit = REPORTS / "stabilization_stage_e_audit.json"
    if sys.argv[1:] == ["--write"]:
        data = read(audit) if audit.exists() else {}
        data["measurements"] = result
        audit.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf8")
        csv_path.write_bytes(csv_data)
    elif not sys.argv[1:]:
        assert read(audit)["measurements"] == result and csv_path.read_bytes() == csv_data
    else:
        raise SystemExit("use --write to refresh Stage E measurements or omit to verify")
    print(
        "PASS: 5000 rule comparisons, 8 rankings, 40 budget rows, 32 P01 corrections, 48 frozen aggregate rows"
    )


if __name__ == "__main__":
    main()
