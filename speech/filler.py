"""Short spoken fillers ("let me check") played while a slow tool runs.

Pre-generated WAV files (scripts/make_fillers.py), played asynchronously by the OS, so no
TTS call and no thread are needed while the tool and the next LLM call are running.
"""
# Filler ka output db me persist nahi hota and context me inject bhi nai hota, ye bas ui/display hai tool calling latency wrapper type.
import logging
import random
import time
import wave
import winsound
from pathlib import Path

from core.config import settings

logger = logging.getLogger(__name__)

_ends_at = 0.0  # monotonic time jab tak filler bajta rahega


def _duration_seconds(path: Path) -> float:
    with wave.open(str(path), "rb") as wav_file:
        return wav_file.getnframes() / wav_file.getframerate()


def play_filler() -> bool:
    """Random filler ko background mein bajao. True agar bajna shuru hua."""
    global _ends_at

    folder = Path(settings.filler_dir)
    files = sorted(folder.glob("*.wav")) if folder.is_dir() else []
    if not files:
        logger.warning("No filler audio in %s (run: python -m scripts.make_fillers)", folder)
        return False

    path = random.choice(files)
    try:
        duration = _duration_seconds(path)
        winsound.PlaySound(
            str(path.resolve()),  # path data ki tarah jaata hai, shell mein nahi
            winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT,
        )
    except (OSError, RuntimeError, wave.Error):
        logger.warning("Filler playback failed", exc_info=True)
        return False

    _ends_at = time.monotonic() + duration
    return True


def wait_for_filler() -> None:
    """Asli jawab ki awaaz filler ko beech mein na kaate."""
    remaining = _ends_at - time.monotonic()
    if remaining > 0:
        time.sleep(remaining)