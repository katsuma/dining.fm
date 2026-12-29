"""The mouths of an illustration: where they are, and the drawings that take their place.

Positions fit one illustration only, so mouths.json has them by its fingerprint. The illustration itself is
not in this repository.
"""

import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from .lips import CLOSED, HALF, OPEN

KNOWN = Path(__file__).with_name("mouths.json")
FINE = 16  # the drawings are made at this many times the size, then shrunk


class Unknown(Exception):
    """The illustration has no entry in mouths.json."""


def load(path):
    with Image.open(path) as image:
        return np.array(image.convert("RGB"))


def fingerprint(art):
    """Depends on the pixels only, not on how the file was saved."""
    return hashlib.sha256(repr(art.shape).encode() + art.tobytes()).hexdigest()


def find(art):
    entry = json.loads(KNOWN.read_text()).get(fingerprint(art))
    if not entry:
        raise Unknown(fingerprint(art))
    return entry


def _curve(points, n=24):
    """A smooth line through the points, as n points evenly spread from first to last."""
    p = np.asarray(points, float)
    p = np.vstack([2 * p[0] - p[1], p, 2 * p[-1] - p[-2]])
    out = []
    for t in np.linspace(0, len(p) - 3 - 1e-9, n * 4):
        k, u = int(t), t % 1
        a, b, c, d = p[k:k + 4]
        out.append(0.5 * (2 * b + (c - a) * u + (2 * a - 5 * b + 4 * c - d) * u ** 2 + (3 * b - a - 3 * c + d) * u ** 3))
    out = np.array(out)
    way = np.r_[0, np.cumsum(np.hypot(*np.diff(out, axis=0).T))]
    return np.stack([np.interp(np.linspace(0, way[-1], n), way, out[:, i]) for i in (0, 1)], 1)


def _outline(mouth, opening):
    """Of a mouth that is open this much: 0 is a closed smile, 1 the one of the illustration."""
    upper, lower = _curve(mouth["upper"]), _curve(mouth["lower"])
    t = np.linspace(0, 1, len(upper))[:, None]
    smile = upper[0] * (1 - t) + upper[-1] * t + np.c_[np.zeros(len(t)), 4 * t * (1 - t) * mouth["smile"]]
    ring = np.vstack([smile + opening * (upper - smile), (smile + opening * (lower - smile))[::-1]])
    middle = (upper[0, 0] + upper[-1, 0]) / 2
    ring[:, 0] = middle + (ring[:, 0] - middle) * (1.03 - 0.06 * opening)
    return ring


def _draw(art, mouth, entry, shape):
    """Replace a mouth of the illustration by a drawn one, touching nothing but its surroundings."""
    ends = np.vstack([mouth["upper"], mouth["lower"]])
    x0, y0 = np.floor(ends.min(0)).astype(int) - 8
    x1, y1 = np.ceil(ends.max(0)).astype(int) + 8
    spot = art[y0:y1, x0:x1]
    size = (x1 - x0, y1 - y0)

    erase = Image.new("L", size)
    border = [tuple(p) for p in np.round(np.vstack([mouth["upper"], mouth["lower"][::-1]]) - (x0, y0))]
    ImageDraw.Draw(erase).polygon(border, fill=1, outline=1)
    mask = np.pad(np.array(erase) > 0, 3)
    near = np.lib.stride_tricks.sliding_window_view(mask, (7, 7)).any((2, 3))
    spot[near] = entry["skin"]

    opening, width = (0.0, entry["line"]) if shape == CLOSED else (entry["half"], entry["inner_line"])
    ring = (_outline(mouth, opening) - (x0, y0)) * FINE
    fine = Image.new("RGB", [s * FINE for s in size], tuple(entry["skin"]))
    pen, r = ImageDraw.Draw(fine), width * FINE / 2
    pen.polygon([tuple(p) for p in ring], fill=tuple(entry["inside"]))
    closed = [tuple(p) for p in np.vstack([ring, ring[:1]])]
    pen.line(closed, fill=(0, 0, 0), width=round(2 * r))
    for x, y in closed:
        pen.ellipse((x - r, y - r, x + r, y + r), fill=(0, 0, 0))
    np.minimum(spot, np.array(fine.reduce(FINE)), out=spot)


def drawings(art, entry):
    """{(shape of the first person, of the second): picture}. An open mouth is the illustration's own."""
    out = {}
    for pair in np.ndindex(3, 3):
        picture = out[pair] = art.copy()
        for mouth, shape in zip(entry["mouths"], pair):
            if shape != OPEN:
                _draw(picture, mouth, entry, shape)
    return out
