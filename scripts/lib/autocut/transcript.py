"""Local transcription (mlx-whisper) with word timestamps, cached on disk."""

import json

import numpy as np

from . import audio

RATE = 16000
MODEL = "mlx-community/whisper-large-v3-mlx"
# Whisper tends to drop fillers; a prompt full of them makes it keep more.
PROMPT = "えーと、あのー、なんか、そのー、うーん、えっと、まあ、で、あの、あ、はいはい、うん。"


def mix(tracks):
    """Sum of the tracks at similar loudness; a silent one adds nothing."""
    total = None
    for x in tracks:
        size = np.abs(x)
        x = x / (np.percentile(size, 99) or size.max() or 1)
        total = x if total is None else total[: len(x)] + x[: len(total)]
    return (total / (np.abs(total).max() or 1)).astype(np.float32)


def transcribe(track_paths, cache_file):
    """Return [{start, end, text, p}] in raw seconds."""
    if audio.is_cached(cache_file, track_paths):
        return json.loads(cache_file.read_text())

    import mlx_whisper  # slow import, only needed on a cache miss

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
