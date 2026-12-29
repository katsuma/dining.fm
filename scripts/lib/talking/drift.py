"""The loose things around the people, such as confetti, float slowly up and down all the time.

Each one is lifted off the white paper as it is and only moved vertically, by fractions of a pixel. Nothing
else in the picture changes.
"""

import math
import random

import numpy as np
from PIL import Image

RANGE = (3.0, 6.0)   # pixels of the illustration between the highest and the lowest position
PERIOD = (4.0, 9.0)  # seconds
CLEAR = 2            # pixels that stay free between a thing and whatever is above, below or beside it
STEPS = 32           # positions per pixel of the video; finer than can be seen
LARGE = 0.02         # share of the picture; anything larger is not a loose thing


class Attached(Exception):
    """Something that should float cannot be told from the rest."""


def _piece(ink, seed):
    """Mask of what is connected to the pixel (x, y)."""
    height, width = ink.shape
    x, y = seed
    if not (0 <= x < width and 0 <= y < height and ink[y, x]):
        raise Attached(f"{x},{y}")
    found, todo = {(y, x)}, [(y, x)]
    while todo:
        y, x = todo.pop()
        for q in ((y + j, x + i) for j in (-1, 0, 1) for i in (-1, 0, 1)):
            if q not in found and 0 <= q[0] < height and 0 <= q[1] < width and ink[q]:
                found.add(q)
                todo.append(q)
        if len(found) > LARGE * ink.size:
            raise Attached(f"{seed[0]},{seed[1]}")
    mask = np.zeros(ink.shape, bool)
    mask[tuple(np.array(list(found)).T)] = True
    return mask


def _spread(mask, up, down, aside=0):
    """The mask, with everything it covers when moved this many pixels."""
    out = mask.copy()
    for dy in range(-up, down + 1):
        for dx in range(-aside, aside + 1):
            out |= np.roll(mask, (dy, dx), (0, 1))
    return out


def _room(mask, others, most):
    """How far it can go both up and down, at most `most`, without coming close to the others."""
    if (_spread(mask, 0, 0, CLEAR) & others).any():
        return 0.0
    for far in range(1, math.ceil(most) + CLEAR + 1):
        if (_spread(mask, far, far, CLEAR) & others).any():
            return float(np.clip(far - 1 - CLEAR, 0, most))
    return most


def _evenly(low, high, n, chance):
    """n different values from low to high, in random order."""
    values = [low + (high - low) * k / max(n - 1, 1) for k in range(n)]
    chance.shuffle(values)
    return values


def lift(art, seeds):
    """(art without the things that float, [thing]). `seeds` has one pixel of each. The same input gives the
    same movement."""
    if not seeds:
        return art, []
    ink = art.min(2) < 255
    masks = [_piece(ink, seed) for seed in seeds]
    rest = art.copy()
    chance, n, things = random.Random(1), len(seeds), []
    for mask, span, period, phase in zip(masks, _evenly(*RANGE, n, chance), _evenly(*PERIOD, n, chance),
                                         _evenly(0, 1 - 1 / n, n, chance)):
        rest[mask] = 255
        # The others may come as near as they ever do.
        others = ink & ~mask
        for other in masks:
            if other is not mask:
                others |= _spread(other, math.ceil(RANGE[1] / 2), math.ceil(RANGE[1] / 2))
        alone = np.full_like(art, 255)
        alone[mask] = art[mask]
        ys, xs = np.nonzero(mask)
        things.append({"picture": Image.fromarray(alone), "reach": _room(mask, others, span / 2), "period": period,
                       "phase": phase, "box": (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)})
    return rest, things


def height(thing, seconds):
    """How far below its place in the illustration it is, in pixels of the illustration."""
    return thing["reach"] * math.sin(2 * math.pi * (seconds / thing["period"] + thing["phase"]))


def planes(picture):
    """Y, U and V as in a yuv420p video of limited range, BT.709, not rounded."""
    r, g, b = np.moveaxis(picture.astype(np.float32), 2, 0) / 255
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    half = lambda c: (c[::2, ::2] + c[1::2, ::2] + c[::2, 1::2] + c[1::2, 1::2]) / 4
    return 16 + 219 * y, 128 + 224 * half((b - y) / 1.8556), 128 + 224 * half((r - y) / 1.5748)


class Floating:
    """Adds the things to frames of a video of `size`, which are bytes of yuv420p."""

    def __init__(self, things, art_size, size):
        self.things, self.size, self.scale = things, size, size[0] / art_size[0]
        self.known = [{} for _ in things]
        self.boxes = []
        for thing in things:
            x0, y0, x1, y1 = thing["box"]
            more = thing["reach"] + 4  # shrinking and enlarging reach a little further than the thing itself
            low = lambda v: max(0, math.floor(v * self.scale / 2) * 2)
            high = lambda v, end: min(end, math.ceil(v * self.scale / 2) * 2)
            self.boxes.append((low(x0 - 4), low(y0 - more), high(x1 + 4, size[0]), high(y1 + more, size[1])))

    def _change(self, k, step):
        """What thing k adds to white paper when it is `step` / STEPS pixels of the video lower."""
        if step not in self.known[k]:
            x0, y0, x1, y1 = self.boxes[k]
            picture, down = self.things[k]["picture"], step / STEPS
            source = [x0 / self.scale, (y0 - down) / self.scale, x1 / self.scale, (y1 - down) / self.scale]
            source[1], source[3] = max(0, source[1]), min(picture.height, source[3])
            if not math.isclose(source[3] - source[1], (y1 - y0) / self.scale):
                raise Attached("too close to the edge of the picture")
            # Always taken from the original at the exact position, so lines look alike wherever they are.
            drawn = np.array(picture.resize((x1 - x0, y1 - y0), Image.LANCZOS, box=source))
            self.known[k][step] = [np.round(p - white).astype(np.int16)
                                   for p, white in zip(planes(drawn), (235, 128, 128))]
        return self.known[k][step]

    def add(self, frame, seconds):
        """A copy of the frame, a flat array, with everything where it is then."""
        width, height_ = self.size
        out, area = frame.copy(), width * height_
        y = out[:area].reshape(height_, width)
        u = out[area:area * 5 // 4].reshape(height_ // 2, width // 2)
        v = out[area * 5 // 4:].reshape(height_ // 2, width // 2)
        for k, (thing, (x0, y0, x1, y1)) in enumerate(zip(self.things, self.boxes)):
            changes = self._change(k, round(height(thing, seconds) * self.scale * STEPS))
            for plane, change, n in zip((y, u, v), changes, (1, 2, 2)):
                spot = plane[y0 // n:y1 // n, x0 // n:x1 // n]
                spot[:] = np.clip(spot + change, 0, 255)
        return out
