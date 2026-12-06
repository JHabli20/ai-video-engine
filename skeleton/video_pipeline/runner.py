"""The runner: executes jobs from the queue and owns retries, backoff, timeouts,
resume, dead-lettering and the publish rules. Stages never see any of that."""
from __future__ import annotations

import hashlib
import re
import threading
from datetime import timedelta
from pathlib import Path
from typing import Any, Callable

from .clock import fmt_ts
from .config import PIPELINE_STAGES, PipelineConfig
from .errors import GateFailure, PermanentError, StageTimeout, TransientError
from .logs import JsonLogger
from .models import RUN_SCHEDULED, STAGE_PUBLISH, Job, JobSpec, Run, job_key
from .queue import JobQueue
from .stages.base import Stage, StageContext


def call_with_timeout(fn: Callable[[], Any], timeout_s: float, cancel: threading.Event) -> Any:
    """Run fn in a worker thread and give up waiting after timeout_s.

    Python cannot kill a thread. On timeout the cancel event is set so a cooperative
    stage can stop, and the runner moves on (retry or dead-letter). A stage that
    ignores the event keeps running in the background until it returns, which is
    why stages must be safe to run twice. A real service adapter should also set
    its own network timeout so the thread ends on its own.
    """
    box: dict[str, Any] = {}

    def target() -> None:
        try:
            box["value"] = fn()
        except BaseException as exc:  # noqa: BLE001 - re-raised below in the caller's thread
            box["exc"] = exc

    worker = threading.Thread(target=target, daemon=True)
    worker.start()
    worker.join(timeout_s)
    if worker.is_alive():
        cancel.set()
        raise StageTimeout(f"stage exceeded {timeout_s:g}s")
    if "exc" in box:
        raise box["exc"]
    return box["value"]


def make_run_id(topic: str, day: str, dry_run: bool) -> str:
    norm = " ".join(topic.lower().split())
    digest = hashlib.sha256(f"{norm}|{day}|{'dry' if dry_run else 'live'}".encode()).hexdigest()[:8]
    slug = re.sub(r"[^a-z0-9]+", "-", norm).strip("-")[:24].strip("-") or "topic"
    return f"{day}-{slug}-{digest}"


