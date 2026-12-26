"""Authenticated single-host workspaces over separate local stores."""

import asyncio
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import datetime, timedelta, timezone
from hmac import compare_digest
import logging
import os
from pathlib import Path
import re
import shutil
import time
import uuid

from fastapi import FastAPI
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse

from truthlens.api.main import create_app
from truthlens.api.security_controls import (
    AuditJournal, AuditUnavailable, credential, exclusive_service, matches_credential,
    private_path, tree_bytes, validate_production,
)

logger = logging.getLogger("truthlens.enterprise")
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,62}\Z")
ROLES = {"admin", "maintainer", "reviewer", "reader"}
BASE = "/api/v1/"
APPROVALS = re.compile(r"analyses/[^/]+/reviews\Z")
MAINTENANCE = re.compile(
    r"(datasets/[^/]+|analyses/[^/]+/(cancel|retry)|policy-presets/[^/]+/activate)\Z"
)
MAX_CONTROL_BODY = 1024**2
SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'; base-uri 'none'",
}


class MinuteLimit:
    """Counters belong only to configured principals or the single failure bucket."""

    def __init__(self, maximum):
        self.maximum = maximum
        self.start = time.monotonic()
        self.count = 0

    def take(self):
        now = time.monotonic()
        if now - self.start >= 60:
            self.start, self.count = now, 0
        if self.count >= self.maximum:
            return False
        self.count += 1
        return True


class LocalWorkspaceStorage:
    def __init__(self, root, slug):
        self.path = root / slug
        if self.path.is_symlink() or self.path.resolve() != self.path:
            raise ValueError("workspace must be a direct, non-linked child")
        self.path.mkdir(mode=0o700, parents=True, exist_ok=True)

    def used_bytes(self):
        return tree_bytes(self.path)

    def retire_dataset(self, dataset_id):
        directory = self.path / "datasets" / str(uuid.UUID(dataset_id))
        if directory.is_dir() and directory.resolve() == directory:
            shutil.rmtree(directory)


