# ai-video-pipeline-skeleton

A skeleton of a script-to-video-to-schedule pipeline. Every model and service call (research, script, voice, render, transcription, publishing) is a stub behind a small interface. What is real is the engineering around the models:

- a persistent job queue in SQLite with idempotent job keys
- retries with exponential backoff, and a dead-letter state
- a per-stage timeout, and leases so a crashed worker's job is picked up again
- resumable runs: a run that died continues from the last finished stage
- a daily publish job with a per-platform posting calendar and a quiet-hours rule
- quality gates that are real code (duration, loudness measured from a WAV, brand words, banned words, black frames, frozen frames)
- a `Stage` plugin interface, structured JSON logs, a dry-run mode and a CLI

Python 3.11 or newer. The package uses the standard library only; `pytest` is the single development dependency. Fake adapters write deterministic placeholder artifacts (a sine-wave WAV and a text storyboard), so everything runs offline.

It is not a video generator and it does not call any real service. [Back to the overview](../README.md).

## Architecture

```mermaid
flowchart LR
    CLI["CLI<br/>run / resume / status / publish-due"] --> R[Runner]
    R -->|claim, complete, fail| Q[("SQLite job queue<br/>runs + jobs")]
    R -->|"StageContext"| S1

    subgraph Pipeline["Pipeline stages (each one is a Stage plugin)"]
        direction LR
        S1[research] --> S2[script] --> S3[voice] --> S4[render] --> S5["quality gates"] --> S6[schedule]
    end

    S1 -.-> A1["Researcher"]
    S2 -.-> A2["ScriptWriter"]
    S3 -.-> A3["VoiceService"]
    S4 -.-> A4["RenderService"]
    S5 -.-> A5["Transcriber + gate functions"]
    S6 --> CAL["Posting calendar<br/>+ quiet hours"]
    S6 -->|"one publish job per platform,<br/>created with the stage result"| Q

    D["Daily publish job<br/>(publish-due)"] -->|"due, run scheduled,<br/>not in quiet hours"| P["publish stage"]
    P -.-> A6["Publisher"]
    D --> Q
```

Solid arrows are control flow, dotted arrows are the swappable interfaces. The runner is the only component that writes job state. A stage receives a `StageContext` (run id, topic, working folder, artifacts of earlier stages, a cancel event, a logger) and returns a `StageResult` (artifacts plus optional follow-up jobs). It never touches the queue.

### State machine

```mermaid
stateDiagram-v2
    [*] --> pending: enqueue (idempotent key)
    pending --> running: claim, lease taken, attempts + 1
    retry_wait --> running: claim after backoff time
    running --> succeeded: stage returned
    running --> retry_wait: transient error or timeout, attempts left
    running --> dead: permanent error, or attempts exhausted
    running --> blocked: quality gate failed
    running --> pending: lease expired, worker died, attempts left
    running --> dead: lease expired, attempts exhausted
    dead --> pending: requeue (operator)
    blocked --> pending: requeue (operator)
    succeeded --> [*]
```

The run state is derived from its jobs:

```mermaid
stateDiagram-v2
    [*] --> running
    running --> blocked: a job is blocked
    running --> dead: a job is dead
    running --> scheduled: schedule stage done (live run)
    running --> dry_complete: schedule stage done (dry run)
    scheduled --> published: every publish job succeeded
    scheduled --> dead: a publish job is dead
    blocked --> running: requeue
    dead --> running: requeue
```

### How the guarantees work

