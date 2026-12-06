import json
import wave
from datetime import timedelta

import pytest

from conftest import Env
from video_pipeline.calendar import PlatformRule, PostingCalendar, QuietHours
from video_pipeline.config import PipelineConfig
from video_pipeline.errors import SimulatedCrash
from video_pipeline.fakes import Faults
from video_pipeline.media import write_sine_wav
from video_pipeline.models import JobSpec, job_key
from video_pipeline.retry import RetryPolicy
from video_pipeline.runner import Runner
from video_pipeline.stages import Stage, StageResult, VoiceStage

TOPIC = "morning routines"


def run_live(env, topic=TOPIC, **kw):
    run, _ = env.runner.start_run(topic, **kw)
    env.runner.drive(run.run_id)
    return run.run_id


def states(env, run_id):
    return {j.key.split(":", 1)[1]: j.state for j in env.queue.list_jobs(run_id=run_id)}


# ------------------------------------------------------------ happy path and idempotency

def test_happy_path_reaches_scheduled_with_one_publish_job_per_platform(env):
    rid = run_live(env)
    assert env.queue.get_run(rid).state == "scheduled"
    s = states(env, rid)
    assert [s[k] for k in ("research", "script", "voice", "render", "gates", "schedule")] == ["succeeded"] * 6
    assert sorted(k for k in s if k.startswith("publish")) == ["publish:long_c", "publish:short_a", "publish:short_b"]


def test_artifacts_are_written_for_each_stage(env):
    rid = run_live(env)
    wd = env.state_dir / "runs" / rid
    for name in ("research.json", "script.json", "voice.wav", "storyboard.txt", "frames.json", "gate_report.json"):
        assert (wd / name).exists(), name


def test_same_topic_same_day_is_the_same_run_and_never_duplicates_jobs(env):
    rid = run_live(env)
    before = len(env.queue.list_jobs())
    run2, created = env.runner.start_run("  Morning   ROUTINES ")  # same after normalising
    assert run2.run_id == rid and created is False
    assert env.runner.drive(rid) == 0
    assert len(env.queue.list_jobs()) == before and len(env.queue.list_runs()) == 1


def test_start_run_is_safe_to_repeat_before_any_work(env):
    for _ in range(3):
        env.runner.start_run(TOPIC)
    assert len(env.queue.list_jobs()) == 1


def test_dry_and_live_runs_of_one_topic_are_separate_runs(env):
    a, _ = env.runner.start_run(TOPIC, dry_run=True)
    b, _ = env.runner.start_run(TOPIC, dry_run=False)
    assert a.run_id != b.run_id


def test_next_day_same_topic_is_a_new_run(env):
    a, _ = env.runner.start_run(TOPIC)
    env.clock.advance(days=1)
    b, _ = env.runner.start_run(TOPIC)
    assert a.run_id != b.run_id


def test_runner_requires_every_stage(env):
    with pytest.raises(ValueError):
        Runner(env.queue, {}, env.config, env.logger, env.clock, env.state_dir)


# ------------------------------------------------------------ retries and dead letter

def test_transient_failures_retry_with_exponential_backoff_then_succeed(make_env):
    env = make_env(faults=Faults(transient={"voice": 2}))
    rid = run_live(env)
    assert env.queue.get_run(rid).state == "scheduled"
    assert env.clock.slept == [2.0, 4.0]
    assert env.queue.get_job(job_key(rid, "voice")).attempts == 3
    assert [e["retry_in_s"] for e in env.events("stage_retry")] == [2.0, 4.0]


def test_retries_exhausted_goes_to_dead_letter(make_env):
    env = make_env(faults=Faults(transient={"voice": 99}))
    rid = run_live(env)
    job = env.queue.get_job(job_key(rid, "voice"))
    assert (job.state, job.attempts) == ("dead", 4)
    assert "injected transient failure" in job.last_error
    assert env.clock.slept == [2.0, 4.0, 8.0]
    assert env.queue.get_run(rid).state == "dead"
    assert "render" not in states(env, rid)  # nothing downstream was created


def test_permanent_error_skips_retries(make_env):
    env = make_env(faults=Faults(permanent={"script"}))
    rid = run_live(env)
    job = env.queue.get_job(job_key(rid, "script"))
    assert (job.state, job.attempts) == ("dead", 1)
    assert env.clock.slept == []


