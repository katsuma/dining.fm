"""Local transcription (mlx-whisper) with word timestamps, cached on disk."""

import json
import sys
from contextlib import contextmanager
from types import SimpleNamespace

import numpy as np

import progress

from . import audio

RATE = 16000
MODEL = "mlx-community/whisper-large-v3-mlx"
# Whisper tends to drop fillers; a prompt full of them makes it keep more.
PROMPT = "えーと、あのー、なんか、そのー、うーん、えっと、まあ、で、あの、あ、はいはい、うん。"


def mix(tracks):
    """Sum of the tracks at similar loudness; a silent one adds nothing."""
    scaled = []
    for x in tracks:
        size = np.abs(x)
        scaled.append(x / (np.percentile(size, 99) or size.max() or 1))
    total = sum(audio.same_length(scaled))
    return (total / (np.abs(total).max() or 1)).astype(np.float32)


class _Bar:
    """Stands in for the progress bar of mlx-whisper, which counts frames of 10 ms and is off by default."""

    def __init__(self, total=0, **_):
        progress.expect(total / 100, unit=progress.CLOCK)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def update(self, frames):
        progress.advance(frames / 100)


@contextmanager
def _followed():
    """Learn how far mlx-whisper is. Nothing that it computes depends on its progress bar."""
    module = sys.modules.get("mlx_whisper.transcribe")  # the attribute of that name is the function
    if not hasattr(module, "tqdm"):
        yield
        return
    before, module.tqdm = module.tqdm, SimpleNamespace(tqdm=_Bar)
    try:
        yield
    finally:
        module.tqdm = before


def transcribe(track_paths, cache_file):
    """Return [{start, end, text, p}] in raw seconds."""
    if audio.is_cached(cache_file, track_paths):
        progress.cached()
        return json.loads(cache_file.read_text())

    import mlx_whisper  # slow import, only needed on a cache miss

    progress.expect(None, "準備")  # reading the audio and the model; the bar takes over from there
    with _followed():
        result = mlx_whisper.transcribe(
            mix(audio.load(path, RATE) for path in track_paths), path_or_hf_repo=MODEL, language="ja", word_timestamps=True,
            condition_on_previous_text=False, initial_prompt=PROMPT)
    words = [
        {"start": round(float(w["start"]), 3), "end": round(float(w["end"]), 3),
         "text": w["word"], "p": round(float(w["probability"]), 3), "seg": i}
        for i, s in enumerate(result["segments"]) for w in s["words"]]
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache_file.with_suffix(".tmp")
    tmp.write_text(json.dumps(words, ensure_ascii=False))
    tmp.rename(cache_file)
    return words
