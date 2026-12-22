# TruthLENS frontend

Phase 7 local React + TypeScript interface for the existing TruthLens FastAPI backend. The UI uses Vite, React Router, Tailwind CSS v4, and Lucide. Dependencies are pinned in `package.json` and `package-lock.json`; uploaded data remains in the backend's local storage and is not part of the frontend build.

## Start locally (Windows PowerShell)

From the repository root, start the backend in one terminal:

```powershell
.\.venv\Scripts\python.exe scripts\run_api.py
```

In a second terminal:

```powershell
Set-Location frontend
npm ci
npm run dev
```

Open [http://127.0.0.1:5173/](http://127.0.0.1:5173/). The `/api` Vite proxy forwards requests to `http://127.0.0.1:8000`; no permissive CORS change is required. Run `npm run build`, `npm run typecheck`, `npm run lint`, and `npm test` for local checks.

## Routes

- Public: `/`, `/methodology`, `/docs`.
- Workspace: `/workspace`, `/workspace/datasets`, `/workspace/datasets/:id`, `/workspace/guidelines`, `/workspace/analysis`, `/workspace/runs`, `/workspace/runs/:id`, `/workspace/review`, `/workspace/exports`.

The interface preserves the backend's distinction between verified exact transitions and uncalibrated model rankings. Reviews require explicit operator decisions; exports do not modify the source dataset. The API has no authentication and is for local loopback use only.