def test_wait_false_leaves_the_job_in_retry_wait(make_env):
    env = make_env(faults=Faults(transient={"research": 1}))
    run, _ = env.runner.start_run(TOPIC)
    env.runner.drive(run.run_id, wait=False)
    assert env.queue.get_job(job_key(run.run_id, "research")).state == "retry_wait"
    assert env.clock.slept == []


def test_dead_job_can_be_requeued_and_the_run_finishes(make_env):
    faults = Faults(transient={"voice": 99})
    env = make_env(faults=faults)
    rid = run_live(env)
    faults.transient.clear()  # the outage is over
    env.queue.requeue(job_key(rid, "voice"))
    env.runner.drive(rid)
    assert env.queue.get_run(rid).state == "scheduled"


def test_stage_timeout_is_retried_then_dead_lettered(make_env):
    class Slow(Stage):
        name = "research"

        def run(self, ctx):
            ctx.cancel.wait(5)  # cooperative: returns as soon as the runner gives up
            return StageResult({})

    cfg = PipelineConfig(retry=RetryPolicy(max_attempts=2, base_delay_s=1), stage_timeout_s=0.05)
    env = make_env(stages={"research": Slow()}, config=cfg)
    rid = run_live(env)
    job = env.queue.get_job(job_key(rid, "research"))
    assert (job.state, job.attempts) == ("dead", 2)
    assert "StageTimeout" in job.last_error


# ------------------------------------------------------------ crash and resume

def test_crash_mid_stage_then_resume_continues_from_last_finished_stage(make_env):
    env = make_env(faults=Faults(crash_during="render"))
    run, _ = env.runner.start_run(TOPIC)
    with pytest.raises(SimulatedCrash):
        env.runner.drive(run.run_id)
    assert states(env, run.run_id) == {"research": "succeeded", "script": "succeeded", "voice": "succeeded",
                                       "render": "running"}
    env.open()  # a brand new process opens the same database
    env.runner.drive(run.run_id)
    assert env.queue.get_run(run.run_id).state == "scheduled"
    assert env.events("job_recovered")[0]["stage"] == "render"
    for stage in ("research", "script", "voice"):  # finished work was not repeated
        assert len([e for e in env.events("stage_start") if e["stage"] == stage]) == 1
    assert env.queue.get_job(job_key(run.run_id, "render")).attempts == 2


def test_resume_before_lease_expiry_does_nothing(make_env):
    env = make_env(faults=Faults(crash_during="voice"))
    run, _ = env.runner.start_run(TOPIC)
    with pytest.raises(SimulatedCrash):
        env.runner.drive(run.run_id)
    env.open()
    assert env.runner.drive(run.run_id, wait=False) == 0
    assert env.queue.get_job(job_key(run.run_id, "voice")).state == "running"


def test_resume_waits_out_the_lease_when_allowed(make_env):
    env = make_env(faults=Faults(crash_during="script"))
    run, _ = env.runner.start_run(TOPIC)
    with pytest.raises(SimulatedCrash):
        env.runner.drive(run.run_id)
    env.open()
    env.runner.drive(run.run_id, wait=True)
    assert env.queue.get_run(run.run_id).state == "scheduled"
    assert env.clock.slept and env.clock.slept[0] >= 60


def test_a_job_that_keeps_crashing_its_worker_ends_in_dead_letter(env):
    run, _ = env.runner.start_run(TOPIC)
    for _ in range(4):
        assert env.queue.claim_next(60) is not None  # claimed, then the worker died
        env.clock.advance(seconds=120)
        env.queue.recover_stale()
    job = env.queue.get_job(job_key(run.run_id, "research"))
    assert (job.state, job.attempts) == ("dead", 4)
    assert "attempts exhausted" in job.last_error
    assert env.queue.get_run(run.run_id).state == "dead"


# ------------------------------------------------------------ plugin interface

def test_a_custom_stage_can_replace_a_fake_one(make_env):
    class LoudMouth(Stage):
        name = "voice"

        def run(self, ctx):
            write_sine_wav(ctx.path("voice.wav"), 20.0, amplitude=0.25)
            return StageResult({"voice_path": "voice.wav", "voice_duration_s": 20.0})

    env = make_env(stages={"voice": LoudMouth()})
    rid = run_live(env)
    # the render adapter then draws a 20 second storyboard from that audio
    with wave.open(str(env.state_dir / "runs" / rid / "voice.wav")) as w:
        assert w.getnframes() / w.getframerate() == pytest.approx(20.0)
    assert env.queue.get_run(rid).state == "scheduled"


