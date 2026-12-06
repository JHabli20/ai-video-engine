"""Persistent job queue on SQLite (standard library only).

Guarantees:
* A job key is the primary key, so enqueueing the same key twice never creates a
  second job (INSERT OR IGNORE, then read back the existing row).
* Claiming is a single IMMEDIATE transaction, so two workers never take one job.
* Completing a job and creating its follow-up jobs happen in one transaction, so a
  crash never leaves a finished stage without its successor.
* A claimed job holds a lease. If the worker dies, the job stays `running` until
  the lease expires, then `recover_stale` puts it back to `pending`.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterable, Iterator

from .clock import fmt_ts, parse_ts
from .models import (BLOCKED, DEAD, PENDING, RETRY_WAIT, RUN_BLOCKED, RUN_DEAD, RUN_DRY_COMPLETE,
                     RUN_PUBLISHED, RUN_RUNNING, RUN_SCHEDULED, RUNNING, STAGE_PUBLISH, SUCCEEDED,
                     Job, JobSpec, Run)

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    topic TEXT NOT NULL,
    state TEXT NOT NULL,
    dry_run INTEGER NOT NULL,
    params TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
    job_key TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    stage TEXT NOT NULL,
    platform TEXT,
    state TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL,
    run_after TEXT NOT NULL,
    lease_until TEXT,
    last_error TEXT,
    result TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS jobs_ready ON jobs(state, run_after);
CREATE INDEX IF NOT EXISTS jobs_run ON jobs(run_id);
"""


def _job(row: sqlite3.Row) -> Job:
    return Job(key=row["job_key"], run_id=row["run_id"], stage=row["stage"], platform=row["platform"],
               state=row["state"], attempts=row["attempts"], max_attempts=row["max_attempts"],
               run_after=row["run_after"], lease_until=row["lease_until"], last_error=row["last_error"],
               result=json.loads(row["result"]), created_at=row["created_at"], updated_at=row["updated_at"])


def _run(row: sqlite3.Row) -> Run:
    return Run(run_id=row["run_id"], topic=row["topic"], state=row["state"], dry_run=bool(row["dry_run"]),
               params=json.loads(row["params"]), created_at=row["created_at"], updated_at=row["updated_at"])


