"""The seven stages. Each wraps one interface from interfaces.py; swap the
adapter and the stage stays the same."""
from __future__ import annotations

import json
from datetime import timedelta

from ..clock import fmt_ts
from ..errors import GateFailure, PermanentError
from ..gates import ALL_GATES, GateInput, run_gates
from ..interfaces import (Publisher, RenderService, Researcher, ResearchNotes, Script, ScriptWriter,
                          Transcriber, VoiceService)
from ..media import atomic_write_text, read_wav_stats
from ..models import STAGE_PUBLISH, JobSpec, job_key
from .base import Stage, StageContext, StageResult



class ResearchStage(Stage):
    name = "research"

    def __init__(self, researcher: Researcher):
        self.researcher = researcher

    def run(self, ctx: StageContext) -> StageResult:
        notes = self.researcher.research(ctx.topic)
        atomic_write_text(ctx.path("research.json"), json.dumps(
            {"topic": notes.topic, "points": notes.points, "source_labels": notes.source_labels}, indent=2))
        return StageResult({"research_path": "research.json", "research_points": len(notes.points)})


class ScriptStage(Stage):
    name = "script"

    def __init__(self, writer: ScriptWriter):
        self.writer = writer

    def run(self, ctx: StageContext) -> StageResult:
        raw = json.loads(ctx.path(ctx.artifacts["research_path"]).read_text())
        notes = ResearchNotes(raw["topic"], raw["points"], raw["source_labels"])
        script = self.writer.write(ctx.topic, notes)
        atomic_write_text(ctx.path("script.json"), json.dumps({"title": script.title, "lines": script.lines}, indent=2))
        return StageResult({"script_path": "script.json", "script_title": script.title,
                            "script_words": len(script.text.split())})


def load_script(ctx: StageContext) -> Script:
    raw = json.loads(ctx.path(ctx.artifacts["script_path"]).read_text())
    return Script(raw["title"], raw["lines"])


class VoiceStage(Stage):
    name = "voice"

    def __init__(self, voice: VoiceService):
        self.voice = voice

    def run(self, ctx: StageContext) -> StageResult:
        result = self.voice.synthesize(load_script(ctx).text, ctx.path("voice.wav"))
        return StageResult({"voice_path": "voice.wav", "voice_duration_s": round(result.duration_s, 3)})


class RenderStage(Stage):
    name = "render"

    def __init__(self, renderer: RenderService):
        self.renderer = renderer

    def run(self, ctx: StageContext) -> StageResult:
        result = self.renderer.render(load_script(ctx), ctx.path(ctx.artifacts["voice_path"]), ctx.workdir)
        return StageResult({"video_path": result.video_path.name, "frames_path": result.frames_path.name,
                            "render_duration_s": round(result.duration_s, 3)})


class GatesStage(Stage):
    name = "gates"

    def __init__(self, transcriber: Transcriber, gates=ALL_GATES):
        self.transcriber = transcriber
        self.gates = gates

    def run(self, ctx: StageContext) -> StageResult:
        script = load_script(ctx)
        audio = ctx.path(ctx.artifacts["voice_path"])
        transcript = self.transcriber.transcribe(audio, script)
        atomic_write_text(ctx.path("transcript.txt"), transcript)
        frames_doc = json.loads(ctx.path(ctx.artifacts["frames_path"]).read_text())
        gi = GateInput(script.text, transcript, read_wav_stats(audio), ctx.artifacts["render_duration_s"],
                       frames_doc["frames"], frames_doc["fps"])
        results = run_gates(ctx.config.gates, gi, self.gates)
        report = {"passed": all(r.passed for r in results), "results": [r.as_dict() for r in results]}
        atomic_write_text(ctx.path("gate_report.json"), json.dumps(report, indent=2))
        for r in results:
            ctx.logger.emit("gate", gate=r.name, passed=r.passed, detail=r.detail)
        if not report["passed"]:
            failed = [r.name for r in results if not r.passed]
            raise GateFailure("gates failed: " + ", ".join(failed), {"gate_report": report})
        return StageResult({"gate_report": report})


class ScheduleStage(Stage):
    """Picks a slot per platform from the posting calendar and creates one publish job
    per platform. In dry-run it only reports the plan and creates no publish jobs."""
    name = "schedule"

    def __init__(self, platforms: list[str] | None = None):
        self.default_platforms = platforms

    def run(self, ctx: StageContext) -> StageResult:
        report = ctx.artifacts.get("gate_report")
        if not report or not report.get("passed"):
            raise PermanentError("refusing to schedule: no passing gate report for this run")
        platforms = ctx.params.get("platforms") or self.default_platforms or ctx.config.calendar.platforms()
        earliest = ctx.now + timedelta(seconds=ctx.config.schedule_lead_s)
        plan, spawn = [], []
        for platform in platforms:
            taken = ctx.taken_slots(platform) + [s for s in (p["_dt"] for p in plan if p["platform"] == platform)]
            slot = ctx.config.calendar.next_slot(platform, earliest, taken)
            plan.append({"platform": platform, "at": fmt_ts(slot), "_dt": slot})
            ctx.logger.emit("slot_chosen", platform=platform, at=fmt_ts(slot), dry_run=ctx.dry_run)
            if not ctx.dry_run:
                spawn.append(JobSpec(job_key(ctx.run_id, STAGE_PUBLISH, platform), STAGE_PUBLISH, platform,
                                     fmt_ts(slot), ctx.config.retry.max_attempts))
        public_plan = [{"platform": p["platform"], "at": p["at"]} for p in plan]
        return StageResult({"schedule": public_plan}, spawn)


class PublishStage(Stage):
    """One job per (run, platform). Runs from the daily publish job, not from the run."""
    name = STAGE_PUBLISH

    def __init__(self, publisher: Publisher):
        self.publisher = publisher

    def run(self, ctx: StageContext) -> StageResult:
        report = ctx.artifacts.get("gate_report")
        if not report or not report.get("passed"):
            raise PermanentError("refusing to publish: no passing gate report for this run")
        title = ctx.artifacts.get("script_title", ctx.topic)
        if ctx.dry_run:
            ctx.logger.emit("would_publish", platform=ctx.platform, title=title)
            return StageResult({"posted": False})
        receipt = self.publisher.publish(ctx.platform, ctx.path(ctx.artifacts["video_path"]), title, ctx.job_key)
        ctx.logger.emit("published", platform=ctx.platform, post_id=receipt.post_id, duplicate=receipt.duplicate)
        return StageResult({"posted": True, "post_id": receipt.post_id, "duplicate": receipt.duplicate})