def test_stage_may_spawn_extra_jobs_atomically(make_env):
    class Spawner(Stage):
        name = "research"

        def run(self, ctx):
            return StageResult({"research_path": "x"}, [JobSpec(f"{ctx.run_id}:extra", "extra")])

    env = make_env(stages={"research": Spawner()})
    run, _ = env.runner.start_run(TOPIC)
    env.runner.drive(run.run_id, wait=False)
    assert env.queue.get_job(f"{run.run_id}:extra").state == "pending"


# ------------------------------------------------------------ gates block publishing

@pytest.mark.parametrize("fault,gate", [
    (dict(loud=True), "loudness"),
    (dict(no_brand=True), "brand_words"),
    (dict(banned=True), "banned_words"),
    (dict(short=True), "duration_window"),
    (dict(black=6), "black_frames"),
    (dict(freeze=10), "freeze_frames"),
])
def test_gate_failure_blocks_the_run_and_nothing_is_scheduled_or_published(make_env, fault, gate):
    env = make_env(faults=Faults(**fault))
    rid = run_live(env)
    run = env.queue.get_run(rid)
    job = env.queue.get_job(job_key(rid, "gates"))
    assert run.state == "blocked" and job.state == "blocked"
    failed = [r["name"] for r in job.result["gate_report"]["results"] if not r["passed"]]
    assert gate in failed
    assert "schedule" not in states(env, rid)
    assert not any(k.startswith("publish") for k in states(env, rid))
    env.clock.advance(days=3)
    assert env.runner.publish_due() == []
    assert env.publisher.calls == 0


def test_gate_failure_is_never_retried(make_env):
    env = make_env(faults=Faults(banned=True))
    rid = run_live(env)
    assert env.queue.get_job(job_key(rid, "gates")).attempts == 1
    assert env.clock.slept == []


def test_forced_publish_job_on_a_blocked_run_is_refused(make_env):
    env = make_env(faults=Faults(banned=True))
    rid = run_live(env)
    env.queue.enqueue(rid, JobSpec(job_key(rid, "publish", "short_a"), "publish", "short_a"))
    assert env.runner.publish_due() == []
    assert env.publisher.calls == 0
    assert env.events("publish_refused")


def test_publish_stage_itself_refuses_without_a_passing_gate_report(env):
    run, _ = env.queue.create_run("rx", "t", False, {})
    env.queue.db.execute("UPDATE runs SET state='scheduled' WHERE run_id='rx'")
    env.queue.enqueue("rx", JobSpec("rx:publish:short_a", "publish", "short_a"))
    env.runner.publish_due()
    job = env.queue.get_job("rx:publish:short_a")
    assert job.state == "dead" and "no passing gate report" in job.last_error
    assert env.publisher.calls == 0


# ------------------------------------------------------------ publishing, calendar, quiet hours

def test_publish_due_only_posts_slots_that_have_arrived(env):
    rid = run_live(env)  # 08:00: slots are short_a 09:30, short_b 12:00, long_c 15:00
    assert env.runner.publish_due() == []
    env.clock.advance(hours=1, minutes=45)  # 09:45
    assert [j.platform for j in env.runner.publish_due()] == ["short_a"]
    env.clock.advance(hours=3)              # 12:45
    assert [j.platform for j in env.runner.publish_due()] == ["short_b"]
    assert env.queue.get_run(rid).state == "scheduled"
    env.clock.advance(hours=3)              # 15:45
    assert [j.platform for j in env.runner.publish_due()] == ["long_c"]
    assert env.queue.get_run(rid).state == "published"


def test_publish_due_twice_posts_once(env):
    run_live(env)
    env.clock.advance(days=1)
    first = env.runner.publish_due()
    second = env.runner.publish_due()
    assert len(first) == 3 and second == []
    lines = (env.state_dir / "published.jsonl").read_text().splitlines()
    assert len(lines) == 3 and len({json.loads(x)["idempotency_key"] for x in lines}) == 3


