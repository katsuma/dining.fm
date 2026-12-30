"""Literal kana transcription of each track with a CTC model, cached on disk.

Whisper cleans speech up: it drops fillers and stretches the next word over
them. A CTC model has no such habit, so it shows what was actually uttered and
when (20 ms frames), which is what filler detection and cut placement need.
"""

import json

import numpy as np

import progress

from . import audio

RATE = 16000
MODEL = "vumichien/wav2vec2-large-xlsr-japanese-hiragana"
FRAME = 0.02
CHUNK, MARGIN = 20.0, 2.0  # seconds; margins are decoded but thrown away


def transcribe(track_paths, cache_file):
    """Return, per track, [[start, end, kana, confidence]] in raw seconds."""
    if audio.is_cached(cache_file, track_paths):
        progress.cached()
        return json.loads(cache_file.read_text())

    progress.expect(None, "準備")
    import torch
    from transformers import AutoFeatureExtractor, Wav2Vec2ForCTC
    from huggingface_hub import hf_hub_download

    device = "mps" if torch.backends.mps.is_available() else "cpu"
    # Public model: do not send whatever Hugging Face token is lying around.
    model = Wav2Vec2ForCTC.from_pretrained(MODEL, use_safetensors=True, token=False).to(device).eval()
    extractor = AutoFeatureExtractor.from_pretrained(MODEL, token=False)
    vocab = json.loads(open(hf_hub_download(MODEL, "vocab.json", token=False)).read())
    names = {i: c for c, i in vocab.items()}
    blank = model.config.pad_token_id

    tracks = []
    progress.expect(len(track_paths), unit=progress.SHARE)
    for n, path in enumerate(track_paths):
        x = audio.load(path, RATE)
        tokens = []
        for at in np.arange(0, len(x) / RATE, CHUNK):
            progress.at(n + at * RATE / len(x))
            lo = max(0, at - MARGIN)
            piece = x[int(lo * RATE): int((at + CHUNK + MARGIN) * RATE)]
            if len(piece) < RATE // 2:
                continue
            inputs = extractor(piece, sampling_rate=RATE, return_tensors="pt")
            with torch.no_grad():
                probs = model(inputs.input_values.to(device)).logits[0].softmax(-1)
            conf, ids = (v.cpu().numpy() for v in probs.max(-1))
            edges = np.flatnonzero(np.diff(ids)) + 1
            for i, j in zip(np.r_[0, edges], np.r_[edges, len(ids)]):
                start = lo + i * FRAME
                name = names.get(int(ids[i]), "")
                if ids[i] == blank or len(name) != 1 or name == "|" or not at <= start < at + CHUNK:
                    continue
                tokens.append([round(float(start), 2), round(float(lo + j * FRAME), 2),
                               name, round(float(conf[i:j].max()), 2)])
        tracks.append(tokens)
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache_file.with_suffix(".tmp")
    tmp.write_text(json.dumps(tracks, ensure_ascii=False))
    tmp.rename(cache_file)
    return tracks