class Workspace:
    def __init__(self, slug, config, root, tokens, production):
        if not SLUG.fullmatch(slug):
            raise ValueError("invalid workspace identifier")
        self.storage = LocalWorkspaceStorage(root, slug)
        if production:
            private_path(self.storage.path, file=False)
        self.credentials = []
        self.known_actors = set()
        self.request_limits = {}
        for principal in config["principals"]:
            role = principal["role"]
            actor = principal["id"]
            if role not in ROLES or not SLUG.fullmatch(actor):
                raise ValueError("invalid workspace principal or role")
            if actor in self.known_actors:
                raise ValueError("workspace principal identifiers must be unique")
            expiry = None
            path = None
            if production:
                path = Path(principal["credential_file"])
                token, _ = credential(path)
            else:
                raw = os.environ.get(principal["token_env"], "")
                if not re.fullmatch(r"[A-Za-z0-9_-]{32,512}", raw):
                    raise ValueError("workspace requires an individually provisioned credential")
                token = raw.encode("ascii")
                if principal.get("expires_at") is not None:
                    expiry = datetime.fromisoformat(principal["expires_at"])
                    if expiry.tzinfo is None:
                        raise ValueError("credential expiry must include a timezone")
            if token in tokens:
                raise ValueError("credentials must be unique across workspaces")
            tokens.add(token)
            self.known_actors.add(actor)
            self.credentials.append((actor, role, token if path is None else None, expiry, path))
            self.request_limits[actor] = MinuteLimit(positive(config, "requests_per_minute", 600))
        if not any(role == "admin" for _, role, _, _, _ in self.credentials):
            raise ValueError("each workspace needs an administrator")
        self.retention_days = positive(config, "retention_days", 30)
        self.dataset_quota = positive(config, "max_datasets", 100)
        self.byte_quota = positive(config, "max_storage_bytes", 2 * 1024**3)
        self.upload_bytes = positive(config, "max_upload_bytes", 25 * 1024**2)
        self.job_output_bytes = positive(config, "job_output_bytes", 256 * 1024**2) if (
            production or "job_output_bytes" in config
        ) else 0
        self.scratch_bytes = positive(config, "export_scratch_bytes", 384 * 1024**2) if (
            production or "export_scratch_bytes" in config
        ) else 0
        self.audit_retention_days = positive(config, "audit_retention_days", 90)
        origins = config.get("allowed_origins", [])
        if not isinstance(origins, list) or any(
            not isinstance(value, str)
            or not value.startswith(("http://", "https://"))
            or "*" in value
            for value in origins
        ):
            raise ValueError("provide explicit workspace HTTP or HTTPS origins")
        self.allowed_origins = tuple(origins)
        self.app = create_app(
            self.storage.path,
            config={
                "streaming_enabled": True,
                "streaming_ml_enabled": config.get("streaming_ml_enabled", False),
                "durable_jobs": True,
                "workspace_storage_bytes": self.byte_quota,
                "job_output_bytes": self.job_output_bytes,
                "export_scratch_bytes": self.scratch_bytes,
                "workers_enabled": config.get("workers_enabled", True),
                "max_upload_bytes": self.upload_bytes,
                "max_records": positive(config, "max_records", 50000),
                "streaming_experimental_limits": config.get("streaming_experimental_limits", False),
                "max_active_analysis_jobs": positive(config, "max_active_analysis_jobs", 1),
                "max_queued_jobs": positive(config, "max_queued_jobs", 4),
                "allowed_origins": self.allowed_origins,
                "dataset_delete_retention_days": config.get("dataset_delete_retention_days", 0),
                "run_delete_retention_days": config.get("run_delete_retention_days", 0),
            },
        )
        self.gate = asyncio.Lock()
        self.audit = AuditJournal(self.storage.path / "workspace_audit.db")

    def initialize_audit(self):
        self.audit.initialize()

    def initialize_attribution(self):
        self.app.state.db.execute(
            """CREATE TABLE IF NOT EXISTS review_attribution (
                decision_id TEXT PRIMARY KEY REFERENCES review_decisions(id), actor TEXT NOT NULL
            )"""
        )

    def record(self, actor, action, outcome, request_id):
        self.audit.append(actor, action, outcome, request_id)

    def identity(self, authorization):
        scheme, _, raw = authorization.partition(" ")
        if scheme.lower() != "bearer" or not raw.isascii() or len(raw) > 512:
            return None
        provided = raw.encode("ascii")
        now = datetime.now(timezone.utc)
        identity = None
        for actor, role, token, expiry, path in self.credentials:
            if path is not None:
                match = matches_credential(path, provided, now)
            else:
                match = compare_digest(token, provided) and (expiry is None or now < expiry)
            if match:
                if identity is not None:
                    return False
                identity = (actor, role)
        return identity

    def recent_audit(self):
        cutoff = (datetime.now(timezone.utc) - timedelta(days=self.audit_retention_days)).isoformat()
        return self.audit.recent(cutoff)

    def permit_upload(self, length):
        count = self.app.state.db.one("SELECT COUNT(*) n FROM datasets")["n"]
        jobs = self.app.state.db.one(
            "SELECT COUNT(*) n FROM analysis_runs WHERE status IN ('QUEUED','VALIDATING','RUNNING')"
        )["n"]
        reserved = jobs * self.job_output_bytes + self.scratch_bytes + length * 2
        return (count < self.dataset_quota and self.storage.used_bytes() + reserved <= self.byte_quota
                and shutil.disk_usage(self.storage.path).free > reserved)

    def metrics(self):
        db = self.app.state.db
        runs = db.all("SELECT status,COUNT(*) AS total FROM analysis_runs GROUP BY status")
        workers = db.one(
            "SELECT COUNT(*) n FROM analysis_workers WHERE heartbeat>?", (time.time() - 30,)
        )
        expired = db.one(
            """SELECT COUNT(*) n FROM analysis_jobs j JOIN analysis_runs r ON r.id=j.run_id
            WHERE r.status IN ('VALIDATING','RUNNING') AND j.lease_until<?""",
            (time.time(),),
        )
        used = self.storage.used_bytes()
        states = {row["status"]: row["total"] for row in runs}
        alerts = []
        if not self.audit.probe():
            alerts.append("AUDIT_JOURNAL_FAILURE")
        if used >= self.byte_quota * 0.8:
            alerts.append("STORAGE_NEAR_QUOTA")
        if expired["n"]:
            alerts.append("EXPIRED_JOB_LEASE")
        if states.get("QUEUED") and not workers["n"]:
            alerts.append("QUEUE_WITHOUT_WORKER")
        return {
            "runs": states,
            "workers_recent": workers["n"],
            "expired_leases": expired["n"],
            "storage_bytes": used,
            "storage_quota_bytes": self.byte_quota,
            "alerts": alerts,
        }

    def retention(self, *, apply=False):
        cutoff = (datetime.now(timezone.utc) - timedelta(days=self.retention_days)).isoformat()
        db = self.app.state.db
        where = "created_at<? AND NOT EXISTS (SELECT 1 FROM analysis_runs r WHERE r.dataset_id=datasets.id)"
        rows = db.all(
            f"SELECT id FROM datasets WHERE {where} ORDER BY created_at,id LIMIT 100", (cutoff,)
        )
        removed = []
        if apply:
            for row in rows:
                identifier = row["id"]
                if db.execute(f"DELETE FROM datasets WHERE id=? AND {where}", (identifier, cutoff)):
                    self.storage.retire_dataset(identifier)
                    removed.append(identifier)
        return {
            "eligible": [row["id"] for row in rows],
            "removed": removed,
            "retention_days": self.retention_days,
        }


