"""Audio loading and level envelopes. Source files are only ever read."""

import subprocess
from pathlib import Path

import numpy as np

HOP = 0.01  # seconds per envelope frame


def is_cached(cache_file, sources):
    """Whether the cache exists and none of the audio files it was made from changed since."""
    return cache_file.exists() and all(
        Path(p).stat().st_mtime <= cache_file.stat().st_mtime for p in sources)


def duration_samples(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
         "stream=duration_ts,sample_rate,bits_per_raw_sample", "-of", "default=nw=1", str(path)],
        check=True, capture_output=True, text=True).stdout
    info = dict(line.split("=", 1) for line in out.split())
    return int(info["duration_ts"]), int(info["sample_rate"])


def load(path, rate):
    """Decode to mono float32."""
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-map", "0:a:0",
         "-ac", "1", "-ar", str(rate), "-f", "f32le", "-"],
        check=True, capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


def same_length(tracks, fill=0.0):
    """Extend the shorter tracks at the end, so that nothing on the longest one is lost."""
    size = max(map(len, tracks))
    return [np.pad(x, (0, size - len(x)), constant_values=fill) for x in tracks]


def envelope(x, rate):
    """RMS level in dB, one value per HOP."""
    n = int(rate * HOP)
    return 10 * np.log10((x[: len(x) // n * n].reshape(-1, n) ** 2).mean(1) + 1e-12)
