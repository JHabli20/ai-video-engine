"""Builds a Runner with the fake adapters. A real deployment would build the same
dict with real adapters in the same slots (see the README section on plugging in)."""
from __future__ import annotations

from pathlib import Path

from .config import PipelineConfig
from .fakes import (Faults, FakePublisher, FakeRenderer, FakeResearcher, FakeScriptWriter, FakeTranscriber,
                    FakeVoice)
from .logs import JsonLogger
from .queue import JobQueue
from .runner import Runner
from .stages import (GatesStage, PublishStage, RenderStage, ResearchStage, ScheduleStage, ScriptStage,
                     VoiceStage)
from .stages.base import Stage


def fake_stages(state_dir: Path, faults: Faults | None = None, platforms: list[str] | None = None,
                config: PipelineConfig | None = None) -> tuple[dict[str, Stage], FakePublisher]:
    faults = faults or Faults()
    config = config or PipelineConfig()
    publisher = FakePublisher(Path(state_dir) / "published.jsonl", faults)
    stages: list[Stage] = [
        ResearchStage(FakeResearcher(faults)),
        ScriptStage(FakeScriptWriter(faults)),
        VoiceStage(FakeVoice(faults, config.words_per_second)),
        RenderStage(FakeRenderer(faults)),
        GatesStage(FakeTranscriber()),
        ScheduleStage(platforms),
        PublishStage(publisher),
    ]
    return {s.name: s for s in stages}, publisher


def build_runner(state_dir: Path, clock, logger: JsonLogger, config: PipelineConfig | None = None,
                 faults: Faults | None = None, stages: dict[str, Stage] | None = None) -> tuple[Runner, FakePublisher]:
    config = config or PipelineConfig()
    state_dir = Path(state_dir)
    default_stages, publisher = fake_stages(state_dir, faults, config=config)
    queue = JobQueue(state_dir / "pipeline.db", clock)
    runner = Runner(queue, {**default_stages, **(stages or {})}, config, logger, clock, state_dir)
    return runner, publisher