| Guarantee | Mechanism |
| --- | --- |
| Same key never creates two jobs | `job_key` is the primary key; `INSERT OR IGNORE`. Keys are `<run_id>:<stage>` and `<run_id>:publish:<platform>`. A run id is a hash of the normalised topic, the day and the mode, so repeating a command is safe. |
| Resume after a crash | A stage's success and the job for the next stage are written in one transaction. A job claimed by a dead worker keeps its lease; once the lease ends, `recover_stale` puts it back. Finished stages are never run again. |
| Crash loop cannot run forever | Attempts are kept across recoveries. When they run out, the job goes to `dead` instead of `pending`. |
| Retries | Delay after attempt n is `base * 2^(n-1)`, capped (defaults 2s base, 60s cap, 4 attempts). Transient errors and timeouts retry; permanent errors and gate failures do not. |
| Timeout | The stage runs in a worker thread; the runner stops waiting after the stage timeout and sets `ctx.cancel`. See the limits section. |
| Gates block publishing | A failed gate sets the job and run to `blocked`, so the schedule stage and the publish jobs are never created. Two more checks sit behind that: the schedule and publish stages refuse to act without a passing gate report, and `publish-due` only touches runs in the `scheduled` state. |
| No double post | One publish job per run and platform, and the key is passed to the publisher as its idempotency key. |
| Quiet hours | The scheduler never picks a slot inside quiet hours, and `publish-due` defers any due job while the platform is in quiet hours (a retry that lands in the window waits for it to end). |

## Quick start

```bash
git clone https://github.com/JHabli20/ai-video-pipeline-skeleton.git
cd ai-video-pipeline-skeleton/skeleton
python -m venv .venv && . .venv/bin/activate
pip install pytest

python -m pytest
```

Real output from my run of the test suite:

```
........................................................................ [ 75%]
.......................                                                  [100%]
95 passed in 13.05s
```

Test files: `test_gates.py` 22, `test_runner.py` 39, `test_queue.py` 10, `test_media.py` 8, `test_calendar.py` 8, `test_cli.py` 8.

### Dry run

`--now` starts a simulated clock (a Monday morning here) so the output below is reproducible, and sleeping advances that clock instead of waiting. Leave it out to use real time. Logs are JSON lines on stderr, or in a file with `--log-file`.

```
$ python -m video_pipeline run --topic "morning routines" --dry-run --now 2026-12-07T08:00:00+00:00 --log-file run.log
run 2026-12-07-morning-routines-e1102c7a  state=dry_complete  dry_run=true  topic='morning routines'
  research           succeeded  attempts=1/4
  script             succeeded  attempts=1/4
  voice              succeeded  attempts=1/4
  render             succeeded  attempts=1/4
  gates              succeeded  attempts=1/4
  schedule           succeeded  attempts=1/4
  planned (dry run)  long_c   2026-12-07T15:00:00+00:00
  planned (dry run)  short_a  2026-12-07T09:30:00+00:00
  planned (dry run)  short_b  2026-12-07T12:00:00+00:00
```

A dry run does every stage, including the gates, with the fake adapters. It reports the posting plan but creates no publish jobs, so nothing can be posted from it. The gate lines from the log:

```
$ grep '"event": "gate"' run.log | sed 's/.*"gate": //'
"duration_window", "passed": true, "detail": "34.4s within 15-60s"}
"loudness", "passed": true, "detail": "rms -17.0 dBFS, peak -14.0 dBFS"}
"brand_words", "passed": true, "detail": "all required brand words present"}
"banned_words", "passed": true, "detail": "none of 5 banned phrases found"}
"black_frames", "passed": true, "detail": "longest black run 0 frames, limit 3"}
"freeze_frames", "passed": true, "detail": "longest frozen run 1 frames, limit 6"}
```

The first two log lines, in full:

```
$ head -n 2 run.log
{"ts": "2026-12-07T08:00:00+00:00", "level": "info", "event": "run_started", "run_id": "2026-12-07-morning-routines-e1102c7a", "topic": "morning routines", "dry_run": true, "first_job_created": true}
{"ts": "2026-12-07T08:00:00+00:00", "level": "info", "event": "stage_start", "run_id": "2026-12-07-morning-routines-e1102c7a", "stage": "research", "job": "2026-12-07-morning-routines-e1102c7a:research", "attempt": 1, "dry_run": true}
```

### Retries, a crash, and resume

`--fault` injects failures for demos. Here the voice stage fails twice (so it retries with backoff), and the process is killed with exit code 137 in the middle of the render stage.

