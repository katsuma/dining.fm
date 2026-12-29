"""How loudly each person speaks at every moment of the published episode, from the raw tracks."""

import numpy as np

from autocut import audio, units
from autocut.audio import HOP

LEVEL_RATE = 16000
NOTHING = -60.0  # dB; where the episode has something else than the raw tracks, such as music
SPEECH = -22.0   # dB below a speaker's loud speech
BLEED = 15.0     # dB; the other speaker's voice is about 28 dB lower than on their own microphone
GAP, BLIP = 0.35, 0.08  # seconds; pauses to bridge, and sounds too short to be speech
EASE = 0.18      # seconds; sigma of the start and end of the movement
SYLLABLE, PHRASE = 0.04, 0.15  # seconds; what the mouth and the head follow


def levels(track_paths):
    """Level of both microphones in dB, relative to each speaker's loud speech, in raw time."""
    return np.array(audio.same_length(units.relative_pair(
        [audio.envelope(audio.load(p, LEVEL_RATE), LEVEL_RATE) for p in track_paths]), -100.0))


def aired(raw, pieces, starts, start, end):
    """The same between two seconds of the episode; `pieces` and `starts` as truth.recover() returns them."""
    first, size = round(start / HOP), round((end - start) / HOP)
    out = np.full((2, size), NOTHING)
    for (a, b), at in zip(pieces, starts):
        i = np.arange(max(0, round(at / HOP) - first), min(size, round((at + b - a) / HOP) - first))
        if len(i):
            out[:, i] = raw[:, np.clip(np.round((i + first) + (a - at) / HOP).astype(int), 0, raw.shape[1] - 1)]
    return out


def blur(x, seconds):
    """Gaussian smoothing, which unlike a filter that only looks back adds no delay."""
    n = int(np.ceil(4 * seconds / HOP))
    kernel = np.exp(-0.5 * (np.arange(-n, n + 1) * HOP / seconds) ** 2)
    return np.convolve(np.pad(x, n, mode="edge"), kernel / kernel.sum(), "valid")


def runs(mask):
    edges = np.flatnonzero(np.diff(np.r_[0, mask.astype(int), 0]))
    return list(zip(edges[::2], edges[1::2]))


def speaking(level, other, gap=GAP):
    """Whether this person speaks, per HOP. Both may at once."""
    own = (level > SPEECH) & (level > other - BLEED)
    for a, b in runs(~own):
        if 0 < a and b < len(own) and (b - a) * HOP < gap:
            own[a:b] = True
    for a, b in runs(own):
        if (b - a) * HOP < BLIP:
            own[a:b] = False
    return own


def follow(level, other, gap=GAP):
    """{active, mouth, stress}, each 0 to about 1 per HOP: whether to move at all, how wide the mouth is, and
    how much weight is on what is being said."""
    own = speaking(level, other, gap)
    heard = np.where(own & (level > other - BLEED), 10 ** (level / 10), 0.0)
    loud = lambda seconds: 10 * np.log10(blur(heard, seconds) + 1e-6)
    return {"own": own, "active": blur(own.astype(float), EASE),
            "mouth": np.clip((loud(SYLLABLE) + 17) / 17, 0, 1.25),
            "stress": np.clip((loud(PHRASE) + 18) / 18, 0, 1.1)}


def at_frames(track, fps, frames):
    return np.interp(np.arange(frames) / fps, (np.arange(len(track)) + 0.5) * HOP, track)