class JobQueue:
    def __init__(self, path: str | Path, clock):
        self.clock = clock
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL" if self.path != ":memory:" else "PRAGMA journal_mode=MEMORY")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield self.db
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        else:
            self.db.execute("COMMIT")

    def _now(self) -> str:
        return fmt_ts(self.clock.now())

    # ------------------------------------------------------------ runs

    def create_run(self, run_id: str, topic: str, dry_run: bool, params: dict[str, Any]) -> tuple[Run, bool]:
        now = self._now()
        with self._tx() as db:
            cur = db.execute(
                "INSERT OR IGNORE INTO runs(run_id, topic, state, dry_run, params, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (run_id, topic, RUN_RUNNING, int(dry_run), json.dumps(params, sort_keys=True), now, now))
            created = cur.rowcount == 1
        return self.get_run(run_id), created

    def get_run(self, run_id: str) -> Run:
        row = self.db.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
        if row is None:
            raise KeyError(run_id)
        return _run(row)

    def list_runs(self) -> list[Run]:
        return [_run(r) for r in self.db.execute("SELECT * FROM runs ORDER BY created_at, run_id")]

    def refresh_run_state(self, run_id: str) -> str:
        """Derive the run state from its jobs and store it."""
        run = self.get_run(run_id)
        jobs = self.list_jobs(run_id=run_id)
        by_stage = {j.stage: j for j in jobs if j.stage != STAGE_PUBLISH}
        publish = [j for j in jobs if j.stage == STAGE_PUBLISH]
        if any(j.state == DEAD for j in jobs):
            state = RUN_DEAD
        elif any(j.state == BLOCKED for j in jobs):
            state = RUN_BLOCKED
        elif publish and all(j.state == SUCCEEDED for j in publish):
            state = RUN_PUBLISHED
        elif "schedule" in by_stage and by_stage["schedule"].state == SUCCEEDED:
            state = RUN_DRY_COMPLETE if run.dry_run else RUN_SCHEDULED
        else:
            state = RUN_RUNNING
        if state != run.state:
            self.db.execute("UPDATE runs SET state=?, updated_at=? WHERE run_id=?", (state, self._now(), run_id))
        return state

    # ------------------------------------------------------------ jobs

    def enqueue(self, run_id: str, spec: JobSpec) -> tuple[Job, bool]:
        """Create the job unless one with this key exists. Returns (job, created)."""
        now = self._now()
        with self._tx() as db:
            cur = db.execute(
                "INSERT OR IGNORE INTO jobs(job_key, run_id, stage, platform, state, attempts, max_attempts, "
                "run_after, created_at, updated_at) VALUES (?,?,?,?,?,0,?,?,?,?)",
                (spec.key, run_id, spec.stage, spec.platform, PENDING, spec.max_attempts,
                 spec.run_after or now, now, now))
            created = cur.rowcount == 1
        return self.get_job(spec.key), created

    def get_job(self, key: str) -> Job:
        row = self.db.execute("SELECT * FROM jobs WHERE job_key=?", (key,)).fetchone()
        if row is None:
            raise KeyError(key)
        return _job(row)

    def list_jobs(self, run_id: str | None = None, state: str | None = None, stage: str | None = None) -> list[Job]:
        sql, args = "SELECT * FROM jobs WHERE 1=1", []
        for col, val in (("run_id", run_id), ("state", state), ("stage", stage)):
            if val is not None:
                sql += f" AND {col}=?"
                args.append(val)
        return [_job(r) for r in self.db.execute(sql + " ORDER BY created_at, rowid", args)]

    def claim_next(self, lease_s: float, run_id: str | None = None, stages: Iterable[str] | None = None,
                   platform_ok=None) -> Job | None:
        """Atomically take the oldest ready job. `stages` limits which stages may be taken."""
        now = self.clock.now()
        sql = "SELECT * FROM jobs WHERE state IN (?,?) AND run_after<=?"
        args: list[Any] = [PENDING, RETRY_WAIT, fmt_ts(now)]
        if run_id:
            sql += " AND run_id=?"
            args.append(run_id)
        if stages is not None:
            stages = list(stages)
            sql += " AND stage IN (%s)" % ",".join("?" * len(stages))
            args += stages
        sql += " ORDER BY run_after, rowid"
        with self._tx() as db:
            for row in db.execute(sql, args).fetchall():
                if platform_ok is not None and not platform_ok(_job(row)):
                    continue
                lease = fmt_ts(now + timedelta(seconds=lease_s))
                db.execute("UPDATE jobs SET state=?, attempts=attempts+1, lease_until=?, updated_at=? WHERE job_key=?",
                           (RUNNING, lease, fmt_ts(now), row["job_key"]))
                return self.get_job(row["job_key"])
        return None

    def complete(self, key: str, result: dict[str, Any], spawn: Iterable[JobSpec] = ()) -> None:
        """Mark succeeded and create follow-up jobs in one transaction."""
        now = self._now()
        job = self.get_job(key)
        with self._tx() as db:
            db.execute("UPDATE jobs SET state=?, result=?, last_error=NULL, lease_until=NULL, updated_at=? "
                       "WHERE job_key=?", (SUCCEEDED, json.dumps(result, sort_keys=True), now, key))
            for spec in spawn:
                db.execute(
                    "INSERT OR IGNORE INTO jobs(job_key, run_id, stage, platform, state, attempts, max_attempts, "
                    "run_after, created_at, updated_at) VALUES (?,?,?,?,?,0,?,?,?,?)",
                    (spec.key, job.run_id, spec.stage, spec.platform, PENDING, spec.max_attempts,
                     spec.run_after or now, now, now))
        self.refresh_run_state(job.run_id)

    def fail(self, key: str, error: str, retry_at: datetime | None) -> Job:
        """Record a failure. retry_at None sends the job to the dead-letter state."""
        now = self._now()
        state = DEAD if retry_at is None else RETRY_WAIT
        run_after = self.get_job(key).run_after if retry_at is None else fmt_ts(retry_at)
        self.db.execute("UPDATE jobs SET state=?, last_error=?, run_after=?, lease_until=NULL, updated_at=? "
                        "WHERE job_key=?", (state, error, run_after, now, key))
        job = self.get_job(key)
        self.refresh_run_state(job.run_id)
        return job

    def block(self, key: str, error: str, details: dict[str, Any]) -> Job:
        now = self._now()
        self.db.execute("UPDATE jobs SET state=?, last_error=?, result=?, lease_until=NULL, updated_at=? "
                        "WHERE job_key=?", (BLOCKED, error, json.dumps(details, sort_keys=True), now, key))
        job = self.get_job(key)
        self.refresh_run_state(job.run_id)
        return job

    def recover_stale(self) -> list[Job]:
        """Put `running` jobs whose lease expired back to `pending`. Attempts are kept, so a
        job that keeps killing its worker runs out of attempts and goes to dead-letter
        instead of crash-looping forever."""
        now = self._now()
        recovered = []
        with self._tx() as db:
            rows = db.execute("SELECT * FROM jobs WHERE state=? AND lease_until<=?", (RUNNING, now)).fetchall()
            for row in rows:
                exhausted = row["attempts"] >= row["max_attempts"]
                db.execute("UPDATE jobs SET state=?, lease_until=NULL, last_error=?, updated_at=? WHERE job_key=?",
                           (DEAD if exhausted else PENDING,
                            "lease expired (worker died mid-run)" + ("; attempts exhausted" if exhausted else ""),
                            now, row["job_key"]))
                recovered.append(row["job_key"])
        jobs = [self.get_job(k) for k in recovered]
        for run_id in {j.run_id for j in jobs}:
            self.refresh_run_state(run_id)
        return jobs

    def requeue(self, key: str) -> Job:
        """Operator action: give a dead or blocked job a fresh start."""
        job = self.get_job(key)
        if job.state not in (DEAD, BLOCKED):
            raise ValueError(f"job is {job.state}, only dead or blocked jobs can be requeued")
        self.db.execute("UPDATE jobs SET state=?, attempts=0, run_after=?, last_error=NULL, updated_at=? "
                        "WHERE job_key=?", (PENDING, self._now(), self._now(), key))
        self.refresh_run_state(job.run_id)
        return self.get_job(key)

    def next_wakeup(self, run_id: str | None, stages: Iterable[str]) -> datetime | None:
        """Earliest time a waiting job of these stages becomes ready (running jobs count at lease end)."""
        stages = list(stages)
        sql = "SELECT MIN(CASE WHEN state=? THEN lease_until ELSE run_after END) AS t FROM jobs " \
              "WHERE state IN (?,?,?) AND stage IN (%s)" % ",".join("?" * len(stages))
        args: list[Any] = [RUNNING, PENDING, RETRY_WAIT, RUNNING, *stages]
        if run_id:
            sql += " AND run_id=?"
            args.append(run_id)
        row = self.db.execute(sql, args).fetchone()
        return parse_ts(row["t"]) if row and row["t"] else None

    # ------------------------------------------------------------ reads

    def artifacts(self, run_id: str) -> dict[str, Any]:
        """Merge the artifacts of every succeeded pipeline job of the run, in stage order."""
        merged: dict[str, Any] = {}
        for job in self.list_jobs(run_id=run_id, state=SUCCEEDED):
            if job.stage != STAGE_PUBLISH:
                merged.update(job.result.get("artifacts", {}))
        return merged

    def taken_slots(self, platform: str) -> list[datetime]:
        """Publish times already claimed on a platform by live (not dead) jobs."""
        rows = self.db.execute("SELECT run_after FROM jobs WHERE stage=? AND platform=? AND state!=?",
                               (STAGE_PUBLISH, platform, DEAD)).fetchall()
        return [parse_ts(r["run_after"]) for r in rows]
