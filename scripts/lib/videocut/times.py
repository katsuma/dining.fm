"""When each transcribed word is heard in the published episode.

`aired.select` counts episode time by adding up the aired pieces, so music that was
inserted between two of them (the opening theme) is missing from its `at`. Here every
piece is located in the mp3 itself.
"""

import numpy as np

from autocut import aired, audio, truth, units

RATE = truth.RATE
PROBE = 8.0     # seconds of a piece used to find it
AHEAD = 90.0    # longest insert looked for
LEVEL_RATE = 16000  # as scripts/lib/local-summary measures them
SURE = 0.5      # correlation needed to believe a new shift


def _find(mix, probe, lo, hi):
    """Best (position, score) of `probe` in mix[lo:hi], both in samples."""
    lo, hi = max(0, lo), min(len(mix) - len(probe), hi)
    if hi <= lo or not len(probe):
        return 0, 0.0
    part = mix[lo:hi + len(probe)]
    n = 2 ** int(np.ceil(np.log2(len(part) + len(probe))))
    corr = np.fft.irfft(np.fft.rfft(part, n) * np.conj(np.fft.rfft(probe, n)), n)[:hi - lo]
    cum = np.concatenate([[0], np.cumsum(part ** 2)])
    level = np.sqrt(np.maximum(cum[len(probe):][:hi - lo] - cum[:hi - lo], 1e-9) * (probe ** 2).sum() + 1e-9)
    k = int(np.abs(corr / level).argmax())
    return lo + k, float(abs(corr[k]) / level[k])


def shifts(mix_path, track_paths, pieces):
    """[(time by adding up pieces, seconds to add to it)], one entry per change."""
    mix, *raws = (truth._bandpass(audio.load(p, RATE)) for p in (mix_path, *track_paths))
    out, total, shift = [(0.0, 0.0)], 0.0, 0.0
    for a, b in pieces:
        length = int(min(PROBE, b - a) * RATE)
        if b - a > 1.5:
            at = int((total + shift) * RATE)
            found = max((_find(mix, raw[int(a * RATE):][:length], at - RATE, at + int(AHEAD * RATE))
                         for raw in raws), key=lambda x: x[1])
            new = found[0] / RATE - total
            if found[1] > SURE and abs(new - shift) > 0.1:
                shift = new
                out.append((total, round(shift, 2)))
        total += b - a
    return out


def to_episode(t, table):
    return round(t + [s for start, s in table if start <= t + 1e-6][-1], 2)


def _number(heard, levels):
    """Give every word the number of its line in the summary's transcript, which corrections refer to."""
    turns = aired.turns(heard, aired.speakers(heard, levels))
    left, n = 0, -1
    for w in heard:
        size = len("".join(w["text"].split()))
        while left <= 0 and n + 1 < len(turns):
            n += 1
            left = len("".join(turns[n]["text"].split()))
        w["line"] = n
        left -= size
    return heard


def words(raw_words, mix_path, track_paths, cache_file=None):
    """([word with `at`, `until` and `line`], shifts), times in episode seconds."""
    pieces = truth.recover(mix_path, track_paths, cache_file)["pieces"]
    table = shifts(mix_path, track_paths, pieces)
    levels = units.relative_pair([audio.envelope(audio.load(p, LEVEL_RATE), LEVEL_RATE) for p in track_paths])
    out = []
    for w in _number(aired.select(raw_words, pieces), levels):
        at = to_episode(w["at"], table)
        out.append(w | {"at": at, "until": round(at + min(1.0, max(0.05, w["end"] - w["start"])), 2)})
    return out, table
