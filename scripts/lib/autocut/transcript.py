"""Local transcription (mlx-whisper) with word timestamps, cached on disk."""

import json

import numpy as np

from . import audio

RATE = 16000
MODEL = "mlx-community/whisper-large-v3-mlx"
# Whisper tends to drop fillers; a prompt full of them makes it keep more.
PROMPT = "えーと、あのー、なんか、そのー、うーん、えっと、まあ、で、あの、あ、はいはい、うん。"


def transcribe(track_paths, cache_file):
    """Return [{start, end, text, p}] in raw seconds."""
    if cache_file.exists():
        return json.loads(cache_file.read_text())

    import mlx_whisper  # slow import, only needed on a cache miss

    mix = None
    for path in track_paths:
        x = audio.load(path, RATE)
        x = x / np.percentile(np.abs(x), 99)
        mix = x if mix is None else mix[: len(x)] + x[: len(mix)]
    mix = (mix / np.abs(mix).max()).astype(np.float32)

    result = mlx_whisper.transcribe(
        mix, path_or_hf_repo=MODEL, language="ja", word_timestamps=True,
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
