import pytest

from video_pipeline.config import GateConfig
from video_pipeline.gates import (GateInput, banned_words, black_frames, brand_words, duration_window,
                                  freeze_frames, loudness, run_gates)
from video_pipeline.media import WavStats, synthetic_frames

CFG = GateConfig()


def make_input(**over):
    base = dict(script_text="Hello from Example Brand today.", transcript="Hello from Example Brand today.",
                wav=WavStats(30.0, 16000, 1, -17.0, -14.0), render_duration_s=30.0,
                frames=synthetic_frames(120), fps=4)
    base.update(over)
    return GateInput(**base)


def test_all_gates_pass_on_good_input():
    results = run_gates(CFG, make_input())
    assert [r.name for r in results] == ["duration_window", "loudness", "brand_words", "banned_words",
                                         "black_frames", "freeze_frames"]
    assert all(r.passed for r in results)


@pytest.mark.parametrize("seconds", [5.0, 14.9, 60.1, 120.0])
def test_duration_outside_window_fails(seconds):
    gi = make_input(wav=WavStats(seconds, 16000, 1, -17, -14), render_duration_s=seconds)
    assert not duration_window(CFG, gi).passed


@pytest.mark.parametrize("seconds", [15.0, 30.0, 60.0])
def test_duration_inside_window_passes(seconds):
    gi = make_input(wav=WavStats(seconds, 16000, 1, -17, -14), render_duration_s=seconds)
    assert duration_window(CFG, gi).passed


def test_audio_and_render_drift_fails():
    assert not duration_window(CFG, make_input(render_duration_s=33.0)).passed


def test_loudness_too_quiet_fails():
    assert not loudness(CFG, make_input(wav=WavStats(30, 16000, 1, -40.0, -30.0))).passed


def test_loudness_too_loud_fails():
    assert not loudness(CFG, make_input(wav=WavStats(30, 16000, 1, -8.0, -3.0))).passed


def test_peak_clipping_fails_even_when_rms_is_fine():
    result = loudness(CFG, make_input(wav=WavStats(30, 16000, 1, -15.0, -0.2)))
    assert not result.passed and "peak" in result.detail


def test_brand_word_missing_fails():
    assert not brand_words(CFG, make_input(transcript="Hello there.")).passed


def test_brand_word_is_case_insensitive_and_whole_phrase():
    assert brand_words(CFG, make_input(transcript="hello from EXAMPLE   brand")).passed
    assert not brand_words(CFG, make_input(transcript="hello from Example Brandy")).passed


def test_banned_phrase_in_script_fails():
    assert not banned_words(CFG, make_input(script_text="This is guaranteed to work. Example Brand")).passed


def test_banned_phrase_in_transcript_only_still_fails():
    assert not banned_words(CFG, make_input(transcript="a miracle, from Example Brand")).passed


def test_banned_word_inside_other_word_is_not_a_hit():
    assert banned_words(CFG, make_input(script_text="We are not guaranteeing anything.")).passed


def test_multi_word_banned_phrase():
    assert not banned_words(CFG, make_input(script_text="Learn to GET RICH QUICK now")).passed


def test_black_frame_run_over_limit_fails():
    frames = synthetic_frames(120)
    for i in range(50, 55):
        frames[i] = [0] * 16
    assert not black_frames(CFG, make_input(frames=frames)).passed


def test_short_black_flash_within_limit_passes():
    frames = synthetic_frames(120)
    for i in range(50, 52):
        frames[i] = [0] * 16
    assert black_frames(CFG, make_input(frames=frames)).passed


def test_freeze_over_limit_fails_and_short_hold_passes():
    frames = synthetic_frames(120)
    for i in range(41, 51):
        frames[i] = list(frames[40])
    assert not freeze_frames(CFG, make_input(frames=frames)).passed
    frames = synthetic_frames(120)
    for i in range(41, 44):
        frames[i] = list(frames[40])
    assert freeze_frames(CFG, make_input(frames=frames)).passed


def test_run_gates_reports_every_failure_not_just_the_first():
    gi = make_input(transcript="nothing here", script_text="guaranteed",
                    wav=WavStats(30, 16000, 1, -40, -30))
    failed = [r.name for r in run_gates(CFG, gi) if not r.passed]
    assert failed == ["loudness", "brand_words", "banned_words"]
