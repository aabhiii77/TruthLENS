# CLI Reference

Installed console command: `truthlens` (`truthlens.command:main`). All commands support `--help`; version is `truthlens --version`. Errors exit nonzero. JSON outputs omit raw records except the explicitly requested analysis output file.

| Command | Purpose |
|---|---|
| `truthlens doctor` | Runtime, optional dependency, local artifact hash and storage diagnostics. It never downloads dependencies/data or deserializes models. Missing model files are reported as unavailable. |
| `truthlens capabilities` | Shared evidence-bounded capability registry. |
| `truthlens validate FILE` | Validate local UTF-8 JSONL/CSV records. |
| `truthlens guideline validate FILE` | Validate one guideline JSON document. |
| `truthlens guideline compare OLD NEW` / `truthlens compare OLD NEW` | Compare guideline files with the deterministic engine. |
| `truthlens analyze FILE --previous OLD --updated NEW [--mode EXACT]` | Run analysis and write a structured JSON result to `--output-dir`. Exact mode requires all rule evidence. |
| `truthlens analyze ... --mode AUTO|ML_SETTING_1|ML_SETTING_2` | Requires `--model-dir`, `--model-results`, `--guideline-dir`, `--config`, and `--trust-model-artifacts`. The trust flag is explicit consent to local serialized artifact loading. |
| `truthlens benchmark [--root PATH]` | Reproduce Phase 10 only when existing research artifacts are available. New derivations remain validation-only. |
| `truthlens cost --population N --review-rate RATE --hourly-rate RATE` | Illustrative cost arithmetic, not a commercial quote. |
| `truthlens serve [--host 127.0.0.1] [--port 8000]` | Start the existing local API; any non-loopback host is rejected. Requires `[api,ml]`. |

The older Phase 1 dataset audit options remain available as `truthlens --train-samples ... --validation-samples ... --test-samples ...`; they stream only when explicitly invoked and require `[datasets]`. The API provides persistent review decisions/history and approved patch exports; no duplicate CLI persistence system is introduced.

Examples:

```powershell
truthlens doctor
truthlens capabilities
truthlens validate examples\sample_dataset.csv
truthlens guideline validate examples\guideline_previous.json
truthlens compare examples\guideline_previous.json examples\guideline_updated.json
truthlens analyze examples\sample_dataset.csv --previous examples\guideline_previous.json --updated examples\guideline_updated.json --mode EXACT
truthlens cost --population 1000 --review-rate 0.2 --hourly-rate 500 --setup-cost 1000
```

The analysis example runs a supported exact transition on explicitly synthetic fixture data. `examples/exact_analysis.py` writes a new structured result under `examples/output/`.




Stage G verified version, help, doctor, capabilities, validation, comparison and exact output in an isolated installed wheel. Core-only doctor reports unavailable optional dependencies and artifacts while exact analysis remains available.
