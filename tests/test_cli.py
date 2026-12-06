import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NOW = "2026-12-07T08:00:00+00:00"


def cli(tmp_path, *args, now=NOW):
    cmd = [sys.executable, "-m", "video_pipeline", *args, "--state-dir", str(tmp_path / "s"), "--now", now,
           "--log-file", str(tmp_path / "log.jsonl")]
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)


def test_dry_run_command(tmp_path):
    p = cli(tmp_path, "run", "--topic", "morning routines", "--dry-run")
    assert p.returncode == 0, p.stderr
    assert "state=dry_complete" in p.stdout and "planned (dry run)" in p.stdout


def test_logs_go_to_the_log_file_as_json(tmp_path):
    cli(tmp_path, "run", "--topic", "morning routines", "--dry-run")
    rows = [json.loads(x) for x in (tmp_path / "log.jsonl").read_text().splitlines()]
    assert rows[0]["event"] == "run_started"


def test_blocked_run_exits_2(tmp_path):
    p = cli(tmp_path, "run", "--topic", "x topic", "--fault", "banned")
    assert p.returncode == 2 and "state=blocked" in p.stdout


def test_dead_run_exits_3(tmp_path):
    p = cli(tmp_path, "run", "--topic", "x topic", "--fault", "perm:voice")
    assert p.returncode == 3 and "state=dead" in p.stdout


def test_real_process_crash_then_resume(tmp_path):
    crashed = cli(tmp_path, "run", "--topic", "morning routines", "--fault", "crash:render")
    assert crashed.returncode == 137
    status = cli(tmp_path, "status")
    assert "render" in status.stdout and "running" in status.stdout
    resumed = cli(tmp_path, "resume")
    assert resumed.returncode == 0 and "state=scheduled" in resumed.stdout


def test_publish_due_command_posts_only_what_is_due(tmp_path):
    cli(tmp_path, "run", "--topic", "morning routines")
    p = cli(tmp_path, "publish-due", now="2026-12-07T09:45:00+00:00")
    assert "processed 1 job(s)" in p.stdout
    posted = (tmp_path / "s" / "published.jsonl").read_text().splitlines()
    assert len(posted) == 1 and json.loads(posted[0])["platform"] == "short_a"


def test_status_json_is_valid(tmp_path):
    cli(tmp_path, "run", "--topic", "morning routines", "--dry-run")
    p = cli(tmp_path, "status", "--json")
    data = json.loads(p.stdout)
    assert data[0]["run"]["state"] == "dry_complete" and len(data[0]["jobs"]) == 6


def test_running_the_same_topic_twice_adds_no_jobs(tmp_path):
    cli(tmp_path, "run", "--topic", "morning routines", "--dry-run")
    first = json.loads(cli(tmp_path, "status", "--json").stdout)
    cli(tmp_path, "run", "--topic", "morning routines", "--dry-run")
    second = json.loads(cli(tmp_path, "status", "--json").stdout)
    assert len(first[0]["jobs"]) == len(second[0]["jobs"]) == 6 and len(second) == 1
