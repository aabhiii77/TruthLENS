# DataPrecept operations runbook

## Normal checks

- Check `/healthz` for process liveness and `/readyz` for initialized workspace stores and available audit journals. The admin-authenticated `/api/v1/workspace/metrics` shows run counts, recent workers, expired leases and storage status. Poll it from a trusted monitor with a dedicated workspace administrative credential.
- Alert on `QUEUE_WITHOUT_WORKER`, `EXPIRED_JOB_LEASE` and `STORAGE_NEAR_QUOTA`. Treat persistent growth, rising review/export latency and HTTP 429 as capacity signals. Workspace limits are admission controls. Reserve disk for staged outputs, temporary verified downloads and recovery copies.
- Correlate API requests through `X-Request-ID`, the restricted workspace audit database and structured runtime logs. Audit events contain principal, route template, time and status. Keep credential headers, comments, decision notes and uploaded records out of logs sent outside the workspace.

## Worker, storage and review incidents

- **Queue stops moving.** Check service readiness, worker registration and heartbeat age. Verify backend and worker use the same configuration, path and source revision. Replace the lost worker. An exact job resumes from its last valid checkpoint or fails with a recoverable status if its identity changed. Retry creates a new linked run. Preserve the old run when investigating.
- **Invalid artifact or checkpoint.** Retain the affected run, inputs and approvals. Run `python scripts/verify_run_integrity.py WORKSPACE RUN_ID` against a quiescent workspace or verified copy. On the stopped original service, add `--quarantine-on-failure` to persist an access block on corrupted evidence. Restore a verified backup into a new location or rerun from the verified source after investigating. Review decisions stay attached to the original run.
- **Capacity limit.** Temporarily stop new large uploads. Drain or cancel unneeded jobs. Use the admin retention preview to list expired unreferenced uploads before deleting. Runs and review history require their own retention policy. Verify headroom before restoring admission.
- **Incorrect review or disputed export.** Compare the run ID, decision versions and downloaded checksum. Submit a new authorized decision with the expected version. Generate a new export and retain the original. The source dataset remains immutable.
- **Credential incident.** In production mode, atomically expire or rotate the affected file. If you remove the file, also remove the principal from the startup config before restarting. Keep an administrator provisioned. Check that the old credential receives HTTP 401. Local environment-managed credentials require a restart. Preserve the audit history and check host permissions. Monitor repeated sign-in failures at the proxy as well as the API.
- **Audit incident.** Alert on HTTP 503, `AUDIT_JOURNAL_FAILURE`, intent events without a matching outcome and run-integrity errors. Quiesce writes and reconcile isolated intents against workspace state. The gateway records a durable intent before a write. A committed write whose outcome could not be recorded can still return 503. Retry using the existing idempotency key where supported.

## Security journal retention

Keep an approved retention period in the operator runbook and use the same period for `audit_retention_days` and scheduled archives. Stop the production service before maintenance. Use `python scripts/manage_security_journal.py ROOT JOURNAL` to verify the chain. Add `--archive-to PRIVATE_DIRECTORY/NEW_FILE.jsonl --retain-days 90` to archive a verified prefix and retain its chain anchor. Run the command separately for the gateway `security_audit.db` and each `workspace_audit.db`. Place archives and recorded chain heads under separate operator control. Set archive expiry and legal holds according to organizational policy. The application can detect many local gaps or edits. An administrator who can rewrite the journal and its anchors can reconstruct the chain.

## Release or rollback

Stop admission, drain or cancel active work and record the release hashes. Stop API and worker processes before backing up. Test schema initialization and a full approval journey against a restored copy, then point the service at the approved storage. Rollback to the previous binaries and their matched backup. A downgrade to the frozen release must use its pre-migration database. The frozen candidate's API does not understand durable job schema v2.

[Deployment guide](DEPLOYMENT_GUIDE.md) · [Backup and recovery](BACKUP_AND_RECOVERY.md)