class Runner:
    def __init__(self, queue: JobQueue, stages: dict[str, Stage], config: PipelineConfig, logger: JsonLogger,
                 clock, state_dir: Path, order: tuple[str, ...] = PIPELINE_STAGES):
        missing = [s for s in (*order, STAGE_PUBLISH) if s not in stages]
        if missing:
            raise ValueError(f"no stage registered for: {', '.join(missing)}")
        self.queue, self.stages, self.config, self.log = queue, stages, config, logger
        self.clock, self.state_dir, self.order = clock, Path(state_dir), order

    # ------------------------------------------------------------ runs

    def workdir(self, run_id: str) -> Path:
        path = self.state_dir / "runs" / run_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def start_run(self, topic: str, dry_run: bool = False, platforms: list[str] | None = None) -> tuple[Run, bool]:
        """Create the run and its first job. Calling it again with the same topic on the
        same day (and mode) returns the existing run and creates nothing new."""
        day = self.clock.now().date().isoformat()
        run_id = make_run_id(topic, day, dry_run)
        params = {"platforms": platforms} if platforms else {}
        run, created = self.queue.create_run(run_id, topic, dry_run, params)
        _, job_created = self.queue.enqueue(run_id, JobSpec(job_key(run_id, self.order[0]), self.order[0],
                                                            max_attempts=self.config.retry.max_attempts))
        self.log.emit("run_started" if created else "run_exists", run_id=run_id, topic=topic, dry_run=dry_run,
                      first_job_created=job_created)
        return run, created

    def drive(self, run_id: str | None = None, wait: bool = True) -> int:
        """Run pipeline jobs until none are ready. With wait=True, sleep through backoff
        delays and lease expiry; with wait=False, stop and leave the job queued.
        Returns how many job executions happened."""
        executed = 0
        while True:
            for job in self.queue.recover_stale():
                self.log.warn("job_recovered", run_id=job.run_id, job=job.key, stage=job.stage, attempts=job.attempts)
            job = self.queue.claim_next(self._lease(), run_id, stages=self.order)
            if job:
                self._execute(job)
                executed += 1
                continue
            wake = self.queue.next_wakeup(run_id, self.order)
            if wake is None or not wait:
                return executed
            delay = max(0.0, (wake - self.clock.now()).total_seconds())
            self.log.emit("waiting", seconds=delay, until=fmt_ts(wake))
            self.clock.sleep(delay)

    def _lease(self) -> float:
        longest = max([self.config.timeout_for(s) for s in self.stages] or [self.config.stage_timeout_s])
        return longest + self.config.lease_grace_s

    # ------------------------------------------------------------ one job

    def _context(self, job: Job, run: Run, cancel: threading.Event) -> StageContext:
        return StageContext(
            run_id=run.run_id, job_key=job.key, topic=run.topic, dry_run=run.dry_run, attempt=job.attempts,
            workdir=self.workdir(run.run_id), artifacts=self.queue.artifacts(run.run_id), config=self.config,
            logger=self.log.bind(run_id=run.run_id, stage=job.stage, job=job.key, attempt=job.attempts),
            now=self.clock.now(), cancel=cancel, platform=job.platform, params=run.params,
            taken_slots=self.queue.taken_slots)

    def _execute(self, job: Job) -> None:
        run = self.queue.get_run(job.run_id)
        stage = self.stages[job.stage]
        cancel = threading.Event()
        ctx = self._context(job, run, cancel)
        log = ctx.logger
        log.emit("stage_start", dry_run=run.dry_run)
        try:
            result = call_with_timeout(lambda: stage.run(ctx), self.config.timeout_for(job.stage), cancel)
        except GateFailure as exc:
            self.queue.block(job.key, str(exc), exc.details)
            log.error("stage_blocked", reason=str(exc))
            return
        except PermanentError as exc:
            self.queue.fail(job.key, f"{type(exc).__name__}: {exc}", None)
            log.error("stage_dead", reason=str(exc), attempts=job.attempts)
            return
        except Exception as exc:  # TransientError, StageTimeout and unexpected errors are retried
            self._retry_or_dead(job, exc, log)
            return
        spawn = list(result.spawn)
        if job.stage in self.order and job.stage != self.order[-1]:
            nxt = self.order[self.order.index(job.stage) + 1]
            spawn.insert(0, JobSpec(job_key(job.run_id, nxt), nxt, max_attempts=self.config.retry.max_attempts))
        self.queue.complete(job.key, {"artifacts": result.artifacts}, spawn)
        log.emit("stage_done", artifacts=sorted(result.artifacts), spawned=[s.key for s in spawn])

    def _retry_or_dead(self, job: Job, exc: Exception, log: JsonLogger) -> None:
        reason = f"{type(exc).__name__}: {exc}"
        if job.attempts >= job.max_attempts:
            self.queue.fail(job.key, reason, None)
            log.error("stage_dead", reason=reason, attempts=job.attempts)
            return
        delay = self.config.retry.delay_after(job.attempts)
        retry_at = self.clock.now() + timedelta(seconds=delay)
        self.queue.fail(job.key, reason, retry_at)
        log.warn("stage_retry", reason=reason, retry_in_s=delay, retry_at=fmt_ts(retry_at))

    # ------------------------------------------------------------ publish

    def _publishable(self, job: Job) -> bool:
        run = self.queue.get_run(job.run_id)
        if run.state != RUN_SCHEDULED:
            self.log.warn("publish_refused", run_id=run.run_id, job=job.key, run_state=run.state)
            return False
        if self.config.calendar.in_quiet_hours(job.platform or "", self.clock.now()):
            self.log.emit("publish_deferred", run_id=run.run_id, job=job.key, platform=job.platform,
                          reason="quiet_hours")
            return False
        return True

    def due_publish_jobs(self) -> list[Job]:
        now = fmt_ts(self.clock.now())
        return [j for j in self.queue.list_jobs(stage=STAGE_PUBLISH)
                if j.state in ("pending", "retry_wait") and j.run_after <= now]

    def publish_due(self, dry_run: bool = False) -> list[Job]:
        """The daily publish job. Posts every job whose slot has arrived, unless the run
        is not in the scheduled state or the platform is in quiet hours. A failed post is
        retried with backoff on a later call. Returns the jobs it executed (or would)."""
        if dry_run:
            ready = [j for j in self.due_publish_jobs() if self._publishable(j)]
            for j in ready:
                self.log.emit("would_publish", run_id=j.run_id, job=j.key, platform=j.platform)
            return ready
        done: list[Job] = []
        while True:
            job = self.queue.claim_next(self._lease(), None, stages=[STAGE_PUBLISH],
                                        platform_ok=self._publishable)
            if job is None:
                return done
            self._execute(job)
            done.append(self.queue.get_job(job.key))
