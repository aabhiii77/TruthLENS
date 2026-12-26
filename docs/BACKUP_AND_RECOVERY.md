# DataPrecept backup and recovery

Back up each workspace independently. Stop writes and quiesce the API and worker before taking a snapshot. Drain queued and active work or cancel it first. The tool checks for unfinished runs and exits if work remains. A workspace backup contains source records, evidence and human decisions. Store it in restricted encrypted storage and keep credentials in the operator's secret store.

Run the commands against a single workspace directory. Backup and restore destinations must be separate and nonexistent. Existing directories remain untouched.

```powershell
.venv/Scripts/python scripts/workspace_backup.py backup PATH_TO_WORKSPACE PATH_TO_NEW_BACKUP
.venv/Scripts/python scripts/workspace_backup.py verify PATH_TO_NEW_BACKUP
.venv/Scripts/python scripts/workspace_backup.py restore PATH_TO_NEW_BACKUP PATH_TO_NEW_RESTORED_WORKSPACE
```

For production, add `--service-root ABSOLUTE_SERVICE_ROOT` to maintenance on active service storage. This checks workspace placement and private directory permissions where supported and takes the same exclusive lock as the production service. Use a private, quota-controlled backup destination and encrypt it with operator-managed storage keys. Archive the gateway audit database and journal anchors under separate custody. Workspace backups include their workspace audit database.

Snapshot creation uses SQLite's backup API and copies local artifacts into a private staging directory. Verification checks SQLite integrity, registered source and artifact hashes, the manifest and index rows against original result bytes, and available workspace audit continuity. Restore verifies byte-level parity before promoting the new directory. Protect backup manifests alongside their files. See the [Python SQLite backup reference](https://docs.python.org/3.14/library/sqlite3.html#sqlite3.Connection.backup).

Start the API on the restored copy behind the usual authentication boundary. Verify source lookup, the run summary, a result page, review history and the approved patch. Compare the patch bytes against the prior verified export. Start workers only after topology and configuration checks pass. The existing automated restore probe uses a disposable workspace. Measure recovery time and acceptable data loss on the intended infrastructure before committing to service objectives.

[Deployment guide](DEPLOYMENT_GUIDE.md) · [Operations runbook](OPERATIONS_RUNBOOK.md)