def positive(config, key, default):
    value = config.get(key, default)
    if type(value) is not int or value <= 0:
        raise ValueError(f"{key} must be a positive integer")
    return value


def permitted(role, method, path):
    if path in {"workspace/audit", "workspace/retention", "workspace/metrics"}:
        return role == "admin" and (
            method == "GET" or path == "workspace/retention" and method == "POST"
        )
    if method in {"GET", "HEAD"}:
        return True
    if method == "POST" and path == "guidelines/compare":
        return True
    if method == "POST" and APPROVALS.fullmatch(path):
        return role in {"admin", "reviewer"}
    if role not in {"admin", "maintainer"}:
        return False
    if method == "POST":
        return path in {"datasets", "analyses", "guidelines"} or (
            bool(MAINTENANCE.fullmatch(path)) and not path.startswith("datasets/")
        )
    return method == "DELETE" and bool(re.fullmatch(r"(?:datasets|analyses)/[^/]+", path))


def forbidden(status, code, message):
    headers = dict(SECURITY_HEADERS)
    if status == 401:
        headers["WWW-Authenticate"] = "Bearer"
    if status == 429:
        headers["Retry-After"] = "60"
    return JSONResponse(
        {
            "error_code": code,
            "message": message,
            "request_id": None,
            "details": None,
            "retryable": status in {429, 503},
        },
        status_code=status,
        headers=headers,
    )


