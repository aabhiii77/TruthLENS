# DataPrecept enterprise deployment

The supported enterprise verification topology is one host with a loopback API, a separate local store for each workspace, and a bounded worker pool. Keep databases and upload files on a local disk. Choose a separate protected directory for backups. Existing `/etc/truthlens` paths, service names and environment settings remain valid. The standard local demonstration launcher remains `.venv/Scripts/python scripts/run_api.py`.

## Build and configure

1. Install the supported Python and Node versions from `pyproject.toml` and the frontend lockfile. From the repository root, run `uv sync --locked --extra api`, `npm --prefix frontend ci`, and `npm --prefix frontend run build:enterprise`. Serve `dist/enterprise-frontend` from the same HTTPS origin as the shared API. This explicit enterprise build replaces the former `VITE_ENTERPRISE` switch. Keep credentials in the service environment or credential files.
2. Copy `configs/enterprise.example.json` to an operator-controlled location. Choose workspace slugs and authorize individual principals with one of the four documented roles. Generate each credential with a cryptographically secure source, such as `secrets.token_urlsafe(32)`. Inject the values through the service environment or a secret manager. Configure real origin values in `allowed_origins`. Restart the service to rotate or revoke a credential and verify old credentials receive HTTP 401. Do not add secrets to a source manifest.
3. Run `uv run --locked --extra api python scripts/run_enterprise.py --config PATH_TO_CONFIG --storage PATH_TO_STORE --port 8000`. The service listens on 127.0.0.1. Each workspace starts a bounded dispatcher. For a separate worker process use the local durable API configuration with `workers_enabled=false` and the same storage and engine settings through [run_worker.py](../scripts/run_worker.py).
4. Serve the built UI and reverse-proxy `/api/`, `/healthz` and `/readyz` under one HTTPS origin. The [NGINX example](../configs/enterprise.nginx.example.conf) defaults to a loopback listener. Replace the static root, certificate, private key and origin paths. Match HTTP body caps to the selected workspace file limit. Use TLS 1.2 or 1.3 and restrict access to private keys. Review the [NGINX HTTPS configuration reference](https://nginx.org/en/docs/http/configuring_https_servers.html).

Only `/healthz` and `/readyz` provide status responses without a token in shared mode. The proxy must forward a loopback Host value. Credentialed requests require the workspace header and bearer token. Optional principal `expires_at` values must include a timezone. Configure independent expiration and rotation for each principal. The gateway limits login failures globally and requests per principal on each process. It checks configured origins on mutations and limits JSON requests to 1 MiB. Restrict direct host access and run the service under an account with exclusive workspace storage permissions. Use a managed identity integration and network, privacy and security review before opening shared access outside a controlled pilot.

The local runner can also use `--certificate` and `--private-key` to test TLS on loopback. Browser credential entry is in memory. Each role's allowed actions are enforced by the API.

## Production-mode pilot

Use the [production configuration](../configs/enterprise.production.example.json), the [HTTPS reverse-proxy template](../configs/enterprise.production.nginx.example.conf) and a dedicated service account. Provision an absolute private directory for the workspace root and a protected file for each principal. Generate an individual token with `secrets.token_urlsafe(32)` and supply it as the `token` value in that file. Set `expires_at` to a timezone-aware ISO 8601 time. Keep these files outside the repository. Atomically replace a file to rotate its token or set its expiry in the past to revoke access. Removing a credential file also revokes access immediately. Remove its principal from the config before the next startup. The application rereads credentials on each request. Use exclusive owner permissions on Unix and enforce equivalent service-account ACLs on Windows.

```sh
python scripts/run_enterprise.py --require-production \
  --config /etc/truthlens/production.json --storage /var/lib/truthlens \
  --certificate /etc/truthlens/tls/backend.pem --private-key /etc/truthlens/tls/backend.key
```

The proxy validates the backend certificate against its own trust configuration. Its backend name must match the certificate. Set the browser origin in the workspace configuration and preserve `Content-Length` for requests that require it. Confirm the proxy can reach both loopback probes over TLS. Validate the site-specific config with `nginx -t`. The [systemd service template](../configs/truthlens-enterprise.example.service) supervises a single gateway and its workers. Use `systemd-analyze verify` with the actual installation paths before enabling it. [NGINX upstream TLS directives](https://nginx.org/en/docs/http/ngx_http_proxy_module.html) · [systemd service reference](https://www.freedesktop.org/software/systemd/man/latest/systemd.service.html)

Reserve quota-controlled volumes for workspace storage, proxy body staging and service temporary files. Workspace admission accounts for queued output and export budgets. Host quotas also cover log growth, database sidecars, SQLite sort files and crash or restore overlap. Validate resource limits, authorization, identity lifecycle, transport, alerts and recovery in the intended environment before sharing access with operators.

[Operations runbook](OPERATIONS_RUNBOOK.md) · [Backup and recovery](BACKUP_AND_RECOVERY.md)
