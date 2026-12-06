"""Command line: run, resume, status, publish-due, requeue."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .clock import SimClock, SystemClock
from .config import PipelineConfig
from .fakes import Faults
from .logs import JsonLogger
from .models import BLOCKED, DEAD, RUN_BLOCKED, RUN_DEAD
from .retry import RetryPolicy
from .wiring import build_runner


def _common() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(add_help=False)
    p.add_argument("--state-dir", default=os.environ.get("VP_STATE_DIR", ".video_pipeline"),
                   help="where the SQLite file, run folders and published.jsonl live (default .video_pipeline)")
    p.add_argument("--now", help="simulated start time (ISO 8601). Sleeping advances this clock instead of waiting")
    p.add_argument("--log-file", help="write JSON logs here instead of stderr")
    p.add_argument("--backoff-base", type=float, default=2.0, help="first retry delay in seconds (default 2)")
    return p


def build_parser() -> argparse.ArgumentParser:
    common = _common()
    parser = argparse.ArgumentParser(prog="python -m video_pipeline", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", parents=[common], help="start (or continue) a run for a topic")
    run.add_argument("--topic", required=True)
    run.add_argument("--dry-run", action="store_true", help="do every stage, schedule nothing, publish nothing")
    run.add_argument("--platforms", help="comma separated subset of calendar platforms")
    run.add_argument("--no-wait", action="store_true", help="do not sleep through retry backoff")
    run.add_argument("--fault", action="append", default=[], metavar="SPEC",
                     help="demo fault injection: fail:STAGE:N perm:STAGE crash:STAGE loud banned nobrand short black:N freeze:N")

    res = sub.add_parser("resume", parents=[common], help="continue every unfinished run")
    res.add_argument("--force-recover", action="store_true",
                     help="treat jobs stuck in running as crashed now, without waiting for their lease")

    st = sub.add_parser("status", parents=[common], help="show runs and jobs")
    st.add_argument("--run-id")
    st.add_argument("--json", action="store_true")

    pub = sub.add_parser("publish-due", parents=[common], help="post every job whose slot has arrived")
    pub.add_argument("--dry-run", action="store_true", help="list what would be posted, change nothing")

    rq = sub.add_parser("requeue", parents=[common], help="give a dead or blocked job a fresh start")
    rq.add_argument("job_key")
    return parser


def _make(args, faults: Faults | None = None):
    clock = SimClock(args.now) if args.now else SystemClock()
    stream = open(args.log_file, "a") if args.log_file else sys.stderr
    logger = JsonLogger(clock, stream)
    config = PipelineConfig(retry=RetryPolicy(base_delay_s=args.backoff_base))
    state_dir = Path(args.state_dir)
    runner, publisher = build_runner(state_dir, clock, logger, config, faults)
    return runner


def render_run(runner, run_id: str, out=sys.stdout) -> None:
    run = runner.queue.get_run(run_id)
    print(f"run {run.run_id}  state={run.state}  dry_run={str(run.dry_run).lower()}  topic={run.topic!r}", file=out)
    for job in runner.queue.list_jobs(run_id=run_id):
        extra = f"  at={job.run_after}" if job.stage == "publish" else ""
        err = f"  error={job.last_error}" if job.last_error and job.state != "succeeded" else ""
        who = f"/{job.platform}" if job.platform else ""
        print(f"  {job.stage + who:<18} {job.state:<10} attempts={job.attempts}/{job.max_attempts}{extra}{err}", file=out)
    schedule = runner.queue.artifacts(run_id).get("schedule")
    if schedule and run.dry_run:
        for item in schedule:
            print(f"  planned (dry run)  {item['platform']:<8} {item['at']}", file=out)


def _exit_code(state: str) -> int:
    return {RUN_BLOCKED: 2, RUN_DEAD: 3}.get(state, 0)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "run":
        marker = Path(args.state_dir) / ".crash-marker"
        runner = _make(args, Faults.parse(args.fault, marker))
        platforms = args.platforms.split(",") if args.platforms else None
        run, created = runner.start_run(args.topic, args.dry_run, platforms)
        runner.drive(run.run_id, wait=not args.no_wait)
        render_run(runner, run.run_id)
        return _exit_code(runner.queue.get_run(run.run_id).state)
    runner = _make(args)
    if args.command == "resume":
        if args.force_recover:
            runner.queue.db.execute("UPDATE jobs SET lease_until='1970-01-01T00:00:00+00:00' WHERE state='running'")
        runner.drive(None, wait=True)
        for run in runner.queue.list_runs():
            render_run(runner, run.run_id)
        return 0
    if args.command == "status":
        runs = [runner.queue.get_run(args.run_id)] if args.run_id else runner.queue.list_runs()
        if args.json:
            print(json.dumps([{"run": r.__dict__, "jobs": [j.__dict__ for j in runner.queue.list_jobs(run_id=r.run_id)]}
                              for r in runs], indent=2, default=str))
            return 0
        if not runs:
            print("no runs")
        for r in runs:
            render_run(runner, r.run_id)
        dead = [j for j in runner.queue.list_jobs() if j.state in (DEAD, BLOCKED)]
        if dead:
            print("needs attention:")
            for j in dead:
                print(f"  {j.state:<8} {j.key}  {j.last_error}")
        return 0
    if args.command == "publish-due":
        jobs = runner.publish_due(dry_run=args.dry_run)
        verb = "would publish" if args.dry_run else "processed"
        print(f"{verb} {len(jobs)} job(s)")
        for j in jobs:
            print(f"  {j.key}  {j.state}")
        return 0
    if args.command == "requeue":
        job = runner.queue.requeue(args.job_key)
        print(f"{job.key} is {job.state} again")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
