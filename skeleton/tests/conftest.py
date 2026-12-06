import io
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from video_pipeline.clock import SimClock  # noqa: E402
from video_pipeline.config import PipelineConfig  # noqa: E402
from video_pipeline.logs import JsonLogger  # noqa: E402
from video_pipeline.retry import RetryPolicy  # noqa: E402
from video_pipeline.wiring import build_runner  # noqa: E402

START = "2026-12-07T08:00:00+00:00"  # a Monday


class Env:
    def __init__(self, tmp_path, faults=None, stages=None, config=None, start=START):
        self.state_dir = tmp_path / "state"
        self.clock = SimClock(start)
        self.stream = io.StringIO()
        self.logger = JsonLogger(self.clock, self.stream)
        self.config = config or PipelineConfig(retry=RetryPolicy(max_attempts=4, base_delay_s=2.0))
        self.faults = faults
        self.stages = stages
        self.open()

    def open(self):
        """(Re)open the runner on the same state dir, like a fresh process would."""
        self.runner, self.publisher = build_runner(self.state_dir, self.clock, self.logger, self.config,
                                                   self.faults, self.stages)
        self.queue = self.runner.queue

    def events(self, name=None):
        return [r for r in self.logger.records if name is None or r["event"] == name]


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


@pytest.fixture
def make_env(tmp_path):
    def factory(**kwargs):
        return Env(tmp_path, **kwargs)
    return factory
