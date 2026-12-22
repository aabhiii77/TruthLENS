"""Database-owned single-host work queue with leased attempts and commit fencing."""

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from threading import Event, Thread
import time
import uuid

ACTIVE = "('QUEUED','VALIDATING','RUNNING')"


class LeaseLost(RuntimeError):
    pass


class QueueFull(ValueError):
    pass


@dataclass(frozen=True)
class Lease:
    run_id: str
    token: str
    worker_id: str
    fingerprint: str
    checkpoint: dict | None


class JobQueue:
    def __init__(self, db, *, duration, concurrency, maximum, attempts=3, admit=None):
        self.db = db
        self.duration = duration
        self.concurrency = concurrency
        self.maximum = maximum
        self.attempts = attempts
        self.admit = admit

    def append(self, sql, values, run_id, fingerprint):
        with self.write() as conn:
            current = conn.execute(
                f"SELECT COUNT(*) FROM analysis_runs WHERE status IN {ACTIVE}"
            ).fetchone()[0]
            if current >= self.maximum:
                raise QueueFull()
            if self.admit is not None:
                self.admit(current)
            conn.execute(sql, values)
            conn.execute(
                "INSERT INTO analysis_jobs(run_id,fingerprint) VALUES(?,?)",
                (
                    run_id,
                    fingerprint,
                ),
            )

    @contextmanager
    def write(self):
        with self.db.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            yield conn

    def register(self, worker_id):
        with self.write() as conn:
            now = time.time()
            conn.execute("DELETE FROM analysis_workers WHERE heartbeat<?", (now - 86400,))
            conn.execute(
                "INSERT INTO analysis_workers VALUES(?,?,?)", (worker_id, os.getpid(), now)
            )

    def claim(self, worker_id):
        token = uuid.uuid4().hex
        with self.write() as conn:
            now = time.time()
            current = conn.execute(
                f"""SELECT COUNT(*) FROM analysis_jobs j JOIN analysis_runs a ON a.id=j.run_id
                WHERE a.status IN {ACTIVE} AND lease_until>?""",
                (now,),
            ).fetchone()[0]
            if current >= self.concurrency:
                return None
            conn.execute(
                f"""UPDATE analysis_runs SET status='FAILED', completed_at=?, error_json=?
                WHERE status IN {ACTIVE} AND id IN (
                    SELECT run_id FROM analysis_jobs WHERE attempts>=? AND lease_until<=?)""",
                (
                    datetime.now(timezone.utc).isoformat(),
                    json.dumps(
                        {
                            "error_code": "ATTEMPTS_EXHAUSTED",
                            "message": "The worker recovery limit was reached",
                        }
                    ),
                    self.attempts,
                    now,
                ),
            )
            row = conn.execute(
                f"""SELECT j.* FROM analysis_jobs j JOIN analysis_runs a ON a.id=j.run_id
                WHERE a.status IN {ACTIVE} AND (lease_until IS NULL OR lease_until<=?)
                  AND attempts<? ORDER BY a.created_at,a.id LIMIT 1""",
                (now, self.attempts),
            ).fetchone()
            if row is None:
                return None
            conn.execute(
                """UPDATE analysis_jobs SET owner=?, token=?, lease_until=?, attempts=attempts+1
                WHERE run_id=?""",
                (worker_id, token, now + self.duration, row["run_id"]),
            )
        return Lease(
            row["run_id"],
            token,
            worker_id,
            row["fingerprint"],
            json.loads(row["checkpoint"]) if row["checkpoint"] else None,
        )

    def check(self, conn, lease):
        valid = conn.execute(
            f"""SELECT 1 FROM analysis_jobs j JOIN analysis_runs a ON a.id=j.run_id
            WHERE j.run_id=? AND j.token=? AND j.owner=? AND j.lease_until>? AND a.status IN {ACTIVE}""",
            (lease.run_id, lease.token, lease.worker_id, time.time()),
        ).fetchone()
        if not valid:
            raise LeaseLost()

    @contextmanager
    def fence(self, lease):
        with self.write() as conn:
            self.check(conn, lease)
            yield conn

    def heartbeat(self, worker_id, leases):
        with self.write() as conn:
            now = time.time()
            conn.execute("UPDATE analysis_workers SET heartbeat=? WHERE id=?", (now, worker_id))
            conn.executemany(
                f"""UPDATE analysis_jobs SET lease_until=? WHERE run_id=? AND token=?
                AND owner=? AND lease_until>? AND run_id IN (
                    SELECT id FROM analysis_runs WHERE status IN {ACTIVE})""",
                (
                    (now + self.duration, lease.run_id, lease.token, worker_id, now)
                    for lease in leases
                ),
            )

    def checkpoint(self, lease, state):
        with self.fence(lease) as conn:
            conn.execute(
                "UPDATE analysis_jobs SET checkpoint=? WHERE run_id=?",
                (
                    json.dumps(state | {"token": lease.token}, sort_keys=True),
                    lease.run_id,
                ),
            )

    def cancel(self, run_id, completed_at):
        with self.write() as conn:
            return (
                conn.execute(
                    f"""UPDATE analysis_runs SET status='CANCELLED',completed_at=?
                WHERE id=? AND status IN {ACTIVE} AND id IN (SELECT run_id FROM analysis_jobs)""",
                    (completed_at, run_id),
                ).rowcount
                == 1
            )


def start_dispatcher(queue, executor, work, reconcile, on_error):
    stop = Event()
    worker_id = uuid.uuid4().hex
    queue.register(worker_id)

    def dispatch():
        live = {}
        last_cleanup = 0.0
        interval = min(0.25, queue.duration / 6)
        while True:
            try:
                live = {
                    lease.token: (lease, future)
                    for lease, future in live.values()
                    if not future.done()
                }
                if not stop.is_set():
                    queue.heartbeat(worker_id, (lease for lease, _ in live.values()))
                    while len(live) < queue.concurrency and (lease := queue.claim(worker_id)):
                        live[lease.token] = (lease, executor.submit(work, lease.run_id, lease))
                    if time.monotonic() - last_cleanup >= 5:
                        reconcile()
                        last_cleanup = time.monotonic()
                if stop.is_set():
                    # Fence this worker's active attempts at their next progress
                    # update. A replacement claims their durable checkpoints.
                    queue.db.execute(
                        "UPDATE analysis_jobs SET lease_until=0 WHERE owner=?", (worker_id,)
                    )
                    break
            except Exception as exc:
                on_error(exc)
            time.sleep(interval)
        queue.db.execute("DELETE FROM analysis_workers WHERE id=?", (worker_id,))

    thread = Thread(target=dispatch, name="truthlens-job-dispatch", daemon=True)
    thread.start()
    return stop, thread
