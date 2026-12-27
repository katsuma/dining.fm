"""Split a recording into speech units separated by dips in level.

A unit is the smallest thing that may be removed. Its edges are quiet on both
microphones by construction, so any cut made at unit edges is a clean one.
"""

import re

import numpy as np

from .audio import HOP

QUIET = -26.0     # dB below a speaker's loud speech (95th percentile)
MIN_PAUSE = 0.04
MIN_SPEECH = 0.05
SILENT = -80.0    # raw dB; a microphone whose loud speech is below this heard nothing
UNEVEN = 12.0     # raw dB; two speakers' loud speech differs by less than this, bleed by more
SEAM = -14.0      # a filler run into its neighbour is split off only at a dip this deep

_FILLER = re.compile(
    r"(?:え+ー*っ*と+ー*|え+ー*|あ+の+ー*|そ+の+ー*|ま+あ*ー*|な+ん?か+ー*|う+ー*ん+ー*|ん+ー+|と+ー+|て+あの)+")


def relative(level, floor=SILENT):
    """Level relative to the speaker's loud speech, taken to be at least `floor`."""
    return level - max(np.percentile(level, 95), floor)


def relative_pair(levels):
    """Like relative(), but the mic of someone who hardly talks is not judged by the bleed on it."""
    loudest = max(np.percentile(level, 95) for level in levels)
    return [relative(level, max(SILENT, loudest - UNEVEN)) for level in levels]


def _runs(mask):
    d = np.flatnonzero(np.diff(np.r_[0, mask.astype(int), 0]))
    return list(zip(d[::2], d[1::2]))


def own_tokens(kana, levels):
    """Drop tokens that are the other speaker leaking into this microphone."""
    out = []
    for me, tokens in enumerate(kana):
        mine, other = levels[me], levels[1 - me]
        for start, end, char, conf in tokens:
            s = slice(int(start / HOP), int(end / HOP) + 4)
            if mine[s].size and mine[s].max() > other[s].max() - 6 and mine[s].max() > QUIET:
                out.append((start, end, char, me))
    return sorted(out)


def _split_fillers(span, tokens, loud):
    """Separate fillers that run into their neighbours, where the level dips next to them."""
    a, b = span
    inside = [t for t in tokens if a <= (t[0] + t[1]) / 2 + 0.05 < b]
    edges = {a, b}

    def seam(left, right):
        """Quietest point between two neighbouring tokens, if quiet enough."""
        i, j = int(left[0] / HOP) + 2, int(right[1] / HOP) + 2
        if j <= i:
            return None
        at = i + int(loud[i:j].argmin())
        return at * HOP if loud[at] < SEAM else None

    for me in (0, 1):
        mine = [t for t in inside if t[3] == me]
        for m in _FILLER.finditer("".join(t[2] for t in mine)):
            first = a if m.start() == 0 else seam(mine[m.start() - 1], mine[m.start()])
            last = b if m.end() == len(mine) else seam(mine[m.end() - 1], mine[m.end()])
            if first is not None and last is not None and last - first >= MIN_SPEECH:
                edges |= {first, last}
    out = [a]
    for e in sorted(edges)[1:]:
        if e - out[-1] >= MIN_SPEECH:
            out.append(e)
    out[-1] = b
    return list(zip(out, out[1:])) or [span]


def split(levels, kana, words):
    """Return units [{id, start, end, before, after, edges, who, kana, text, ...}] in raw seconds."""
    loud = np.maximum(*levels)
    speech = loud > QUIET
    for i, j in _runs(~speech):
        if (j - i) * HOP < MIN_PAUSE:
            speech[i:j] = True
    for i, j in _runs(speech):
        if (j - i) * HOP < MIN_SPEECH:
            speech[i:j] = False
    spans = [(i * HOP, j * HOP) for i, j in _runs(speech)]
    if not spans:
        return []

    tokens = own_tokens(kana, levels)
    spans = [part for span in spans for part in _split_fillers(span, tokens, loud)]
    starts = np.array([a for a, _ in spans])
    units = []
    for k, (a, b) in enumerate(spans):
        s = slice(int(a / HOP), int(b / HOP))
        share = [float((lv[s] > QUIET + 4).mean()) for lv in levels]
        units.append({
            "id": k, "start": round(a, 2), "end": round(b, 2),
            "before": round(a - (spans[k - 1][1] if k else 0), 2),
            "after": round((spans[k + 1][0] if k + 1 < len(spans) else len(loud) * HOP) - b, 2),
            "edges": [float(loud[max(0, i - 1): i + 1].max()) for i in (s.start, s.stop)],
            "share": share, "kana": ["", ""], "text": ""})
    # A CTC token fires at or slightly before its sound; allow for that.
    for start, end, char, me in tokens:
        k = max(0, int(np.searchsorted(starts, (start + end) / 2 + 0.05, "right")) - 1)
        units[k]["kana"][me] += char
    for w in words:
        k = max(0, int(np.searchsorted(starts, (w["start"] + w["end"]) / 2, "right")) - 1)
        units[k]["text"] += w["text"]
    for u in units:
        n = [len(x) for x in u["kana"]]
        u["who"] = int(np.argmax(n if sum(n) else u["share"]))
        u["both"] = min(n) >= 1
    return units
