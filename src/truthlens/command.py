"""User-facing standard-library command line interface."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import sys

from truthlens import __version__
from truthlens.capabilities import get_capabilities
from truthlens.sdk import (
    analyze_file,
    compare_guidelines,
    load_guideline,
    validate_dataset,
    write_result,
)
from truthlens.runtime import (
    model_directory as runtime_model_directory,
    model_results_path as runtime_model_results,
)


def _json(value):
    print(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False))


def _default_storage() -> Path:
    if os.environ.get("TRUTHLENS_DATA_DIR"):
        return Path(os.environ["TRUTHLENS_DATA_DIR"]).expanduser()
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "TruthLens"
    return Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state")) / "truthlens"


def _doctor(args) -> int:
    required = {name: importlib.util.find_spec(name) is not None for name in ("truthlens",)}
    optional = {
        name: importlib.util.find_spec(name) is not None
        for name in ("datasets", "fastapi", "uvicorn", "sklearn", "joblib")
    }
    model_dir = (
        Path(args.model_dir).expanduser().resolve() if args.model_dir else runtime_model_directory()
    )
    status, models = "READY", []
    manifest = model_dir / "run_manifest.json"
    result_report = (
        Path(args.model_results).expanduser().resolve()
        if args.model_results
        else runtime_model_results()
    )
    if manifest.is_file() and result_report.is_file():
        try:
            info = json.loads(manifest.read_text(encoding="utf-8"))
            for key, item in info.get("models", {}).items():
                if item.get("model_id") == "M03_A03_SETTING_2_seed42":
                    models.append(
                        {
                            "key": key,
                            "status": "REQUIRES_ADDITIONAL_VALIDATION",
                            "checksum_verified": False,
                        }
                    )
                    continue
                path = model_dir / item["path"]
                resolved = path.resolve() if not path.is_symlink() else None
                if resolved is not None and not resolved.is_relative_to(model_dir.resolve()):
                    resolved = None
                digest = (
                    hashlib.sha256(resolved.read_bytes()).hexdigest()
                    if resolved is not None and resolved.is_file()
                    else None
                )
                verified = digest == item.get("sha256")
                models.append(
                    {
                        "key": key,
                        "status": "ELIGIBLE" if verified else "ARTIFACT_INVALID_OR_MISSING",
                        "checksum_verified": verified,
                    }
                )
            if not any(m["status"] == "ELIGIBLE" for m in models):
                status = "DEGRADED"
        except (OSError, ValueError, KeyError, json.JSONDecodeError):
            status = "DEGRADED"
            models = [{"status": "REGISTRY_INVALID", "checksum_verified": False}]
    else:
        status = "DEGRADED"
        models = [{"status": "MODEL_ARTIFACTS_UNAVAILABLE", "checksum_verified": False}]
    benchmark = Path(args.benchmark_manifest or "data/benchmarks/manifest.json")
    runtime_ok = (sys.version_info.major, sys.version_info.minor) == (3, 14)
    details = {
        "status": status if runtime_ok else "UNSUPPORTED_RUNTIME",
        "package_version": __version__,
        "python_version": platform.python_version(),
        "supported_python": ">=3.14,<3.15 (validated runtime scope)",
        "runtime_compatible": runtime_ok,
        "required_dependencies": required,
        "optional_dependencies": optional,
        "model_registry_path": str(model_dir.resolve()),
        "models": models,
        "model_files_deserialized": False,
        "storage_directory": str(_default_storage()),
        "api_dependencies_available": optional["fastapi"] and optional["uvicorn"],
        "benchmark_manifest_available": benchmark.is_file(),
        "diagnostics": "No data, model, or dependency is downloaded automatically.",
    }
    _json(details)
    return 0 if runtime_ok and required["truthlens"] else 1


def _validate(args) -> int:
    _json(validate_dataset(args.path, max_records=args.max_records))
    return 0


def _guideline_validate(args) -> int:
    guideline = load_guideline(args.path)
    _json(
        {
            "valid": True,
            "guideline_id": guideline["guideline_id"],
            "version": guideline["version"],
            "target_attribute": guideline["target_attribute"],
        }
    )
    return 0


def _compare(args) -> int:
    _json(compare_guidelines(load_guideline(args.previous), load_guideline(args.updated)))
    return 0


def _analyze(args) -> int:
    old, new = load_guideline(args.previous), load_guideline(args.updated)
    kwargs = {
        "dataset_id": args.dataset_id,
        "mode": args.mode,
        "review_budget": {"type": "percent", "value": args.review_budget},
    }
    if args.mode != "EXACT":
        if not all((args.model_dir, args.model_results, args.guideline_dir, args.config)):
            raise ValueError(
                "ML/AUTO require --model-dir, --model-results, --guideline-dir and --config"
            )
        if not args.trust_model_artifacts:
            raise ValueError("serialized models require explicit --trust-model-artifacts opt-in")
        config = json.loads(Path(args.config).read_text(encoding="utf-8"))
        kwargs.update(
            model_dir=args.model_dir,
            model_results_path=args.model_results,
            guideline_dir=args.guideline_dir,
            trust_model_artifacts=True,
            engine_config=config,
        )
    result = analyze_file(args.input, old, new, **kwargs)
    output = write_result(result, args.output_dir)
    print(
        json.dumps(
            {
                "run_id": result.audit["run_id"],
                "record_count": len(result.results),
                "proposals": len(result.migration_proposals),
                "source_modified": False,
                "output": str(output.resolve()),
            },
            indent=2,
        )
    )
    return 0


def _benchmark(args) -> int:
    from truthlens.benchmarking.reporting import generate_reports

    root = Path(args.root).resolve()
    if not (root / "reports/phase_03_baseline_results.json").is_file():
        raise ValueError(
            "Phase 3/4 benchmark evidence is unavailable; benchmark command requires the DataPrecept research workspace"
        )
    _json(generate_reports(root))
    return 0


def _cost(args) -> int:
    from truthlens.benchmarking.cost_model import estimate_cost

    row = estimate_cost(
        population=args.population,
        prevalence=args.prevalence,
        review_rate=args.review_rate,
        review_minutes=args.review_minutes,
        hourly_rate=args.hourly_rate,
        setup_cost=args.setup_cost,
        engine_cost_per_1000=args.engine_cost_per_1000,
        qa_rate=args.qa_rate,
        qa_minutes=args.qa_minutes,
        missed_records=args.missed_records,
        missed_record_penalty=args.missed_record_penalty,
    )
    _json(row)
    return 0


def _serve(args) -> int:
    if args.host != "127.0.0.1":
        raise ValueError("the unauthenticated local API may bind only to 127.0.0.1")
    if not 1 <= args.port <= 65535:
        raise ValueError("port must be within 1..65535")
    if importlib.util.find_spec("uvicorn") is None:
        raise RuntimeError("install the API extra: pip install 'truthlens-dataset-impact[api]'")
    import uvicorn

    print(f"DataPrecept API local only: http://127.0.0.1:{args.port}/docs", flush=True)
    uvicorn.run(
        "truthlens.api.main:app",
        host="127.0.0.1",
        port=args.port,
        log_level="info",
        access_log=False,
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=Path(sys.argv[0]).stem if Path(sys.argv[0]).stem == "dataprecept" else "truthlens",
        description="DataPrecept dataset governance and policy impact tools",
    )
    parser.add_argument("--version", action="version", version=f"DataPrecept {__version__}")
    sub = parser.add_subparsers(dest="command")
    doctor = sub.add_parser(
        "doctor", help="check runtime, optional dependencies, artifacts, and local data paths"
    )
    doctor.add_argument("--model-dir")
    doctor.add_argument("--model-results")
    doctor.add_argument("--benchmark-manifest")
    doctor.set_defaults(func=_doctor)
    sub.add_parser(
        "capabilities", help="show evidence-bounded supported capabilities"
    ).set_defaults(func=lambda _a: (_json(get_capabilities()) or 0))
    validate = sub.add_parser("validate", help="validate a local CSV/JSONL dataset")
    validate.add_argument("path")
    validate.add_argument("--max-records", type=int, default=100_000)
    validate.set_defaults(func=_validate)
    guideline = sub.add_parser("guideline", help="validate or compare declarative guidelines")
    gsub = guideline.add_subparsers(dest="guideline_command", required=True)
    gv = gsub.add_parser("validate")
    gv.add_argument("path")
    gv.set_defaults(func=_guideline_validate)
    gc = gsub.add_parser("compare")
    gc.add_argument("previous")
    gc.add_argument("updated")
    gc.set_defaults(func=_compare)
    compare = sub.add_parser("compare", help="compare two guideline JSON files")
    compare.add_argument("previous")
    compare.add_argument("updated")
    compare.set_defaults(func=_compare)
    analyze = sub.add_parser(
        "analyze", help="analyze local data (exact mode requires supported score evidence)"
    )
    analyze.add_argument("input")
    analyze.add_argument("--previous", required=True)
    analyze.add_argument("--updated", required=True)
    analyze.add_argument("--dataset-id", default="local-dataset")
    analyze.add_argument(
        "--mode", choices=("EXACT", "AUTO", "ML_SETTING_1", "ML_SETTING_2"), default="EXACT"
    )
    analyze.add_argument("--review-budget", type=float, default=0.2)
    analyze.add_argument("--output-dir", default="truthlens-output")
    analyze.add_argument("--model-dir")
    analyze.add_argument("--model-results")
    analyze.add_argument("--guideline-dir")
    analyze.add_argument("--config")
    analyze.add_argument(
        "--trust-model-artifacts",
        action="store_true",
        help="explicitly trust the locally supplied serialized model artifacts",
    )
    analyze.set_defaults(func=_analyze)
    benchmark = sub.add_parser(
        "benchmark", help="reproduce Phase 10 validation analysis in the research workspace"
    )
    benchmark.add_argument("--root", default=".")
    benchmark.set_defaults(func=_benchmark)
    cost = sub.add_parser("cost", help="calculate an explicitly hypothetical local cost scenario")
    cost.add_argument("--population", type=int, required=True)
    cost.add_argument("--prevalence", type=float, default=0)
    cost.add_argument("--review-rate", type=float, required=True)
    cost.add_argument("--review-minutes", type=float, default=4)
    cost.add_argument("--hourly-rate", type=float, required=True)
    cost.add_argument("--setup-cost", type=float, default=0)
    cost.add_argument("--engine-cost-per-1000", type=float, default=0)
    cost.add_argument("--qa-rate", type=float, default=0)
    cost.add_argument("--qa-minutes", type=float, default=0)
    cost.add_argument("--missed-records", type=float)
    cost.add_argument("--missed-record-penalty", type=float, default=0)
    cost.set_defaults(func=_cost)
    serve = sub.add_parser("serve", help="start the existing local-only FastAPI service")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.set_defaults(func=_serve)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    # No-argument invocation is safe help; never start data acquisition implicitly.
    if not args:
        build_parser().print_help()
        return 0
    if args[0] == "--version":
        print(f"DataPrecept {__version__}")
        return 0
    if args[0] in {"--help", "-h"}:
        build_parser().print_help()
        return 0
    # Preserve the legacy bounded dataset audit flags without a second implementation.
    if args[0] in {
        "--train-samples",
        "--validation-samples",
        "--test-samples",
        "--seed",
        "--revision",
        "--shuffle-buffer",
        "--cache-dir",
        "--report-dir",
        "--refresh",
    }:
        from truthlens.cli import main as dataset_audit

        return dataset_audit(args)
    parser = build_parser()
    ns = parser.parse_args(args)
    if not hasattr(ns, "func"):
        parser.print_help()
        return 0
    try:
        return ns.func(ns)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"truthlens: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
