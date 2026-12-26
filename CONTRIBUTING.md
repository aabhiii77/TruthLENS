# Contributing to DataPrecept

## Development setup

Use CPython 3.14 (the only runtime validated for this release) and the existing environment:

```powershell
uv pip install --python .venv\Scripts\python.exe -e ".[dev,ml,api,datasets]"
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check .
```

## Code organization

Application code is in `src/truthlens/`; tests are under `tests/`; bounded scripts are under `scripts/`; configuration and small distributable rule metadata are separate. Follow the public API contract in `docs/PYTHON_SDK.md` and architecture in `docs/ARCHITECTURE.md`.

## Data, models, and research integrity

- Never commit source datasets, raw comments, predictions, SQLite files, reviewer decisions, or model artifacts.
- Do not use or infer held-out test labels for development or model selection. Do not retrain Phase 4 models without a separately approved experiment.
- Do not load a serialized artifact unless its provenance and trusted manifest are reviewed and the operator explicitly opts in. Never use the withheld A03 Setting 2 model.
- Keep controlled numerical evidence distinct from genuine semantic migration evidence. Preserve A01/A02 dependence and A05 low support in analyses.
- New claims need actual test output and reproducible supporting artifacts; report unavailable evidence plainly.

## Quality and reporting

Add focused tests for changed behavior, run the full Python suite and Ruff before submitting. Do not change approved frontend styling without a separate request. Report defects with reproduction steps and avoid attaching records containing private text. External contributions are welcome as proposals; no contribution history or review service is implied.
