# Local Deployment

TruthLENS is a single-operator local application. No public binding, tunnel, firewall change, or cloud deployment is supported. The API has no authentication.

## Windows PowerShell setup

From the repository directory, keep the existing `.venv` and install only the project's pinned environment when required:

```powershell
uv sync --locked --all-extras
npm --prefix frontend ci
```

Use Windows CPython 3.14 and Node 24. Set persistent application storage first, then configure model variables only when trusted artifacts are available.

```powershell
$env:TRUTHLENS_DATA_DIR = Join-Path $env:LOCALAPPDATA 'TruthLens'
$env:TRUTHLENS_MODEL_DIR = (Resolve-Path 'artifacts\models\phase_04').Path
$env:TRUTHLENS_MODEL_RESULTS = (Resolve-Path 'reports\phase_04_model_results.json').Path
$env:TRUTHLENS_TRUST_MODEL_ARTIFACTS = '1'
```

Review the artifacts and their provenance before setting the trust opt-in. The withheld A03 Setting 2 model remains unavailable. Exact numerical processing does not need model files. Do not place source datasets or reviewer exports inside the Python package directory.

## Start services in separate terminals

Terminal 1, backend:

```powershell
.\.venv\Scripts\python.exe -m truthlens.command serve --host 127.0.0.1 --port 8000
```

Keep the backend terminal at the repository root. The service stores SQLite metadata, uploads, analysis outputs and review history under the configured data directory. TRUTHLENS_API_CONFIG and TRUTHLENS_ENGINE_CONFIG select JSON configuration files. TRUTHLENS_GUIDELINE_DIR selects local versioned rules.

Terminal 2, frontend:

```powershell
Set-Location frontend
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Open `http://127.0.0.1:5173`. Check backend endpoints with `Invoke-RestMethod http://127.0.0.1:8000/api/v1/health` and `Invoke-RestMethod http://127.0.0.1:8000/api/v1/readiness`; API docs are `http://127.0.0.1:8000/docs`. Stop each service with Ctrl+C in its own terminal.

The frontend Vite proxy forwards `/api` to `http://127.0.0.1:8000`. No design or API route changes are required for this workflow.

## Production build and container

The existing Vite production build is `npm --prefix frontend run build`. A preview server is for local review only, not secure public hosting. No container configuration is included because it would add another runtime/storage boundary without improving the approved local workflow; container deployment was not executed.

## Readiness boundaries

H.2 verified the local exact, ML, review and export workflows and scoped Chromium behavior. Independent assistive-technology and cross-browser checks remain open. If the page cannot connect, check both terminals and the health endpoint. Use Get-NetTCPConnection to identify a listener on 5173 or 8000 before changing ports. The Vite target must match the API listener. Public production is unvalidated. Public exposure would require authentication, authorization, dependency review, data controls, monitoring and backups.
