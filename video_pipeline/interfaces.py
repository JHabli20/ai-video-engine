"""Seams for the things that are normally paid services. Each one is a Protocol,
so any object with the right method works; nothing here imports a vendor SDK."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class ResearchNotes:
    topic: str
    points: list[str]
    source_labels: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Script:
    title: str
    lines: list[str]

    @property
    def text(self) -> str:
        return " ".join(self.lines)


@dataclass(frozen=True)
class VoiceResult:
    path: Path
    duration_s: float


@dataclass(frozen=True)
class RenderResult:
    video_path: Path        # the deliverable (a text storyboard in the fake adapter)
    frames_path: Path       # tiny synthetic frame list used by the frame gates
    duration_s: float


@dataclass(frozen=True)
class PostReceipt:
    post_id: str
    platform: str
    duplicate: bool = False


class Researcher(Protocol):
    def research(self, topic: str) -> ResearchNotes: ...


class ScriptWriter(Protocol):
    def write(self, topic: str, notes: ResearchNotes) -> Script: ...


class VoiceService(Protocol):
    def synthesize(self, text: str, out_path: Path) -> VoiceResult: ...


class Transcriber(Protocol):
    def transcribe(self, audio_path: Path, script: Script) -> str: ...


class RenderService(Protocol):
    def render(self, script: Script, audio_path: Path, out_dir: Path) -> RenderResult: ...


class Publisher(Protocol):
    def publish(self, platform: str, video_path: Path, caption: str, idempotency_key: str) -> PostReceipt: ...
