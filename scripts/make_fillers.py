"""Filler WAV files ek baar generate karo (configured TTS voice mein).

Run: python -m scripts.make_fillers
Voice ya TTS model badle toh dobara chalao. Har phrase ek TTS call hai.
"""
from pathlib import Path

from core.config import settings
from speech import audio, tts


def main() -> int:
    folder = Path(settings.filler_dir)
    folder.mkdir(parents=True, exist_ok=True)
    failures = 0

    for index, phrase in enumerate(settings.filler_phrases, start=1):
        result = tts.generate_tts(final_content=phrase)
        if not result.success:
            print(f"FAIL {phrase!r}: {result.error}")
            failures += 1
            continue
        path = audio.write_wav(folder / f"filler_{index}.wav", result.audio_data)
        print(f"wrote {path} ({len(result.audio_data)} bytes) for {phrase!r}")

    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())