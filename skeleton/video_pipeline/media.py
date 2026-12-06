"""Small media helpers built on the standard library only.

* WAV generation (deterministic sine) and measurement via the `wave` module.
* Synthetic frame lists and the run-length helpers behind the black-frame and
  freeze gates.
"""
from __future__ import annotations

import math
import os
import struct
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

SAMPLE_RATE = 8000
FLOOR_DBFS = -120.0


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write via a temp file and rename, so a crash never leaves a half file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def atomic_write_text(path: Path, text: str) -> None:
    atomic_write_bytes(path, text.encode("utf-8"))


# ---------------------------------------------------------------- audio

def write_sine_wav(path: Path, duration_s: float, freq_hz: float = 220.0,
                   amplitude: float = 0.2, sample_rate: int = SAMPLE_RATE) -> None:
    """16-bit mono sine wave. Same arguments always give the same bytes."""
    n = int(round(duration_s * sample_rate))
    peak = int(max(-1.0, min(1.0, amplitude)) * 32767)
    samples = [int(round(peak * math.sin(2 * math.pi * freq_hz * i / sample_rate))) for i in range(n)]
    frames = struct.pack("<%dh" % n, *samples)
    tmp = path.with_name(path.name + ".tmp")
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(frames)
    os.replace(tmp, path)


@dataclass(frozen=True)
class WavStats:
    duration_s: float
    sample_rate: int
    channels: int
    rms_dbfs: float
    peak_dbfs: float


def _dbfs(value: float) -> float:
    if value <= 0:
        return FLOOR_DBFS
    return max(FLOOR_DBFS, 20.0 * math.log10(value))


def read_wav_stats(path: Path) -> WavStats:
    """Measure duration, RMS level and peak level of a 16-bit PCM WAV.

    This is RMS in dBFS, not LUFS: there is no K-weighting and no gating.
    It is enough to catch silence, clipping and wildly wrong levels.
    """
    with wave.open(str(path), "rb") as w:
        if w.getsampwidth() != 2:
            raise ValueError("only 16-bit PCM is supported")
        channels = w.getnchannels()
        rate = w.getframerate()
        nframes = w.getnframes()
        raw = w.readframes(nframes)
    count = len(raw) // 2
    if count == 0:
        return WavStats(0.0, rate, channels, FLOOR_DBFS, FLOOR_DBFS)
    values = struct.unpack("<%dh" % count, raw)
    peak = max(abs(v) for v in values) / 32768.0
    rms = math.sqrt(sum(v * v for v in values) / count) / 32768.0
    return WavStats(nframes / rate, rate, channels, _dbfs(rms), _dbfs(peak))


# ---------------------------------------------------------------- frames

Frame = Sequence[int]  # a tiny grayscale image, flattened, values 0..255


def mean_luma(frame: Frame) -> float:
    return sum(frame) / len(frame)


def frame_diff(a: Frame, b: Frame) -> float:
    """Mean absolute pixel difference between two frames."""
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


def longest_black_run(frames: Sequence[Frame], luma_threshold: float = 12.0) -> int:
    """Longest stretch of consecutive frames whose mean luma is below the threshold."""
    best = cur = 0
    for f in frames:
        cur = cur + 1 if mean_luma(f) < luma_threshold else 0
        best = max(best, cur)
    return best


def longest_freeze_run(frames: Sequence[Frame], diff_epsilon: float = 0.5) -> int:
    """Longest stretch of frames that are all near-identical to their predecessor.
    A run of N frozen frames counts N, so two identical frames give 2."""
    if not frames:
        return 0
    best = cur = 1
    for prev, nxt in zip(frames, frames[1:]):
        cur = cur + 1 if frame_diff(prev, nxt) <= diff_epsilon else 1
        best = max(best, cur)
    return best


def synthetic_frames(count: int, size: int = 4, seed: int = 0) -> list[list[int]]:
    """Deterministic, always-changing gradient frames (size x size)."""
    frames = []
    for i in range(count):
        frames.append([40 + (seed + 7 * i + 13 * x + 5 * y) % 180 for y in range(size) for x in range(size)])
    return frames
