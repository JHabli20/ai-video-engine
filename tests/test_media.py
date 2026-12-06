import wave

import pytest

from video_pipeline.media import (longest_black_run, longest_freeze_run, mean_luma, read_wav_stats,
                                  synthetic_frames, write_sine_wav)


def test_wav_duration_matches_request(tmp_path):
    write_sine_wav(tmp_path / "a.wav", 2.0)
    assert read_wav_stats(tmp_path / "a.wav").duration_s == pytest.approx(2.0, abs=1e-3)


def test_sine_rms_is_amplitude_over_root_two(tmp_path):
    write_sine_wav(tmp_path / "a.wav", 1.0, amplitude=0.2)
    stats = read_wav_stats(tmp_path / "a.wav")
    assert stats.rms_dbfs == pytest.approx(-17.0, abs=0.1)   # 20*log10(0.2/sqrt 2)
    assert stats.peak_dbfs == pytest.approx(-14.0, abs=0.1)  # 20*log10(0.2)


def test_wav_is_deterministic(tmp_path):
    write_sine_wav(tmp_path / "a.wav", 0.5)
    write_sine_wav(tmp_path / "b.wav", 0.5)
    assert (tmp_path / "a.wav").read_bytes() == (tmp_path / "b.wav").read_bytes()


def test_wav_header_is_16bit_mono(tmp_path):
    write_sine_wav(tmp_path / "a.wav", 0.1)
    with wave.open(str(tmp_path / "a.wav")) as w:
        assert (w.getnchannels(), w.getsampwidth()) == (1, 2)


def test_silence_reads_as_floor(tmp_path):
    write_sine_wav(tmp_path / "s.wav", 0.5, amplitude=0.0)
    assert read_wav_stats(tmp_path / "s.wav").rms_dbfs == -120.0


def test_synthetic_frames_are_never_black_or_frozen():
    frames = synthetic_frames(40)
    assert longest_black_run(frames) == 0
    assert longest_freeze_run(frames) == 1
    assert mean_luma(frames[0]) > 12


def test_black_run_length_counts_consecutive_frames():
    frames = synthetic_frames(20)
    for i in range(5, 9):
        frames[i] = [0] * 16
    assert longest_black_run(frames) == 4


def test_freeze_run_counts_identical_neighbours():
    frames = synthetic_frames(20)
    for i in range(10, 14):
        frames[i] = list(frames[9])
    assert longest_freeze_run(frames) == 5
