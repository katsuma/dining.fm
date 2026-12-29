"""Find the opening theme and its bars, so that pictures can change with the music.

Only the stretch where nobody speaks is analysed: the music inserted between two
aired pieces, which `aired.theme` finds among what is not in the raw tracks.
"""

import numpy as np

from autocut import audio

RATE = 22050
HOP, WINDOW = 110, 512          # about 5 ms and 23 ms
LEAD = 0.0075                   # an onset shows this much early in the flux (measured on clicks)
PERIODS = np.arange(0.4, 0.8, 0.0005)  # 75-150 BPM
REACH = 0.07                    # how far from a beat its onset is looked for
SHOT = 2.7                      # seconds per shot when there is no beat to follow
METER = 4


def _spectrum(x):
    frames = np.lib.stride_tricks.sliding_window_view(np.pad(x, WINDOW // 2), WINDOW)[::HOP]
    return np.abs(np.fft.rfft(frames * np.hanning(WINDOW), axis=1))


def onsets(x):
    """Onset strength, one value per HOP."""
    level = np.log1p(100 * _spectrum(x))
    return np.maximum(np.diff(level, axis=0, prepend=level[:1]), 0).sum(1)


def _grid(flux, t):
    """Period and phase of the steadiest pulse, by how well it and its half line up."""
    flux = (flux - flux.mean()) / flux.std()
    best = (0, 0, 0)
    for p in PERIODS:
        turn = np.exp(-2j * np.pi * t / p)
        one, two = (flux * turn).mean(), (flux * turn ** 2).mean()
        # The half-beats fix the phase precisely; the beat itself tells which half is which.
        for phase in ((-np.angle(two) / (4 * np.pi)) * p, (-np.angle(two) / (4 * np.pi) + 0.5) * p):
            score = abs(two) + (one * np.exp(2j * np.pi * phase / p)).real
            best = max(best, (score, p, phase % p))
    return best[1:]


def _nearest(flux, t, beat):
    """Time of the strongest onset around a beat, or None if nothing stands out there."""
    near = np.flatnonzero(np.abs(t - beat) <= REACH)
    if len(near) < 3:
        return None
    k = near[flux[near].argmax()]
    local = flux[np.abs(t - beat) < 1.5]
    return float(t[k]) if flux[k] > np.percentile(local, 90) else None


def analyse(path, span):
    """{start, end, bpm, beats, bars, offsets, found}; times in episode seconds, offsets in ms."""
    x = audio.load(path, RATE)
    a, b = span
    x = x[int(a * RATE):int(b * RATE)]
    flux, t = onsets(x), a + np.arange(len(x) // HOP + 1)[: len(onsets(x))] * HOP / RATE + LEAD
    late = t > (a + b) / 2  # a theme may open with noises; by its second half it has a pulse
    if not flux[late].std() > 0:
        raise RuntimeError("the opening theme is silent")
    period, phase = _grid(flux[late], t[late])

    for _ in range(3):  # settle on the onsets themselves
        n = np.arange(np.ceil((t[late][0] - phase) / period), np.floor((b - phase) / period) + 1)
        pairs = [(k, _nearest(flux, t, phase + k * period)) for k in n]
        pairs = np.array([p for p in pairs if p[1] is not None])
        if len(pairs) < 6:
            raise RuntimeError("no steady beat in the opening theme")
        residual = pairs[:, 1] - (phase + pairs[:, 0] * period)
        pairs = pairs[np.abs(residual - np.median(residual)) < 0.035]
        period, phase = np.polyfit(pairs[:, 0], pairs[:, 1], 1)

    beats = phase + period * np.arange(np.ceil((a - phase) / period), np.floor((b + period / 2 - phase) / period) + 1)
    spectrum = _spectrum(x)
    freq = np.fft.rfftfreq(WINDOW, 1 / RATE)
    db = lambda lo, hi: 10 * np.log10((spectrum[:, (freq >= lo) & (freq < hi)] ** 2).sum(1) + 1e-9)
    bands = [db(20, 150), db(150, 700), db(700, 5000)]

    def rise(beat):
        """How much louder the beat after this point is than the one before, in any band."""
        before, after = (t > beat - 0.8 * period) & (t < beat - 0.03), (t > beat + 0.03) & (t < beat + 0.8 * period)
        if not before.any() or not after.any():
            return 0.0
        return max(0.0, max(float(np.median(v[after]) - np.median(v[before])) for v in bands))

    rises = np.array([rise(k) for k in beats])
    first = max(range(METER), key=lambda k: np.sort(rises[k::METER])[-2:].sum())
    bars = beats[first::METER]
    # The music proper starts at the first bar from which most beats have an onset and the chords are up.
    body = np.median(bands[1][t > b - (b - a) / 3])
    steady = lambda bar: np.median(bands[1][(t > bar) & (t < bar + METER * period)]) > body - 15
    start = next((float(k) for i, k in enumerate(bars) if all(steady(j) for j in bars[i:] if j + period < b)
                  and rises[first + METER * i] > 6), float(bars[0]))
    played = [k for k in beats if k >= start - 0.01 and k < b]
    offsets = [(_nearest(flux, t, k), k) for k in played]
    offsets = [round((o - k) * 1000, 1) for o, k in offsets if o is not None]
    return {"gap": [round(a, 3), round(b, 3)], "bpm": round(60 / period, 2), "start": round(start, 3),
            "beats": [round(float(k), 3) for k in played],
            "bars": [round(float(k), 3) for k in bars if k >= start - 0.01],
            "rises": [round(float(r), 1) for r, k in zip(rises, beats) if k >= start - 0.01],
            "offsets_ms": offsets, "found": [len(offsets), len(played)]}


def slots(info, lively=6.0):
    """Shots for the theme: one per bar, and two per bar once the rhythm section is in."""
    bars, rises, beat = info["bars"], info["rises"], 60 / info["bpm"]
    drop = max(range(1, len(bars)), key=lambda i: rises[METER * i] if METER * i < len(rises) else 0, default=None)
    if drop is not None and rises[METER * drop] < lively:
        drop = None
    out, end = [], info["gap"][1]
    for i, bar in enumerate(bars):
        parts = 2 if drop is not None and i >= drop else 1
        length = METER * beat / parts
        for k in range(parts):
            at = bar + k * length
            if at + length <= end + beat / 2:  # the last shot may run a little into the first word
                out.append((round(at, 3), round(at + length, 3)))
    return out


def until(slots, end):
    """The slots before `end`, the last one cut there unless too little is left of it."""
    return [(a, min(b, end)) for a, b in slots if min(b, end) - a >= 1]


def even(span):
    """Shots of equal length over the whole theme."""
    a, b = span
    count = max(1, round((b - a) / SHOT))
    edges = [round(a + (b - a) * k / count, 3) for k in range(count + 1)]
    return list(zip(edges, edges[1:]))
