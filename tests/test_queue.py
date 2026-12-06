import pytest

from video_pipeline.clock import SimClock
from video_pipeline.models import DEAD, PENDING, RETRY_WAIT, RUNNING, SUCCEEDED, JobSpec
from video_pipeline.queue import JobQueue
from video_pipeline.retry import RetryPolicy

T0 = "2026-12-07T08:00:00+00:00"


@pytest.fixture
def q(tmp_path):
    clock = SimClock(T0)
    queue = JobQueue(tmp_path / "q.db", clock)
    queue.create_run("r1", "topic", False, {})
    return queue


def test_backoff_doubles_and_caps():
    p = RetryPolicy(max_attempts=6, base_delay_s=2, max_delay_s=10)
    assert [p.delay_after(n) for n in range(1, 6)] == [2, 4, 8, 10, 10]


def test_enqueue_same_key_creates_one_job(q):
    _, first = q.enqueue("r1", JobSpec("k1", "research"))
    _, second = q.enqueue("r1", JobSpec("k1", "research"))
    assert (first, second) == (True, False)
    assert len(q.list_jobs()) == 1


def test_create_run_is_idempotent(q):
    _, created = q.create_run("r1", "topic", False, {})
    assert created is False and len(q.list_runs()) == 1


def test_claim_respects_run_after(q):
    q.enqueue("r1", JobSpec("later", "research", run_after="2026-12-07T09:00:00+00:00"))
    assert q.claim_next(60) is None
    q.clock.advance(hours=1)
    assert q.claim_next(60).key == "later"


def test_claim_marks_running_counts_attempt_and_is_exclusive(q):
    q.enqueue("r1", JobSpec("k1", "research"))
    job = q.claim_next(60)
    assert (job.state, job.attempts) == (RUNNING, 1)
    assert q.claim_next(60) is None  # nobody else can take it


def test_recover_stale_only_after_lease_expires(q):
    q.enqueue("r1", JobSpec("k1", "research"))
    q.claim_next(60)
    assert q.recover_stale() == []
    q.clock.advance(seconds=61)
    recovered = q.recover_stale()
    assert [j.key for j in recovered] == ["k1"]
    assert q.get_job("k1").state == PENDING and q.get_job("k1").attempts == 1


def test_complete_spawns_followups_atomically_and_idempotently(q):
    q.enqueue("r1", JobSpec("a", "research"))
    q.claim_next(60)
    q.complete("a", {"artifacts": {"x": 1}}, [JobSpec("b", "script"), JobSpec("b", "script")])
    assert q.get_job("a").state == SUCCEEDED
    assert [j.key for j in q.list_jobs()] == ["a", "b"]
    assert q.artifacts("r1") == {"x": 1}


def test_fail_with_retry_time_waits_then_dead_without(q):
    q.enqueue("r1", JobSpec("k1", "research"))
    q.claim_next(60)
    q.fail("k1", "boom", q.clock.now().replace(minute=5))
    assert q.get_job("k1").state == RETRY_WAIT
    q.clock.advance(minutes=6)
    q.claim_next(60)
    q.fail("k1", "boom again", None)
    assert q.get_job("k1").state == DEAD
    assert q.get_run("r1").state == "dead"


def test_requeue_resets_a_dead_job(q):
    q.enqueue("r1", JobSpec("k1", "research"))
    q.claim_next(60)
    q.fail("k1", "boom", None)
    job = q.requeue("k1")
    assert (job.state, job.attempts, job.last_error) == (PENDING, 0, None)
    with pytest.raises(ValueError):
        q.requeue("k1")  # pending jobs cannot be requeued


def test_state_survives_reopening_the_database(tmp_path):
    clock = SimClock(T0)
    q1 = JobQueue(tmp_path / "q.db", clock)
    q1.create_run("r1", "t", False, {})
    q1.enqueue("r1", JobSpec("k1", "research"))
    q1.close()
    q2 = JobQueue(tmp_path / "q.db", clock)
    assert q2.get_job("k1").state == PENDING
