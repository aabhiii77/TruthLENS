# Local Deployment

DataPrecept opens directly into a single-operator dashboard. The standalone frontend and backend listen on `127.0.0.1`. Anyone who can run applications on that machine can reach the unauthenticated loopback API, so keep it off public networks and tunnels. The existing `TRUTHLENS_*` variables and storage names apply to DataPrecept.

## Windows PowerShell setup

From the repository directory, keep the existing `.venv` and install only the project's pinned environment when required:

```powershell
uv sync --locked --extra api
npm --prefix frontend ci
```

Use Windows CPython 3.14 and Node 24. The default setup needs no account or configuration file changes.

## Start services in separate terminals

Terminal 1, backend:

```powershell
.\.venv\Scripts\python.exe -m truthlens.command serve --host 127.0.0.1 --port 8000
```

Keep the backend terminal at the repository root. On Windows the service defaults to `%LOCALAPPDATA%\TruthLens\api_storage` for SQLite metadata, uploads, analysis outputs and review history. Set `TRUTHLENS_API_STORAGE` to use a different directory. `TRUTHLENS_ENGINE_CONFIG` selects an engine configuration file. `TRUTHLENS_GUIDELINE_DIR` selects local versioned rules.

Terminal 2, frontend:

```powershell
Set-Location frontend
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Open [DataPrecept](http://127.0.0.1:5173/) and choose **Open dashboard**. Check backend endpoints with `Invoke-RestMethod http://127.0.0.1:8000/api/v1/health` and `Invoke-RestMethod http://127.0.0.1:8000/api/v1/readiness`. Open the [API docs](http://127.0.0.1:8000/docs) for endpoint details. Stop each service with Ctrl+C in its own terminal.

The frontend Vite proxy forwards `/api` to `http://127.0.0.1:8000`.

## Optional larger datasets and ML prioritization

The standalone defaults use streaming upload validation, indexed results and durable jobs with 50,000-row and 25 MiB limits. For a larger isolated run, copy `configs/api.json` to a separate configuration file, set `streaming_experimental_limits` to `true`, and set `max_records` and `max_upload_bytes` to the limits for that workload. Point `TRUTHLENS_API_CONFIG` at the copy and `TRUTHLENS_API_STORAGE` at a dedicated directory with room for the source file, output artifacts, and working files. The Datasets page displays the effective API limits.

Exact numerical processing uses recorded scores. To enable eligible ML review prioritization, first verify the local model artifacts and their provenance. Set `TRUTHLENS_MODEL_DIR` to the artifact directory, `TRUTHLENS_MODEL_RESULTS` to the registry JSON, and `TRUTHLENS_TRUST_MODEL_ARTIFACTS=1` in the backend terminal. The withheld A03 Setting 2 model remains unavailable. [Model card](MODEL_CARD.md)

## Build the standalone frontend

Run `npm --prefix frontend run build` to build the standalone site. To serve that build in place of the development server, run `npm --prefix frontend run preview -- --port 5173`. The standard API configuration allows uploads from that loopback origin. For authenticated shared access, follow the [enterprise deployment guide](DEPLOYMENT_GUIDE.md).

## Readiness boundaries

H.2 verified the local exact, ML, review and export workflows and scoped Chromium behavior. Independent assistive-technology and cross-browser checks remain open. If the page cannot connect, check both terminals and the health endpoint. Use Get-NetTCPConnection to identify a listener on 5173 or 8000 before changing ports. The Vite target must match the API listener. Public production is unvalidated. Public exposure would require authentication, authorization, dependency review, data controls, monitoring and backups.