class WorkspaceGateway:
    def __init__(self, app, workspaces, failures_per_minute, system_audit, production):
        self.app = app
        self.workspaces = workspaces
        self.failures = MinuteLimit(failures_per_minute)
        self.system_audit = system_audit
        self.production = production

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if self.production and scope.get("scheme") != "https":
            await forbidden(400, "HTTPS_REQUIRED", "Use HTTPS for the production service")(scope, receive, send)
            return
        headers = Headers(scope=scope)
        hosts = headers.getlist("host")
        if len(hosts) != 1 or not re.fullmatch(r"(?:127\.0\.0\.1|localhost)(?::[0-9]{1,5})?", hosts[0].lower()):
            await forbidden(400, "HOST_NOT_ALLOWED", "Use the configured loopback proxy")(
                scope, receive, send
            )
            return
        selected = scope["path"]
        if selected in {"/healthz", "/readyz"} and scope["method"] == "GET":
            healthy = True
            if selected == "/readyz":
                journals = [self.system_audit, *(w.audit for w in self.workspaces.values())]
                healthy = all([await run_in_threadpool(journal.probe) for journal in journals]) and all(
                    getattr(w.app.state, "ready", False) for w in self.workspaces.values()
                )
            await JSONResponse(
                {"status": "ok" if healthy else "unavailable"},
                status_code=200 if healthy else 503,
                headers=SECURITY_HEADERS,
            )(scope, receive, send)
            return
        if not selected.startswith(BASE):
            await forbidden(404, "NOT_FOUND", "The requested resource does not exist")(
                scope, receive, send
            )
            return
        scopes = headers.getlist("X-TruthLENS-Workspace")
        credentials = headers.getlist("Authorization")
        workspace = self.workspaces.get(scopes[0]) if len(scopes) == 1 else None
        identity = None
        if workspace and len(credentials) == 1:
            if self.production:
                # Refuse ambiguous credentials after live rotation as well as at startup.
                matches = [(item, match) for item in self.workspaces.values()
                           if (match := await run_in_threadpool(item.identity, credentials[0])) is not None]
                if len(matches) == 1 and matches[0][0] is workspace and matches[0][1]:
                    identity = matches[0][1]
            else:
                identity = workspace.identity(credentials[0])
        if not identity:
            if self.failures.take():
                response = forbidden(
                    401, "AUTHENTICATION_REQUIRED", "Sign in to the selected workspace"
                )
            else:
                response = forbidden(429, "AUTH_RATE_LIMIT", "Wait before trying to sign in again")
            if response.status_code == 401:
                try:
                    await run_in_threadpool(
                        self.system_audit.append, "anonymous", "AUTHENTICATION_REJECTED", 401, uuid.uuid4().hex
                    )
                except AuditUnavailable:
                    logger.error("security audit unavailable for failed sign-in")
                    response = forbidden(503, "AUDIT_UNAVAILABLE", "Security audit storage unavailable")
            await response(scope, receive, send)
            return
        actor, role = identity
        if not workspace.request_limits[actor].take():
            logger.warning("workspace principal request limit reached")
            await forbidden(429, "WORKSPACE_RATE_LIMIT", "Workspace request limit reached")(
                scope, receive, send
            )
            return
        method, path = scope["method"], selected.removeprefix(BASE)
        request_id = uuid.uuid4().hex
        status = 500
        started = time.perf_counter()

        mutation = method in {"POST", "DELETE", "PUT", "PATCH"}
        action = reserved_action(method, path)
        replacement = False

        def audit_action():
            route = getattr(scope.get("route"), "path", None)
            return f"{method} {route}" if route else action

        async def private_send(message):
            nonlocal status, replacement
            if replacement:
                return
            if message["type"] == "http.response.start":
                status = message["status"]
                try:
                    await run_in_threadpool(workspace.record, actor, audit_action(), status, request_id)
                except AuditUnavailable:
                    logger.error("workspace audit unavailable request_id=%s", request_id)
                    replacement = True
                    await forbidden(503, "AUDIT_UNAVAILABLE", "Security audit storage unavailable")(
                        scope, receive, send
                    )
                    return
                response_headers = MutableHeaders(scope=message)
                for name, value in SECURITY_HEADERS.items():
                    response_headers[name] = value
                response_headers["X-Request-ID"] = request_id
            await send(message)

        if mutation:
            try:
                await run_in_threadpool(workspace.record, actor, action, 0, request_id)
            except AuditUnavailable:
                logger.error("workspace audit refused state change")
                await forbidden(503, "AUDIT_UNAVAILABLE", "Security audit storage unavailable")(
                    scope, receive, send
                )
                return

        try:
            origin = headers.get("Origin")
            if (
                method not in {"GET", "HEAD", "OPTIONS"}
                and origin
                and origin not in workspace.allowed_origins
            ):
                await forbidden(
                    403, "ORIGIN_NOT_ALLOWED", "Cross-origin state changes are not permitted"
                )(scope, receive, private_send)
            elif not permitted(role, method, path):
                await forbidden(
                    403, "ACCESS_DENIED", "This role cannot perform the requested action"
                )(scope, receive, private_send)
            elif (
                method == "POST"
                and (
                    limit := body_limit(
                        headers,
                        workspace.upload_bytes + 65536 if path == "datasets" else MAX_CONTROL_BODY,
                        require_length=not (
                            path == "workspace/retention" or path.endswith(("/cancel", "/retry"))
                        ),
                    )
                )
                is not None
            ):
                await limit(scope, receive, private_send)
            elif path == "workspace/me":
                await JSONResponse({"actor": actor, "role": role})(scope, receive, private_send)
            elif path == "workspace/audit":
                events = await run_in_threadpool(workspace.recent_audit)
                await JSONResponse({"items": events})(scope, receive, private_send)
            elif path == "workspace/metrics":
                result = await run_in_threadpool(workspace.metrics)
                await JSONResponse(result)(scope, receive, private_send)
            elif path == "workspace/retention":
                async with workspace.gate:
                    result = await run_in_threadpool(workspace.retention, apply=method == "POST")
                await JSONResponse(result)(scope, receive, private_send)
            elif method == "POST" and path == "datasets":
                await self.upload(workspace, headers, scope, receive, private_send)
            elif (
                method == "POST"
                and (path == "analyses" or path.endswith("/retry"))
                and (await run_in_threadpool(workspace.storage.used_bytes) >= workspace.byte_quota)
            ):
                await forbidden(429, "WORKSPACE_QUOTA", "The workspace storage quota was reached")(
                    scope, receive, private_send
                )
            else:
                scope.setdefault("state", {})["enterprise_actor"] = actor
                scope["state"]["enterprise_role"] = role
                if method == "POST" and (path == "analyses" or path.endswith("/retry")):
                    # Serialize upload and analysis admission in the exclusive gateway.
                    async with workspace.gate:
                        await workspace.app(scope, receive, private_send)
                else:
                    await workspace.app(scope, receive, private_send)
        except AuditUnavailable:
            logger.error("workspace audit cannot be read")
            await forbidden(503, "AUDIT_UNAVAILABLE", "Security audit storage unavailable")(
                scope, receive, send
            )
        finally:
            logger.info(
                "workspace_request action=%s status=%s duration_ms=%d request_id=%s",
                audit_action(), 503 if replacement else status, (time.perf_counter() - started)*1000, request_id,
            )

    @staticmethod
    async def upload(workspace, headers, scope, receive, send):
        length = int(headers["Content-Length"])
        if workspace.gate.locked():
            await forbidden(
                429, "WORKSPACE_BUSY", "Another workspace upload or retention operation is active"
            )(scope, receive, send)
            return
        async with workspace.gate:
            if not await run_in_threadpool(workspace.permit_upload, length):
                await forbidden(429, "WORKSPACE_QUOTA", "The workspace upload quota was reached")(
                    scope, receive, send
                )
                return
            await workspace.app(scope, receive, send)