```
$ python -m video_pipeline run --topic "morning routines" --now 2026-12-07T08:00:00+00:00 --fault fail:voice:2 --fault crash:render --log-file live.log
[exit 137]

$ python -m video_pipeline status --now 2026-12-07T08:00:30+00:00     (older dry-run entry omitted)
run 2026-12-07-morning-routines-3db2976f  state=running  dry_run=false  topic='morning routines'
  research           succeeded  attempts=1/4
  script             succeeded  attempts=1/4
  voice              succeeded  attempts=3/4
  render             running    attempts=1/4

$ python -m video_pipeline resume --now 2026-12-07T08:00:30+00:00 --log-file live.log     (older dry-run entry omitted)
run 2026-12-07-morning-routines-3db2976f  state=scheduled  dry_run=false  topic='morning routines'
  research           succeeded  attempts=1/4
  script             succeeded  attempts=1/4
  voice              succeeded  attempts=3/4
  render             succeeded  attempts=2/4
  gates              succeeded  attempts=1/4
  schedule           succeeded  attempts=1/4
  publish/long_c     pending    attempts=0/4  at=2026-12-07T15:00:00+00:00
  publish/short_a    pending    attempts=0/4  at=2026-12-07T09:30:00+00:00
  publish/short_b    pending    attempts=0/4  at=2026-12-07T12:00:00+00:00
```

Resume did not redo research, script or voice. Render shows two attempts: the one that was killed and the one after recovery. The retry and recovery events from the log (selected fields only):

```
{'ts': '2026-12-07T08:00:00+00:00', 'event': 'stage_retry', 'stage': 'voice', 'attempt': 1, 'reason': 'TransientError: injected transient failure in voice', 'retry_in_s': 2.0}
{'ts': '2026-12-07T08:00:02+00:00', 'event': 'stage_retry', 'stage': 'voice', 'attempt': 2, 'reason': 'TransientError: injected transient failure in voice', 'retry_in_s': 4.0}
{'ts': '2026-12-07T08:01:06+00:00', 'event': 'job_recovered', 'stage': 'render'}
```

The recovery happened at 08:01:06 because the dead worker's lease (stage timeout plus 30 seconds of grace) ran until then, and `resume` waited for it on the simulated clock. `resume --force-recover` skips the wait when you know the other worker is gone.

### The daily publish job

```
$ python -m video_pipeline publish-due --dry-run --now 2026-12-07T09:45:00+00:00
would publish 1 job(s)
  2026-12-07-morning-routines-3db2976f:publish:short_a  pending

$ python -m video_pipeline publish-due --now 2026-12-07T09:45:00+00:00
processed 1 job(s)
  2026-12-07-morning-routines-3db2976f:publish:short_a  succeeded

$ python -m video_pipeline publish-due --now 2026-12-07T09:46:00+00:00
processed 0 job(s)

$ python -m video_pipeline publish-due --now 2026-12-07T16:00:00+00:00
processed 2 job(s)
  2026-12-07-morning-routines-3db2976f:publish:short_b  succeeded
  2026-12-07-morning-routines-3db2976f:publish:long_c  succeeded
```

Only the 09:30 slot was due at 09:45, and running the job again changes nothing. Each post is one line in the fake publisher's local file:

```
$ cat .video_pipeline/published.jsonl
{"idempotency_key": "2026-12-07-morning-routines-3db2976f:publish:short_a", "platform": "short_a", "post_id": "fake-f81d9930ff", "caption": "Morning routines: a short guide", "video": "storyboard.txt"}
{"idempotency_key": "2026-12-07-morning-routines-3db2976f:publish:short_b", "platform": "short_b", "post_id": "fake-f367c748c5", "caption": "Morning routines: a short guide", "video": "storyboard.txt"}
{"idempotency_key": "2026-12-07-morning-routines-3db2976f:publish:long_c", "platform": "long_c", "post_id": "fake-e9de0abecb", "caption": "Morning routines: a short guide", "video": "storyboard.txt"}
```

