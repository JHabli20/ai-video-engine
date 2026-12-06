"""Quality gates. Each gate is a small pure function over measured data, so a gate
can be tested without any stage, queue or service around it."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Callable, Sequence

from .config import GateConfig
from .media import Frame, WavStats, longest_black_run, longest_freeze_run


@dataclass(frozen=True)
class GateInput:
    script_text: str
    transcript: str
    wav: WavStats
    render_duration_s: float
    frames: Sequence[Frame]
    fps: float


@dataclass(frozen=True)
class GateResult:
    name: str
    passed: bool
    detail: str

    def as_dict(self) -> dict:
        return asdict(self)


def _contains_phrase(text: str, phrase: str) -> bool:
    pattern = r"(?<!\w)" + r"\s+".join(re.escape(p) for p in phrase.split()) + r"(?!\w)"
    return re.search(pattern, text, flags=re.IGNORECASE) is not None


def duration_window(cfg: GateConfig, g: GateInput) -> GateResult:
    d = g.wav.duration_s
    drift = abs(d - g.render_duration_s)
    if not cfg.min_duration_s <= d <= cfg.max_duration_s:
        return GateResult("duration_window", False,
                          f"audio is {d:.1f}s, allowed {cfg.min_duration_s:g}-{cfg.max_duration_s:g}s")
    if drift > cfg.render_duration_tolerance_s:
        return GateResult("duration_window", False,
                          f"audio {d:.1f}s and render {g.render_duration_s:.1f}s differ by {drift:.1f}s")
    return GateResult("duration_window", True, f"{d:.1f}s within {cfg.min_duration_s:g}-{cfg.max_duration_s:g}s")


def loudness(cfg: GateConfig, g: GateInput) -> GateResult:
    rms, peak = g.wav.rms_dbfs, g.wav.peak_dbfs
    if peak > cfg.peak_max_dbfs:
        return GateResult("loudness", False, f"peak {peak:.1f} dBFS is above {cfg.peak_max_dbfs:g} (clipping risk)")
    if not cfg.rms_min_dbfs <= rms <= cfg.rms_max_dbfs:
        return GateResult("loudness", False,
                          f"rms {rms:.1f} dBFS outside {cfg.rms_min_dbfs:g}..{cfg.rms_max_dbfs:g}")
    return GateResult("loudness", True, f"rms {rms:.1f} dBFS, peak {peak:.1f} dBFS")


def brand_words(cfg: GateConfig, g: GateInput) -> GateResult:
    missing = [w for w in cfg.brand_words if not _contains_phrase(g.transcript, w)]
    if missing:
        return GateResult("brand_words", False, "missing from transcript: " + ", ".join(missing))
    return GateResult("brand_words", True, "all required brand words present")


def banned_words(cfg: GateConfig, g: GateInput) -> GateResult:
    hits = sorted({w for w in cfg.banned_words if _contains_phrase(g.script_text, w) or _contains_phrase(g.transcript, w)})
    if hits:
        return GateResult("banned_words", False, "found: " + ", ".join(hits))
    return GateResult("banned_words", True, f"none of {len(cfg.banned_words)} banned phrases found")


def black_frames(cfg: GateConfig, g: GateInput) -> GateResult:
    run = longest_black_run(g.frames, cfg.black_luma_threshold)
    limit = int(cfg.max_black_seconds * g.fps)
    if run > limit:
        return GateResult("black_frames", False, f"{run} consecutive black frames, limit {limit}")
    return GateResult("black_frames", True, f"longest black run {run} frames, limit {limit}")


def freeze_frames(cfg: GateConfig, g: GateInput) -> GateResult:
    run = longest_freeze_run(g.frames, cfg.freeze_diff_epsilon)
    limit = int(cfg.max_freeze_seconds * g.fps)
    if run > limit:
        return GateResult("freeze_frames", False, f"{run} consecutive frozen frames, limit {limit}")
    return GateResult("freeze_frames", True, f"longest frozen run {run} frames, limit {limit}")


GateFn = Callable[[GateConfig, GateInput], GateResult]

ALL_GATES: tuple[GateFn, ...] = (duration_window, loudness, brand_words, banned_words, black_frames, freeze_frames)


def run_gates(cfg: GateConfig, g: GateInput, gates: Sequence[GateFn] = ALL_GATES) -> list[GateResult]:
    """Run every gate (no short-circuit) so the report shows all problems at once."""
    return [gate(cfg, g) for gate in gates]
