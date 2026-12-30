import wave
from pathlib import Path

import pytest

from speech import filler


def make_wav(path: Path, seconds: float = 0.5, rate: int = 24000) -> Path:
    with wave.open(str(path), "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(rate)
        wav_file.writeframes(b"\x00\x00" * int(rate * seconds))
    return path


@pytest.fixture
def played(monkeypatch):
    calls = []
    monkeypatch.setattr(filler.winsound, "PlaySound", lambda sound, flags: calls.append((sound, flags)))
    monkeypatch.setattr(filler, "_ends_at", 0.0)
    return calls


def test_no_filler_files_means_no_playback(played, tmp_path, monkeypatch):
    monkeypatch.setattr(filler.settings, "filler_dir", tmp_path / "missing")
    assert filler.play_filler() is False
    assert played == []


def test_filler_plays_asynchronously_with_path_as_data(played, tmp_path, monkeypatch):
    target = make_wav(tmp_path / "it's a $test `filler`.wav")
    monkeypatch.setattr(filler.settings, "filler_dir", tmp_path)

    assert filler.play_filler() is True

    sound, flags = played[0]
    assert sound == str(target.resolve())
    assert flags & filler.winsound.SND_ASYNC
    assert flags & filler.winsound.SND_FILENAME


def test_wait_sleeps_only_for_the_remaining_filler_time(played, tmp_path, monkeypatch):
    make_wav(tmp_path / "a.wav", seconds=1.0)
    monkeypatch.setattr(filler.settings, "filler_dir", tmp_path)
    clock = {"now": 100.0}
    slept = []
    monkeypatch.setattr(filler.time, "monotonic", lambda: clock["now"])
    monkeypatch.setattr(filler.time, "sleep", slept.append)

    filler.play_filler()
    clock["now"] += 0.4
    filler.wait_for_filler()
    assert slept == [pytest.approx(0.6)]

    clock["now"] += 5
    filler.wait_for_filler()
    assert len(slept) == 1  # filler khatam: ab koi intezar nahi


def test_playback_failure_is_contained(tmp_path, monkeypatch):
    make_wav(tmp_path / "a.wav")
    monkeypatch.setattr(filler.settings, "filler_dir", tmp_path)

    def fail(sound, flags):
        raise RuntimeError("Failed to play sound")

    monkeypatch.setattr(filler.winsound, "PlaySound", fail)
    assert filler.play_filler() is False