# DataPrecept security

## Deployment scope

Use the default unauthenticated API as a single operator on `127.0.0.1`. The shared deployment retains the `X-TruthLENS-Workspace` header used by existing clients. The separate shared-workspace mode adds HTTPS enforcement in production mode, expiring credentials, role checks and workspace isolation. The checked-in deployment templates require site-specific verification before public application hosting. [Deployment guide](docs/DEPLOYMENT_GUIDE.md)

## Sensitive data and models

Keep uploads, SQLite history, reviewer decisions, logs and record-level exports in restricted local storage. The application relies on the host for encryption at rest and backup custody. The shared mode enforces bounded admission and checks analysis artifacts before publishing or exporting evidence. [Operations runbook](docs/OPERATIONS_RUNBOOK.md)

Serialized models can execute code when loaded. Use only separately sourced, explicitly trusted local artifacts with reviewed provenance and matching manifests. No model files are bundled. A03 Setting 2 remains withheld. [Model card](docs/MODEL_CARD.md)

## Reporting a vulnerability

Use **Security → Report a vulnerability** on GitHub to send a private report when that feature is available. Otherwise contact the maintainer privately through the account listed on the repository. Provide the affected version, observed behavior and enough detail to reproduce it safely. Keep credentials, private records and unpatched vulnerability details out of public issues.
