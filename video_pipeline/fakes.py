"""Deterministic offline stand-ins for the paid services, plus fault injection.

Nothing here talks to a network. The voice is a sine wave sized from the word
count, the render is a text storyboard plus a tiny synthetic frame list, and the
publisher appends to a local JSON lines file.
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from .errors import PermanentError, SimulatedCrash, TransientError
from .interfaces import PostReceipt, RenderResult, ResearchNotes, Script, VoiceResult
from .media import atomic_write_text, synthetic_frames, write_sine_wav

BRAND = "Example Brand"
FPS = 4


@dataclass
class Faults:
    """What to break, for demos and tests. Counters are consumed as faults fire."""
    transient: dict[str, int] = field(default_factory=dict)   # stage -> times to fail with TransientError
    permanent: set[str] = field(default_factory=set)           # stage -> always PermanentError
    crash_during: str | None = None                            # stage -> die mid-run, once
    crash_mode: str = "raise"                                  # "raise" (tests) or "exit" (real process kill)
    loud: bool = False          # voice at near full scale: loudness gate fails
    banned: bool = False        # script contains a banned phrase
    no_brand: bool = False      # script omits the brand name
    short: bool = False         # script too short: duration gate fails
    black: int = 0              # consecutive black frames to insert
    freeze: int = 0             # consecutive frozen frames to insert
    crash_marker: Path | None = None  # makes a crash fire once across processes

    def hit(self, stage: str) -> None:
        if self.crash_during == stage and not (self.crash_marker and self.crash_marker.exists()):
            if self.crash_marker:
                self.crash_marker.parent.mkdir(parents=True, exist_ok=True)
                self.crash_marker.write_text("crashed once\n")
            self.crash_during = None
            if self.crash_mode == "exit":
                os._exit(137)
            raise SimulatedCrash(stage)
        if stage in self.permanent:
            raise PermanentError(f"injected permanent failure in {stage}")
        if self.transient.get(stage, 0) > 0:
            self.transient[stage] -= 1
            raise TransientError(f"injected transient failure in {stage}")

    @classmethod
    def parse(cls, specs: list[str], marker: Path | None = None) -> "Faults":
        """Parse CLI specs: fail:STAGE:N, perm:STAGE, crash:STAGE, loud, banned, nobrand, short, black:N, freeze:N."""
        f = cls(crash_mode="exit", crash_marker=marker)
        for spec in specs:
            kind, *rest = spec.split(":")
            if kind == "fail":
                f.transient[rest[0]] = int(rest[1])
            elif kind == "perm":
                f.permanent.add(rest[0])
            elif kind == "crash":
                f.crash_during = rest[0]
            elif kind in ("black", "freeze"):
                setattr(f, kind, int(rest[0]))
            elif kind in ("loud", "banned", "short"):
                setattr(f, kind, True)
            elif kind == "nobrand":
                f.no_brand = True
            else:
                raise ValueError(f"unknown fault {spec!r}")
        return f


class FakeResearcher:
    def __init__(self, faults: Faults | None = None):
        self.faults = faults or Faults()

    def research(self, topic: str) -> ResearchNotes:
        self.faults.hit("research")
        points = [
            f"Why {topic} matters to someone seeing it for the first time",
            f"Three common mistakes people make with {topic}",
            f"One small habit that makes {topic} easier",
            f"A short checklist to review {topic}",
        ]
        return ResearchNotes(topic, points, ["notes/placeholder-1", "notes/placeholder-2"])


class FakeScriptWriter:
    def __init__(self, faults: Faults | None = None):
        self.faults = faults or Faults()

    def write(self, topic: str, notes: ResearchNotes) -> Script:
        self.faults.hit("script")
        brand = "" if self.faults.no_brand else f" with {BRAND}"
        lines = [f"Today we are talking about {topic}{brand}.",
                 "Stay with me for a minute because this is simpler than it looks."]
        if not self.faults.short:
            lines += [
                f"First, {notes.points[0].lower()}.",
                f"Second, {notes.points[1].lower()}.",
                f"Third, {notes.points[2].lower()}.",
                f"Finally, {notes.points[3].lower()}.",
                "That is the whole idea, so try it today with whatever you have.",
                "If this helped, save it and send it to a friend.",
            ]
        if self.faults.banned:
            lines.append("This approach is guaranteed to work.")
        return Script(title=f"{topic.strip().capitalize()}: a short guide", lines=lines)


class FakeVoice:
    def __init__(self, faults: Faults | None = None, words_per_second: float = 2.5):
        self.faults = faults or Faults()
        self.wps = words_per_second

    def synthesize(self, text: str, out_path: Path) -> VoiceResult:
        self.faults.hit("voice")
        duration = max(1.0, len(text.split()) / self.wps)
        write_sine_wav(out_path, duration, amplitude=0.98 if self.faults.loud else 0.2)
        return VoiceResult(out_path, duration)


class FakeTranscriber:
    """A real transcriber would run speech recognition on the audio. The stub returns the
    script text, which is what a perfect recognizer would hear."""

    def transcribe(self, audio_path: Path, script: Script) -> str:
        return script.text


class FakeRenderer:
    def __init__(self, faults: Faults | None = None):
        self.faults = faults or Faults()

    def render(self, script: Script, audio_path: Path, out_dir: Path) -> RenderResult:
        self.faults.hit("render")
        import wave
        with wave.open(str(audio_path), "rb") as w:
            duration = w.getnframes() / w.getframerate()
        per_scene = duration / len(script.lines)
        board = [f"STORYBOARD: {script.title}", ""]
        for i, line in enumerate(script.lines):
            board.append(f"SCENE {i + 1}  {i * per_scene:5.1f}s - {(i + 1) * per_scene:5.1f}s  |  {line}")
        video = out_dir / "storyboard.txt"
        atomic_write_text(video, "\n".join(board) + "\n")
        frames = synthetic_frames(int(round(duration * FPS)))
        mid = len(frames) // 2
        for i in range(self.faults.black):
            frames[mid + i] = [0] * len(frames[0])
        for i in range(1, self.faults.freeze + 1):
            frames[mid + i] = list(frames[mid])
        fpath = out_dir / "frames.json"
        atomic_write_text(fpath, json.dumps({"fps": FPS, "frames": frames}))
        return RenderResult(video, fpath, len(frames) / FPS)


class FakePublisher:
    """Appends to a JSON lines file. Honors the idempotency key the way a well-behaved
    remote API would: the same key returns the first receipt and posts nothing new."""

    def __init__(self, path: Path, faults: Faults | None = None):
        self.path = path
        self.faults = faults or Faults()
        self.calls = 0

    def _existing(self) -> dict[str, dict]:
        if not self.path.exists():
            return {}
        rows = [json.loads(line) for line in self.path.read_text().splitlines() if line.strip()]
        return {r["idempotency_key"]: r for r in rows}

    def publish(self, platform: str, video_path: Path, caption: str, idempotency_key: str) -> PostReceipt:
        self.calls += 1
        self.faults.hit("publish")
        seen = self._existing()
        if idempotency_key in seen:
            return PostReceipt(seen[idempotency_key]["post_id"], platform, duplicate=True)
        post_id = "fake-" + hashlib.sha1(idempotency_key.encode()).hexdigest()[:10]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a") as fh:
            fh.write(json.dumps({"idempotency_key": idempotency_key, "platform": platform, "post_id": post_id,
                                 "caption": caption, "video": video_path.name}) + "\n")
        return PostReceipt(post_id, platform)