### A gate failure blocks publishing

The fault `banned` puts a banned phrase in the script. The run stops at the gates stage with exit code 2, no schedule or publish job is ever created, and a later `publish-due` has nothing to post.

```
$ python -m video_pipeline run --topic "bad claim" --now 2026-12-08T08:00:00+00:00 --fault banned
run 2026-12-08-bad-claim-abd59704  state=blocked  dry_run=false  topic='bad claim'
  research           succeeded  attempts=1/4
  script             succeeded  attempts=1/4
  voice              succeeded  attempts=1/4
  render             succeeded  attempts=1/4
  gates              blocked    attempts=1/4  error=gates failed: banned_words
[exit 2]

$ python -m video_pipeline publish-due --now 2026-12-10T12:00:00+00:00
processed 0 job(s)
```

Exit codes of `run`: 0 fine, 2 blocked by a gate, 3 dead-lettered. Other fault specs: `perm:STAGE`, `loud`, `nobrand`, `short`, `black:N`, `freeze:N`.

## CLI

| Command | What it does |
| --- | --- |
| `run --topic T [--dry-run] [--platforms a,b] [--no-wait] [--fault SPEC]` | Start the run for a topic, or continue it if the same topic already has a run today. |
| `resume [--force-recover]` | Continue every unfinished run, including ones whose worker died. |
| `status [--run-id ID] [--json]` | Runs, jobs, and a "needs attention" list of dead and blocked jobs. |
| `publish-due [--dry-run]` | The daily job: post every publish job whose slot has arrived. |
| `requeue JOB_KEY` | Operator action: give a dead or blocked job a fresh start. |

Common options: `--state-dir` (default `.video_pipeline`, or `$VP_STATE_DIR`), `--now`, `--log-file`, `--backoff-base`.

## Quality gates

Each gate is a pure function over measured data, in `video_pipeline/gates.py`. All gates run on every pass, so the report lists every problem at once. Thresholds live in `GateConfig`.

| Gate | What it checks | Default limits | How it is measured |
| --- | --- | --- | --- |
| `duration_window` | Audio length is inside the window, and the render length agrees with the audio | 15 to 60 s, 0.5 s drift | Frame count over sample rate from the WAV header |
| `loudness` | Level is sane and does not clip | RMS -26 to -12 dBFS, peak at most -1 dBFS | RMS and peak computed from the 16-bit samples with the `wave` module. This is RMS, not LUFS: no K-weighting and no gating |
| `brand_words` | Every required brand word or phrase is in the transcript | `Example Brand` | Case-insensitive, whole-word, any whitespace between words, against the transcript stub |
| `banned_words` | None of the banned words or phrases appear in the script or the transcript | five sample phrases | Same matcher, so `guaranteeing` does not trigger `guaranteed` |
| `black_frames` | No long stretch of black frames | longest run at most 0.75 s | Mean luma below 12 for consecutive frames of the synthetic frame list (4 fps) |
| `freeze_frames` | No long stretch of frozen frames | longest run at most 1.5 s | Mean absolute difference between neighbouring frames at most 0.5 |

## Posting calendar and quiet hours

`video_pipeline/calendar.py`. A `PlatformRule` has allowed weekdays, local slot times, a per-day cap and a UTC offset; `QuietHours` is a start and end that may wrap midnight. `next_slot` returns the first slot at or after a time that is on an allowed day, outside quiet hours, and under the day cap given the slots other runs already hold. Defaults (platform names are placeholders):

| Platform | Days | Slots | Per day |
| --- | --- | --- | --- |
| `short_a` | every day | 09:30, 17:30 | 2 |
| `short_b` | every day | 12:00, 19:00 | 1 |
| `long_c` | Monday to Friday | 15:00 | 1 |

Quiet hours default to 22:00 to 07:00.

## How a real model or render service plugs in

There are two seams, and both are plain Python.

