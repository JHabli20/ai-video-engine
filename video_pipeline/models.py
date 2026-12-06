from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# Job states
PENDING = "pending"          # ready, waiting for its run_after time
RUNNING = "running"          # claimed by a worker; has a lease
RETRY_WAIT = "retry_wait"    # failed, will run again at run_after (backoff)
SUCCEEDED = "succeeded"
DEAD = "dead"                # dead-letter: retries exhausted or permanent error
BLOCKED = "blocked"          # a quality gate failed; needs a human

# Run states (derived from the jobs, see JobQueue.refresh_run_state)
RUN_RUNNING = "running"
RUN_SCHEDULED = "scheduled"      # all stages done, publish jobs waiting for their slots
RUN_PUBLISHED = "published"      # every publish job succeeded
RUN_DRY_COMPLETE = "dry_complete"
RUN_BLOCKED = "blocked"
RUN_DEAD = "dead"

STAGE_PUBLISH = "publish"


@dataclass(frozen=True)
class JobSpec:
    """A request to create a job. The key makes creation idempotent."""
    key: str
    stage: str
    platform: str | None = None
    run_after: str | None = None  # ISO timestamp; None means now
    max_attempts: int = 4


@dataclass
class Job:
    key: str
    run_id: str
    stage: str
    platform: str | None
    state: str
    attempts: int
    max_attempts: int
    run_after: str
    lease_until: str | None
    last_error: str | None
    result: dict[str, Any] = field(default_factory=dict)
    created_at: str = ""
    updated_at: str = ""


@dataclass
class Run:
    run_id: str
    topic: str
    state: str
    dry_run: bool
    params: dict[str, Any]
    created_at: str
    updated_at: str


def job_key(run_id: str, stage: str, platform: str | None = None) -> str:
    return f"{run_id}:{stage}" + (f":{platform}" if platform else "")