def test_publisher_honours_its_idempotency_key(env, tmp_path):
    run_live(env)
    p = env.publisher
    video = env.state_dir / "runs"
    a = p.publish("short_a", video, "t", "key-1")
    b = p.publish("short_a", video, "t", "key-1")
    assert a.post_id == b.post_id and b.duplicate and not a.duplicate


def test_failed_post_is_retried_with_backoff_on_a_later_call(make_env):
    env = make_env(faults=Faults(transient={"publish": 1}))
    run_live(env, platforms=["short_a"])
    env.clock.advance(hours=2)  # 10:00, slot was 09:30
    first = env.runner.publish_due()
    assert [j.state for j in first] == ["retry_wait"]
    assert env.runner.publish_due() == []   # backoff has not elapsed yet
    env.clock.advance(seconds=3)
    assert [j.state for j in env.runner.publish_due()] == ["succeeded"]


def test_quiet_hours_defer_a_due_post_until_they_end(make_env):
    cal = PostingCalendar({"short_a": PlatformRule(slots=("21:30",))}, QuietHours("22:00", "07:00"))
    env = make_env(config=PipelineConfig(calendar=cal), start="2026-12-07T20:00:00+00:00")
    rid = run_live(env)
    job = env.queue.get_job(job_key(rid, "publish", "short_a"))
    assert job.run_after == "2026-12-07T21:30:00+00:00"
    env.clock.advance(hours=3)  # 23:00, slot is due but it is quiet
    assert env.runner.publish_due() == []
    assert env.events("publish_deferred")[0]["reason"] == "quiet_hours"
    assert env.publisher.calls == 0
    env.clock.advance(hours=8)  # 07:00, quiet hours over
    assert [j.state for j in env.runner.publish_due()] == ["succeeded"]


def test_schedule_never_picks_a_slot_inside_quiet_hours(make_env):
    cal = PostingCalendar({"short_a": PlatformRule(slots=("23:00", "10:00"))}, QuietHours("22:00", "07:00"))
    env = make_env(config=PipelineConfig(calendar=cal))
    rid = run_live(env)
    assert env.queue.get_job(job_key(rid, "publish", "short_a")).run_after == "2026-12-07T10:00:00+00:00"


def test_two_runs_do_not_share_a_one_per_day_slot(env):
    a = run_live(env, "first topic")
    b = run_live(env, "second topic")
    ja = env.queue.get_job(job_key(a, "publish", "short_b")).run_after
    jb = env.queue.get_job(job_key(b, "publish", "short_b")).run_after
    assert ja == "2026-12-07T12:00:00+00:00" and jb == "2026-12-08T12:00:00+00:00"


def test_platform_subset_is_honoured(env):
    rid = run_live(env, platforms=["long_c"])
    assert [k for k in states(env, rid) if k.startswith("publish")] == ["publish:long_c"]


# ------------------------------------------------------------ dry run

def test_dry_run_does_every_stage_but_schedules_and_publishes_nothing(env):
    rid = run_live(env, dry_run=True)
    run = env.queue.get_run(rid)
    assert run.state == "dry_complete"
    assert not any(k.startswith("publish") for k in states(env, rid))
    assert len(env.queue.artifacts(rid)["schedule"]) == 3  # the plan is still reported
    env.clock.advance(days=2)
    assert env.runner.publish_due() == [] and env.publisher.calls == 0


def test_publish_due_dry_run_lists_without_changing_anything(env):
    rid = run_live(env)
    env.clock.advance(days=1)
    would = env.runner.publish_due(dry_run=True)
    assert len(would) == 3 and env.publisher.calls == 0
    assert all(j.state == "pending" for j in env.queue.list_jobs(stage="publish"))
    assert env.queue.get_run(rid).state == "scheduled"


# ------------------------------------------------------------ logs

def test_logs_are_json_lines_with_run_and_stage_fields(env):
    run_live(env)
    lines = [json.loads(x) for x in env.stream.getvalue().splitlines()]
    assert lines and all({"ts", "level", "event"} <= set(x) for x in lines)
    starts = [x for x in lines if x["event"] == "stage_start"]
    assert [x["stage"] for x in starts] == ["research", "script", "voice", "render", "gates", "schedule"]
    assert all("run_id" in x and "job" in x and x["attempt"] == 1 for x in starts)