**1. An adapter, when only the service changes.** Each service is a `Protocol` in `interfaces.py` (`Researcher`, `ScriptWriter`, `VoiceService`, `Transcriber`, `RenderService`, `Publisher`). Write a class with the same method and put it in the dict that `wiring.py` builds. A voice service could look like this:

```python
import json
import urllib.error
import urllib.request
from pathlib import Path

from video_pipeline.errors import PermanentError, TransientError
from video_pipeline.interfaces import VoiceResult


class HttpVoiceService:
    def __init__(self, base_url: str, api_key: str, timeout_s: float = 25.0):
        self.base_url, self.api_key, self.timeout_s = base_url, api_key, timeout_s

    def synthesize(self, text: str, out_path: Path) -> VoiceResult:
        request = urllib.request.Request(
            f"{self.base_url}/v1/synthesize",              # for example https://voice.example.com
            data=json.dumps({"text": text}).encode(),
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_s) as resp:
                audio = resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 429 or exc.code >= 500:
                raise TransientError(f"voice service busy: {exc.code}") from exc   # retried with backoff
            raise PermanentError(f"voice service rejected the request: {exc.code}") from exc  # dead-letter
        except (urllib.error.URLError, TimeoutError) as exc:
            raise TransientError(str(exc)) from exc
        out_path.write_bytes(audio)   # use atomic_write_bytes from video_pipeline.media in real code
        return VoiceResult(out_path, duration_s=...)  # read it back from the file, as the gates do
```

Rules for an adapter:

- Map failures to the two error classes. That is the whole contract with the retry logic.
- Set a network timeout shorter than the stage timeout so the worker thread ends on its own.
- Be safe to run twice: a retry or a crash recovery calls the stage again with the same inputs. Write files atomically and pass the job key as an idempotency key to anything that costs money or posts something.
- Keep secrets in the environment, never in the job result or the logs.

**2. A whole stage, when the shape changes.** Subclass `Stage`, give it a `name`, and return a `StageResult`. Pass it to `build_runner(..., stages={"render": MyRenderStage()})`. A stage can return `spawn=[JobSpec(...)]` to create follow-up jobs in the same transaction as its own success, which is how the schedule stage creates one publish job per platform. A render service that works asynchronously (submit, then poll) fits as two stages, or as one stage that submits with the job key as the idempotency key and polls inside its timeout.

The gates need only three things from the real pipeline: a 16-bit PCM WAV, a transcript string, and a list of small grayscale frames sampled at a known rate. An adapter that produces other formats converts them at the edge.

## Layout

```
video_pipeline/
  cli.py          argparse commands
  runner.py       claim, execute, retry, timeout, resume, publish-due
  queue.py        SQLite job queue and run state
  stages/         Stage interface and the seven stages
  gates.py        the six quality gates
  calendar.py     posting calendar and quiet hours
  media.py        WAV writer/reader (stdlib wave) and frame helpers
  interfaces.py   Protocols for the swappable services
  fakes.py        deterministic offline adapters and fault injection
  wiring.py       builds a runner from stages
  retry.py clock.py logs.py errors.py models.py config.py
tests/            95 tests
```

## Limits, stated plainly

- The timeout cannot kill a thread. It stops waiting, sets `ctx.cancel`, and schedules a retry; a stage that ignores the event keeps running until it returns. A process-per-stage worker would fix that and is not built here.
- One SQLite file means one host. Claiming is transactional, but I did not test several worker processes competing on the same file, and `drive` is a single loop.
- The loudness gate is RMS in dBFS, not LUFS.
- Black and freeze detection run on a tiny synthetic frame list, not decoded video. The logic (run lengths over luma and frame difference) is what a real decoder would feed.
- The fake adapters are fixtures. The "voice" is a sine wave and the "render" is a text storyboard.
- An unexpected exception that is not one of the two error classes is treated as transient, so a plain bug retries until attempts run out and then dead-letters.
- Platform names, banned phrases and the brand word are placeholders.

## License

MIT, see `LICENSE`.