def body_limit(headers, maximum, *, require_length):
    # The HTTP transport enforces declared framing. Reject ambiguous framing
    # before multipart or JSON parsing.
    lengths = headers.getlist("Content-Length")
    if not require_length and not lengths and not headers.get("Transfer-Encoding"):
        return None
    if headers.get("Transfer-Encoding") or len(lengths) != 1:
        return forbidden(411, "BODY_LENGTH_REQUIRED", "Supply a single request size")
    length = lengths[0]
    if not length.isascii() or not length.isdecimal() or len(length) > 12:
        return forbidden(411, "BODY_LENGTH_REQUIRED", "Supply a valid request size")
    if int(length) > maximum:
        return forbidden(413, "REQUEST_TOO_LARGE", "The request exceeds the workspace limit")
    return None


def reserved_action(method, path):
    if path in {"workspace/audit", "workspace/metrics", "workspace/retention", "workspace/me"}:
        return f"{method} {path}"
    prefix = path.split("/", 1)[0]
    if prefix in {"datasets", "analyses", "guidelines", "policy-presets"}:
        return f"{method} {prefix}"
    return f"{method} unmatched"


def create_enterprise_app(root, config, *, certificate=None, key=None):
    production = config.get("mode") == "production"
    validate_production(config, root, certificate, key)
    root = Path(root).resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    tokens = set()
    workspaces = {
        slug: Workspace(slug, spec, root, tokens, production)
        for slug, spec in config["workspaces"].items()
    }
    if not workspaces:
        raise ValueError("configure at least one workspace")
    system_audit = AuditJournal(root / "security_audit.db")

    @asynccontextmanager
    async def lifespan(_app):
        async with AsyncExitStack() as stack:
            if production:
                stack.enter_context(exclusive_service(root))
            await run_in_threadpool(system_audit.initialize)
            for workspace in workspaces.values():
                await run_in_threadpool(workspace.initialize_audit)
                await stack.enter_async_context(workspace.app.router.lifespan_context(workspace.app))
                await run_in_threadpool(workspace.initialize_attribution)
            yield

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.workspaces = workspaces
    app.state.system_audit = system_audit
    app.add_middleware(
        WorkspaceGateway, workspaces=workspaces,
        failures_per_minute=positive(config, "failed_logins_per_minute", 120),
        system_audit=system_audit, production=production,
    )
    return app
