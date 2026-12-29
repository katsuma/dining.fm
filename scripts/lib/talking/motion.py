"""Poses for every frame, from how each person speaks."""

import numpy as np

from . import voice

SWAY = 0.36   # Hz; how often the body goes from side to side
SMALL = 0.83  # Hz; a second, smaller movement of the head, so that it does not look mechanical


def poses(heard, other, fps, frames, towards, seed=0.0):
    """([pose per frame], mouth opening per frame). They lean `towards` 1, the right, or -1, the left, more than
    the other way: to each other, and away from the confetti beside them."""
    v = {k: voice.at_frames(x, fps, frames) for k, x in voice.follow(heard, other).items()}
    active, stress = v["active"], v["stress"] * v["active"]
    # Time only passes for someone while they speak: they go on where they stopped, and rest in between.
    clock = np.cumsum(active) / fps
    slow, small = (2 * np.pi * (f * clock + seed) for f in (SWAY, SMALL))
    lean = active * (2.2 * np.sin(slow) + 0.9 * towards)
    tilt = active * (1.6 * np.sin(slow + 0.5) + 0.6 * np.sin(small) + 0.6 * towards)
    out = [dict(zip(("lean", "lift", "tilt", "nod", "wave"), map(float, p))) for p in zip(
        lean, 1.8 * stress, tilt, 1.8 * stress, 5.0 * stress * np.sin(small + 1))]
    return out, v["mouth"] ** 0.7 * np.clip(active * 1.5, 0, 1)
